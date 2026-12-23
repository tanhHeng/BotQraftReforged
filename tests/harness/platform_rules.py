"""Official send-message rules the fake platform enforces.

Each rule rejects with the error code the official docs list for it. Field names, field types,
msg_type values and the events that accept event_id replies come from the request fixtures that
tests/tools/extract_fixtures.py snapshots from the send-message API pages.
"""
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REQUESTS = Path(__file__).resolve().parents[1] / 'fixtures' / 'qq' / 'requests'
SEND_SCHEMAS = {scene: json.loads((_REQUESTS / (scene + '_messages.json')).read_text(encoding='utf8'))
                for scene in ('group', 'c2c')}

# 消息收发概述 > 被动消息: validity window in seconds and replies allowed per received message.
PASSIVE_LIMITS = {'group': (3600, 5), 'c2c': (3600, 4)}
MESSAGE_EVENT_SCENES = {'GROUP_AT_MESSAGE_CREATE': 'group', 'GROUP_MESSAGE_CREATE': 'group', 'C2C_MESSAGE_CREATE': 'c2c'}
# 素材管理: per-bot image limit and the accepted extension/Content-Type pairs.
MEDIA_STORE_LIMIT = 100
MEDIA_IMAGE_TYPES = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp'}
MEDIA_IMAGE_MAX_BYTES = 10 * 1024 * 1024

_JSON_TYPES = {'integer': lambda value: isinstance(value, int) and not isinstance(value, bool),
               'string': lambda value: isinstance(value, str), 'boolean': lambda value: isinstance(value, bool),
               'object': lambda value: isinstance(value, dict), 'array': lambda value: isinstance(value, list)}
_MEDIA_REFERENCE = re.compile(r'qqbot-media://image/v1/[^)\s]+')


class Rejection(Exception):
    """A request the platform refuses; ``code`` is the documented error code, if the docs give one.

    ``violation`` is False for refusals a correct client can still run into, such as a full media store.
    """

    def __init__(self, code: int | None, message: str, *, violation: bool = True) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.violation = violation


@dataclass
class _Association:
    """A received message or event that passive replies may refer to."""
    event_type: str
    scene: str
    conversation: str
    at: float
    author_id: str | None = None
    replies: int = 0


def _route(event_type: str, data: dict[str, Any]) -> tuple[str, str] | None:
    """The conversation an event came from, as (scene, OpenID)."""
    if event_type in MESSAGE_EVENT_SCENES:
        author = data.get('author') if isinstance(data.get('author'), dict) else {}
        scene = MESSAGE_EVENT_SCENES[event_type]
        conversation = data.get('group_openid') if scene == 'group' else author.get('user_openid')
        return (scene, conversation) if isinstance(conversation, str) else None
    if isinstance(data.get('group_openid'), str):
        return 'group', data['group_openid']
    user = data.get('openid') or data.get('user_openid')
    return ('c2c', user) if isinstance(user, str) else None


