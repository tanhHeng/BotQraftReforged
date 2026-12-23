"""Local stand-in for the QQ open platform: one HTTP API host plus its gateway websocket.

Every request is recorded; routes can be overridden per test. Rule checks and fault injection
belong here too, so every test that talks to the platform gets them without asking.
"""
import asyncio
import hashlib
import itertools
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qsl

from aiohttp import WSMsgType, web

from .faults import Fault
from .platform_rules import Rejection, SendRules

# Synthetic official user ID; never copy IDs from local runtime data.
USER_ID = '0123456789ABCDEF0123456789ABCDEF'
GROUP_OPENID = 'group-route'
MEMBER_OPENID = 'member-route'
USER_OPENID = 'user-route'


@dataclass
class Call:
    """One HTTP request received by the platform."""
    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: bytes
    match: re.Match | None = None

    @property
    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


@dataclass
class Sent:
    """One message the bot posted to a conversation."""
    scene: str
    conversation: str
    payload: dict[str, Any]


Handler = Callable[[Call], Awaitable[web.StreamResponse | dict[str, Any]]]


@dataclass
class _Route:
    method: str
    pattern: re.Pattern
    handler: Handler


# Runs after Identify in place of READY + heartbeats; use send_ready/serve_heartbeats to compose it.
GatewayScript = Callable[[web.WebSocketResponse], Awaitable[None]]


@dataclass
class _Gateway:
    connected: asyncio.Event = field(default_factory=asyncio.Event)
    identified: asyncio.Event = field(default_factory=asyncio.Event)
    disconnected: asyncio.Event = field(default_factory=asyncio.Event)
    # Newest accepted connection; ``ws`` is the one that has received READY.
    current: web.WebSocketResponse | None = None
    ws: web.WebSocketResponse | None = None
    identify: dict[str, Any] | None = None
    query: dict[str, str] | None = None


@dataclass
class _FaultRule:
    method: str
    pattern: re.Pattern
    fault: Fault
    remaining: int


def _scene(call: Call) -> str:
    return 'group' if call.match['kind'] == 'groups' else 'c2c'