class SendRules:
    """Platform-side memory of what was delivered and uploaded, used to judge each send."""

    def __init__(self) -> None:
        self._received: dict[str, _Association] = {}
        self._events: dict[str, _Association] = {}
        self._sequences: set[tuple[str, int]] = set()
        self._files: dict[str, tuple[str, str]] = {}

    def record_event(self, event_type: str, envelope_id: str, data: dict[str, Any]) -> None:
        route = _route(event_type, data)
        if route is None:
            return
        now = time.monotonic()
        self._events[envelope_id] = _Association(event_type, *route, now)
        if event_type in MESSAGE_EVENT_SCENES and isinstance(data.get('id'), str):
            author = data.get('author')
            author_id = author.get('id') if isinstance(author, dict) else None
            self._received.setdefault(data['id'], _Association(event_type, *route, now, author_id))

    def record_file(self, file_info: str, scene: str, conversation: str) -> None:
        self._files[file_info] = (scene, conversation)

    def check_send(self, scene: str, conversation: str, body: Any, media_urls: set[str], deleted_urls: set[str]) -> None:
        """Raise Rejection if the platform would refuse ``body``; otherwise record its passive use."""
        if not isinstance(body, dict):
            raise Rejection(None, 'request body is not a JSON object')
        schema = SEND_SCHEMAS[scene]
        for name, value in body.items():
            field = schema['fields'].get(name)
            # Stricter than the platform, which is not documented to reject unknown fields: a typo here is a bug.
            if field is None:
                raise Rejection(None, 'unknown request field ' + name)
            if not _JSON_TYPES[field['type']](value):
                raise Rejection(None, 'request field {} is not {}'.format(name, field['type']))
        self._check_content(scene, conversation, body, media_urls, deleted_urls)
        self._check_passive(scene, conversation, body)

    def _check_content(self, scene: str, conversation: str, body: dict, media_urls: set[str], deleted_urls: set[str]) -> None:
        msg_type = body.get('msg_type', 0)
        if msg_type not in SEND_SCHEMAS[scene]['msg_types']:
            raise Rejection(340069, 'invalid msg_type {}'.format(msg_type))
        if 'suggest_prompt' in body:
            prompts = body['suggest_prompt']
            if msg_type not in (0, 2) or len(prompts) > 3:
                raise Rejection(None, 'only text and Markdown accept up to three suggestions')
            for prompt in prompts:
                text = prompt.get('text') if isinstance(prompt, dict) else None
                if not isinstance(text, str) or not text.strip():
                    raise Rejection(None, 'suggestion text must be a non-empty string')
        if 'markdown' in body and body.get('content'):
            raise Rejection(40034124, 'content must be empty when markdown is set')
        required = {0: 'content', 2: 'markdown', 7: 'media'}.get(msg_type)
        if required is not None and not body.get(required):
            raise Rejection(22006, 'msg_type {} requires {}'.format(msg_type, required))
        if msg_type == 7 and self._files.get(body['media'].get('file_info')) != (scene, conversation):
            raise Rejection(304080, 'file_info was not uploaded to this conversation')
        if msg_type == 2:
            for reference in _MEDIA_REFERENCE.findall(body['markdown'].get('content', '')):
                if reference in deleted_urls:
                    raise Rejection(40035009, 'media-store image was deleted')
                if reference not in media_urls:
                    raise Rejection(40035010, 'media-store reference does not belong to this bot')
        if isinstance(body.get('keyboard'), dict):
            self._check_keyboard(body['keyboard'])

    @staticmethod
    def _check_keyboard(keyboard: dict) -> None:
        # 消息按钮 (msg-btn.md): at most 5 rows of 5 buttons, and action.type plus action.permission.type
        # are required. QQ accepts a button without permission but refuses every click on it, so the
        # send is rejected here to surface the bug where it is made. The table also marks visited_label,
        # style, data and unsupport_tips required, but the real platform sends and renders buttons without
        # them, so they are not enforced.
        content = keyboard.get('content')
        if content is None:
            return
        rows = content.get('rows', []) if isinstance(content, dict) else None
        if not isinstance(rows, list) or len(rows) > 5 or any(
                not isinstance(row, dict) or len(row.get('buttons', [])) > 5 for row in rows):
            raise Rejection(40034029, 'keyboard exceeds 5 rows or 5 buttons per row')
        for row in rows:
            for button in row.get('buttons', []):
                action = button.get('action') if isinstance(button, dict) else None
                permission = action.get('permission') if isinstance(action, dict) else None
                if not isinstance(action, dict) or not isinstance(action.get('type'), int):
                    raise Rejection(None, 'button action.type is required')
                if not isinstance(permission, dict) or not isinstance(permission.get('type'), int):
                    raise Rejection(None, 'button action.permission.type is required; QQ refuses clicks without it')

    def _check_passive(self, scene: str, conversation: str, body: dict) -> None:
        msg_id, event_id = body.get('msg_id'), body.get('event_id')
        if msg_id is not None and event_id is not None:
            raise Rejection(40034024, 'msg_id and event_id are mutually exclusive')
        if event_id is not None:
            event = self._events.get(event_id)
            if event is None:
                raise Rejection(40034025, 'unknown event_id')
            if event.event_type not in SEND_SCHEMAS[scene]['event_id_events']:
                raise Rejection(40034027, '{} does not accept replies'.format(event.event_type))
            if (event.scene, event.conversation) != (scene, conversation):
                raise Rejection(40034025, 'event_id belongs to another conversation')
            self._use(event, expired_code=40034026)
        if msg_id is None:
            return
        received = self._received.get(msg_id)
        if received is None:
            raise Rejection(40034024, 'unknown msg_id')
        private_reply = received.scene == 'group' and scene == 'c2c' and conversation == received.author_id
        if not private_reply and (received.scene, received.conversation) != (scene, conversation):
            raise Rejection(40034024, 'msg_id is unknown or belongs to another conversation')
        sequence = (msg_id, body.get('msg_seq', 1))
        if sequence in self._sequences:
            raise Rejection(40054005, 'duplicate msg_id + msg_seq')
        self._use(received, expired_code=40034128)
        self._sequences.add(sequence)

    @staticmethod
    def _use(association: _Association, *, expired_code: int) -> None:
        # Relationship events share their conversation's limits (docs/plugin-dev/reply.md, 回复关系事件).
        window, replies = PASSIVE_LIMITS[association.scene]
        if time.monotonic() - association.at > window:
            raise Rejection(expired_code, 'passive reply window exceeded')
        if association.replies >= replies:
            raise Rejection(40034128, 'passive reply count exceeded')
        association.replies += 1

    @staticmethod
    def check_image_upload(body: Any, stored: int) -> None:
        """Raise Rejection if the media store would refuse to prepare this image."""
        if stored >= MEDIA_STORE_LIMIT:
            raise Rejection(40035007, 'media store is full', violation=False)
        name, content_type = body.get('file_name', ''), body.get('content_type')
        if MEDIA_IMAGE_TYPES.get(name.rpartition('.')[2].lower()) != content_type:
            raise Rejection(40035001, 'file extension and Content-Type disagree')
        if not isinstance(body.get('file_size'), int) or body['file_size'] > MEDIA_IMAGE_MAX_BYTES:
            raise Rejection(40035002, 'image exceeds the size limit')