class FakeQQPlatform:
    """In-process QQ platform bound to 127.0.0.1 on a free port."""
    SESSION_ID = 'fake-gateway-session-private'
    GATEWAY_TICKET = 'fake-gateway-ticket-private'
    UPLOAD_SIGNATURE = 'fake-presigned-signature-private'
    BLOCK_SIZE = 1024 * 1024
    # The platform dictates chunk retries through upload_config (rich-media docs); the real default is 300 s.
    UPLOAD_RETRY_TIMEOUT = 4

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.sent: list[Sent] = []
        self.tokens: list[str] = []
        self._secrets: set[str] = set()
        self.panels: dict[str, dict[str, Any]] = {}
        self.media_images: dict[str, dict[str, Any]] = {}
        self._sent_queue: asyncio.Queue[Sent] = asyncio.Queue()
        self._routes: list[_Route] = []
        self._overrides: list[_Route] = []
        self._gateway = _Gateway()
        self.gateway_script: GatewayScript | None = None
        self._sequence = itertools.count(2)
        self._ids = itertools.count(1)
        self._runner: web.AppRunner | None = None
        self.base_url = ''
        self.rules = SendRules()
        # Requests the official rules reject; harness teardown fails the test if any are left.
        self.violations: list[str] = []
        self._faults: list[_FaultRule] = []
        self._deleted_urls: set[str] = set()
        self._install_default_routes()

    # Lifecycle

    async def start(self) -> None:
        app = web.Application(client_max_size=64 * 1024 * 1024)
        app.router.add_get('/ws', self._websocket)
        app.router.add_route('*', '/{tail:.*}', self._dispatch)
        self._runner = web.AppRunner(app, shutdown_timeout=1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, '127.0.0.1', 0)
        await site.start()
        self.base_url = 'http://127.0.0.1:{}'.format(self._runner.addresses[0][1])

    async def close(self) -> None:
        if self._gateway.ws is not None and not self._gateway.ws.closed:
            await self._gateway.ws.close()
        if self._runner is not None:
            await self._runner.cleanup()

    @property
    def secrets(self) -> tuple[str, ...]:
        """Credentials the platform handed out; none may ever reach a log line."""
        return (*self._secrets, self.SESSION_ID)

    def register_secret(self, *values: str) -> None:
        """Add credentials that a handler hands out in a form _harvest cannot recognize."""
        self._secrets.update(values)

    def _harvest(self, value: Any) -> None:
        # Tokens and signed URL queries in any JSON response, default or overridden, are credentials.
        if isinstance(value, dict):
            for key, item in value.items():
                if key == 'access_token' and isinstance(item, str) and item:
                    self._secrets.add(item)
                else:
                    self._harvest(item)
        elif isinstance(value, list):
            for item in value:
                self._harvest(item)
        elif isinstance(value, str) and value.startswith(('http://', 'https://', 'ws://', 'wss://')) and '?' in value:
            self._secrets.update(item for _, item in parse_qsl(value.partition('?')[2]) if item)

    # Routing

    def route(self, method: str, pattern: str) -> Callable[[Handler], Handler]:
        """Override a route for this test; later overrides win. ``pattern`` is a full-match path regex."""
        def register(handler: Handler) -> Handler:
            self._overrides.insert(0, _Route(method, re.compile(pattern), handler))
            return handler
        return register

    def calls_to(self, method: str, pattern: str) -> list[Call]:
        regex = re.compile(pattern)
        return [call for call in self.calls if call.method == method and regex.fullmatch(call.path)]

    def fail(self, method: str, pattern: str, fault: Fault, *, times: int = 1) -> None:
        """Answer the next ``times`` matching requests with ``fault`` instead of the route."""
        self._faults.append(_FaultRule(method, re.compile(pattern), fault, times))

    def clear_faults(self) -> None:
        """Drop every pending fault, used or not."""
        self._faults.clear()

    def take_violations(self) -> list[str]:
        """Return and clear rule violations, for tests that provoke them on purpose."""
        violations, self.violations = self.violations, []
        return violations

    async def _dispatch(self, request: web.Request) -> web.StreamResponse:
        call = Call(request.method, request.path, dict(request.query), dict(request.headers), await request.read())
        self.calls.append(call)
        for rule in self._faults:
            if rule.remaining and rule.method == request.method and rule.pattern.fullmatch(request.path):
                rule.remaining -= 1
                return await rule.fault(request)
        for route in (*self._overrides, *self._routes):
            if route.method != request.method:
                continue
            match = route.pattern.fullmatch(request.path)
            if match is not None:
                call.match = match
                try:
                    result = await route.handler(call)
                except Rejection as rejection:
                    if rejection.violation:
                        self.violations.append('{} {}: {}'.format(request.method, request.path, rejection.message))
                    return web.json_response({'code': rejection.code, 'err_code': rejection.code,
                                              'message': rejection.message}, status=400)
                if isinstance(result, dict):
                    self._harvest(result)
                    return web.json_response(result)
                return result
        return web.json_response({'code': 404, 'message': 'fake platform has no route for ' + request.path}, status=404)

    def _add(self, method: str, pattern: str, handler: Handler) -> None:
        self._routes.append(_Route(method, re.compile(pattern), handler))

    def _install_default_routes(self) -> None:
        conversation = r'/v2/(?P<kind>groups|users)/(?P<conversation>[^/]+)'
        self._add('POST', '/app/getAppAccessToken', self._token)
        self._add('GET', '/gateway', self._discovery)
        self._add('POST', conversation + '/messages', self._message)
        self._add('DELETE', conversation + r'/messages/[^/]+', self._empty)
        self._add('GET', r'/v2/users/(?P<conversation>[^/]+)/info', self._user_info)
        self._add('GET', r'/v2/groups/(?P<conversation>[^/]+)/info', self._group_info)
        self._add('GET', r'/v2/groups/(?P<conversation>[^/]+)/bot_state', self._group_bot_state)
        self._add('GET', r'/v2/groups/(?P<conversation>[^/]+)/announces', self._group_announcements)
        self._add('POST', conversation + '/files', self._file)
        self._add('POST', conversation + '/upload_prepare', self._upload_prepare)
        self._add('POST', conversation + '/upload_part_finish', self._empty)
        self._add('PUT', r'/upload/[^/]+/\d+', self._empty)
        self._add('POST', '/v2/media-images/prepare', self._image_prepare)
        self._add('PUT', r'/upload-image/[^/]+', self._empty)
        self._add('POST', '/v2/media-images/complete', self._image_complete)
        self._add('DELETE', r'/v2/media-images/(?P<image_id>[^/]+)/delete', self._image_delete)
        self._add('PUT', r'/interactions/[^/]+', self._empty)
        self._add('GET', '/v2/panels', self._panel_list)
        self._add('POST', '/v2/panels', self._panel_create)
        self._add('PUT', r'/v2/panels/(?P<panel_id>[^/]+)', self._panel_modify)
        self._add('DELETE', r'/v2/panels/(?P<panel_id>[^/]+)', self._panel_delete)

    def _next_id(self, prefix: str) -> str:
        return '{}-{}'.format(prefix, next(self._ids))

    # Default handlers

    async def _empty(self, call: Call) -> web.StreamResponse:
        return web.Response(status=204)

    async def _token(self, call: Call) -> dict[str, Any]:
        token = 'fake-access-token-{}'.format(len(self.tokens) + 1)
        self.tokens.append(token)
        return {'access_token': token, 'expires_in': 7200}

    @property
    def gateway_url(self) -> str:
        """The websocket URL that GET /gateway reports."""
        return self.base_url.replace('http://', 'ws://') + '/ws?ticket=' + self.GATEWAY_TICKET

    async def _discovery(self, call: Call) -> dict[str, Any]:
        return {'url': self.gateway_url}

    def attach(self, api_client: Any) -> None:
        """Point a botqraft ApiClient at this platform; every HTTP call, including token refresh, uses this host."""
        # The client has no public host setting; this is the harness's single private seam.
        api_client._base_url = self.base_url

    async def _message(self, call: Call) -> dict[str, Any]:
        scene = _scene(call)
        self.rules.check_send(scene, call.match['conversation'], call.json,
                              {record['url'] for record in self.media_images.values()}, self._deleted_urls)
        sent = Sent(scene, call.match['conversation'], call.json)
        self.sent.append(sent)
        await self._sent_queue.put(sent)
        return {'id': self._next_id('sent'), 'timestamp': datetime.now(timezone.utc).isoformat()}

    async def _file(self, call: Call) -> dict[str, Any]:
        file_info = self._next_id('file-info')
        self.rules.record_file(file_info, _scene(call), call.match['conversation'])
        return {'file_uuid': self._next_id('file'), 'file_info': file_info, 'ttl': 3600}

    async def _upload_prepare(self, call: Call) -> dict[str, Any]:
        upload_id = self._next_id('upload')
        size = int(call.json['file_size'])
        count = max(1, -(-size // self.BLOCK_SIZE))
        parts = [{'index': index, 'presigned_url': '{}/upload/{}/{}?sig={}'.format(
            self.base_url, upload_id, index, self.UPLOAD_SIGNATURE)} for index in range(1, count + 1)]
        return {'upload_id': upload_id, 'block_size': self.BLOCK_SIZE, 'parts': parts,
                'upload_config': {'concurrency': 1, 'retry_timeout': self.UPLOAD_RETRY_TIMEOUT, 'retry_delay': 1}}

    async def _image_prepare(self, call: Call) -> dict[str, Any]:
        SendRules.check_image_upload(call.json, len(self.media_images))
        upload_id = self._next_id('image-upload')
        return {'upload_id': upload_id,
                'presigned_url': '{}/upload-image/{}?sig={}'.format(self.base_url, upload_id, self.UPLOAD_SIGNATURE)}

    async def _image_complete(self, call: Call) -> dict[str, Any]:
        image_id = self._next_id('image')
        token = hashlib.sha256(image_id.encode()).hexdigest()[:16]
        record = {'image_id': image_id, 'url': 'qqbot-media://image/v1/' + token, 'ttl': 7776000}
        self.media_images[image_id] = record
        return record

    # Query bodies follow the response examples of the official API reference.

    async def _user_info(self, call: Call) -> dict[str, Any]:
        # _harvest treats every URL query value as a credential, so the short size parameter of real avatars is left out.
        return {'username': 'Alice', 'allow_proactive_msg': True,
                'avatar': 'https://thirdqq.qlogo.cn/bqqthird?key=fake-avatar-key-private&kti=fake-avatar-kti-private'}

    async def _group_info(self, call: Call) -> dict[str, Any]:
        return {'group_openid': call.match['conversation'], 'group_name': 'Reading club',
                'group_finger_memo': 'One good book a week', 'group_class_text': 'Culture',
                'group_tags': ['reading', 'literature'], 'group_member_num': 256,
                'owner_openid': 'owner-route', 'owner_union_openid': 'owner-union'}

    async def _group_bot_state(self, call: Call) -> dict[str, Any]:
        return {'member_openid': 'bot-member-route', 'joined_at': '2025-06-15T14:30:00+08:00',
                'allow_proactive_msg': False, 'recv_msg_setting': 'only_mention', 'member_role': 'admin',
                'admin_permissions': [{'permission': 'remove_member', 'group_authorized': True},
                                      {'permission': 'recall_others_message', 'group_authorized': True},
                                      {'permission': 'at_all_members', 'group_authorized': False}]}

    async def _group_announcements(self, call: Call) -> dict[str, Any]:
        return {'announces': [
            {'content': 'Rules for new members', 'publish_time': '2026-12-03T16:20:34+08:00', 'pinned': False,
             'publisher_openid': 'owner-route', 'publisher_name': 'Alice', 'read_count': 0, 'images': [],
             'type': 'instruction'},
            {'content': 'Meeting tonight', 'publish_time': '2026-12-03T16:31:08+08:00', 'pinned': True,
             'publisher_openid': 'owner-route', 'publisher_name': 'Alice', 'read_count': 2,
             'images': ['https://gdynamic.qpic.cn/gdynamic/fake-image/628'], 'type': 'announcement'},
        ], 'next_cursor': ''}

    async def _image_delete(self, call: Call) -> web.StreamResponse:
        record = self.media_images.pop(call.match['image_id'], None)
        if record is not None:
            self._deleted_urls.add(record['url'])
        return web.Response(status=204)

    async def _panel_list(self, call: Call) -> dict[str, Any]:
        scope = call.query.get('scope')
        records = [{'panel_id': panel_id, 'scope': panel['scope']}
                   for panel_id, panel in self.panels.items() if panel['scope'] == scope]
        return {'records': records, 'is_end': True}

    async def _panel_create(self, call: Call) -> dict[str, Any]:
        panel_id = self._next_id('panel')
        self.panels[panel_id] = {'scope': call.json['scope'], 'items': call.json['panel']['items'], 'version': 0}
        return {'panel_id': panel_id}

    async def _panel_modify(self, call: Call) -> dict[str, Any]:
        panel = self.panels[call.match['panel_id']]
        panel['items'] = call.json['panel']['items']
        panel['version'] += 1
        return {'version': panel['version']}

    async def _panel_delete(self, call: Call) -> web.StreamResponse:
        self.panels.pop(call.match['panel_id'], None)
        return web.Response(status=204)

    def panel_items(self, scope: str) -> list[dict[str, Any]]:
        """Items of the single live panel in ``scope``; fails if there is not exactly one."""
        panels = [panel for panel in self.panels.values() if panel['scope'] == scope]
        assert len(panels) == 1, 'expected one {} panel, found {}'.format(scope, len(panels))
        return panels[0]['items']

    # Gateway

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        gateway = self._gateway
        # Lifecycle signals describe the newest connection; a reconnect starts them over.
        gateway.current, gateway.ws, gateway.identify = ws, None, None
        gateway.query = dict(request.query)
        for signal in (gateway.connected, gateway.identified, gateway.disconnected):
            signal.clear()
        try:
            await ws.send_json({'op': 10, 'd': {'heartbeat_interval': 30000}})
            identify = await ws.receive_json()
            if gateway.current is ws:
                gateway.identify = identify
                gateway.identified.set()
            if self.gateway_script is not None:
                await self.gateway_script(ws)
            else:
                await self.send_ready(ws)
                await self.serve_heartbeats(ws)
        finally:
            # A superseded handler finishing late must not mark the newer connection as gone.
            if gateway.current is ws:
                gateway.disconnected.set()
        return ws

    async def send_ready(self, ws: web.WebSocketResponse) -> None:
        """Send READY on ``ws`` and, if it is the newest connection, make it the one push() uses."""
        await ws.send_json({'op': 0, 't': 'READY', 's': 1,
                            'd': {'version': 1, 'session_id': self.SESSION_ID, 'user': {'id': 'fake-bot', 'bot': True}}})
        if self._gateway.current is ws:
            self._gateway.ws = ws
            self._gateway.connected.set()

    async def serve_heartbeats(self, ws: web.WebSocketResponse) -> None:
        """Acknowledge heartbeats until the client disconnects."""
        async for message in ws:
            if message.type == WSMsgType.TEXT and json.loads(message.data).get('op') == 1:
                await ws.send_json({'op': 11})

    @property
    def identify(self) -> dict[str, Any] | None:
        return self._gateway.identify

    @property
    def gateway_query(self) -> dict[str, str] | None:
        return self._gateway.query

    async def wait_identified(self, timeout: float = 5) -> None:
        await asyncio.wait_for(self._gateway.identified.wait(), timeout)

    async def wait_disconnected(self, timeout: float = 5) -> None:
        await asyncio.wait_for(self._gateway.disconnected.wait(), timeout)

    async def wait_connected(self, timeout: float = 5) -> None:
        await asyncio.wait_for(self._gateway.connected.wait(), timeout)

    async def push(self, event_type: str, data: dict[str, Any]) -> str:
        """Dispatch one op-0 event to the connected bot and return its envelope ID."""
        await self.wait_connected()
        event_id = self._next_id('event')
        self.rules.record_event(event_type, event_id, data)
        await self._gateway.ws.send_json({'op': 0, 't': event_type, 's': next(self._sequence), 'id': event_id, 'd': data})
        return event_id

    async def push_group_at(self, content: str, *, msg_id: str, user_id: str = USER_ID, **extra: Any) -> None:
        await self.push('GROUP_AT_MESSAGE_CREATE', group_message(content, msg_id=msg_id, user_id=user_id, **extra))

    async def push_group(self, content: str, *, msg_id: str, user_id: str = USER_ID, **extra: Any) -> None:
        await self.push('GROUP_MESSAGE_CREATE', group_message(content, msg_id=msg_id, user_id=user_id, **extra))

    async def push_c2c(self, content: str, *, msg_id: str, user_id: str = USER_ID, **extra: Any) -> None:
        await self.push('C2C_MESSAGE_CREATE', c2c_message(content, msg_id=msg_id, user_id=user_id, **extra))

    async def next_sent(self, timeout: float = 5) -> Sent:
        """Wait for the next message the bot posts, in arrival order."""
        return await asyncio.wait_for(self._sent_queue.get(), timeout)

    def no_pending_sent(self) -> bool:
        return self._sent_queue.empty()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _message_scene(msg_id: str) -> dict[str, Any]:
    # Every documented message event example carries a reference index in message_scene.ext.
    return {'source': 'default', 'ext': ['msg_idx=REFIDX_' + msg_id]}


def group_message(content: str, *, msg_id: str, user_id: str = USER_ID, **extra: Any) -> dict[str, Any]:
    """Event body shared by GROUP_AT_MESSAGE_CREATE and GROUP_MESSAGE_CREATE."""
    return {'id': msg_id, 'author': {'id': user_id, 'member_openid': MEMBER_OPENID}, 'content': content,
            'group_openid': GROUP_OPENID, 'timestamp': _now(), 'message_scene': _message_scene(msg_id), **extra}


def c2c_message(content: str, *, msg_id: str, user_id: str = USER_ID, **extra: Any) -> dict[str, Any]:
    """Event body for C2C_MESSAGE_CREATE."""
    return {'id': msg_id, 'author': {'id': user_id, 'user_openid': USER_OPENID}, 'content': content,
            'timestamp': _now(), 'message_scene': _message_scene(msg_id), **extra}
