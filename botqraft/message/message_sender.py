"""Synchronous validation/snapshot boundary for typed QQ operations."""
from collections.abc import Sequence
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any, Awaitable, Callable
from typing_extensions import Self

if TYPE_CHECKING:
    from botqraft.runtime import Runtime
    from botqraft.command.command_source import QQCommandSource
import asyncio
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import heapq
import math
import random
from threading import RLock, Timer
import time

from botqraft.event.qq_event import QQEvent
from botqraft.event.qq_interaction import QQInteraction
from botqraft.message.message_received import QQMessageReceived
from botqraft.message.message_receipt import QQMessageReceipt
from botqraft.message.user import C2C, Group, Route
from botqraft.message.media import QImage, QMediaBase
from botqraft.message.qtext.text import QMarkdown, QTextBase, QText, markdown_url
from botqraft.network.api_client import _InteractionAttempt
from botqraft.network.exception import NetworkError, NotReadyError, PlatformError, ResultUnknownError
from botqraft.utils.exception import PassiveReplyExpiredError


# Group events that accept a passive reply through their envelope ID and carry an integer Unix timestamp.
_RELATIONSHIP_EVENTS = ('GROUP_ADD_ROBOT', 'GROUP_BOT_RECV_SCOPE_CHANGE')
_UPLOAD_MAX_RETRIES = 5


@dataclass
class _Passive:
    first_seen: float
    expires_at: float
    sequence: int = 0


class MessageSender:
    """Validated QQ sends, deletes and interaction responses with payload snapshots."""
    # Platform passive-reply windows per scene (https://bot.q.qq.com/wiki/develop/api-v2/server-inter/message/overview.html).
    PASSIVE_LIFETIME = {'group': 3600, 'c2c': 3600}

    def __init__(self: Self, runtime: "Runtime") -> None:
        """Create the synchronous QQ operation validation and payload snapshot boundary.
        
        :param runtime: Runtime providing translation, network submission and the QQ API client.
        """
        self.runtime = runtime
        self._lock = RLock()
        self._passive: dict[tuple[str, str, str, str], _Passive] = {}
        self._expirations: list[tuple[float, tuple[str, str, str, str] | tuple[str, str]]] = []
        self._interactions: dict[str, float | None] = {}
        self._expiry_timer: Timer | None = None
        self._timer_deadline: float
        self._timer_generation = 0
        self._closed = False
        self._time_observation: tuple[float, float, str] | None = None
        self._time_warning_generation = 0
        # Strong references: the event loop only keeps weak references to running tasks.
        self._image_cleanups: set[asyncio.Task[None]] = set()


    def get_time_observation(self: Self) -> tuple[float, float, str] | None:
        """Return the latest valid receive-time clock observation.

        :return: Platform time minus local receive time in seconds, the local receive time in Unix seconds,
            and the offset status (``normal``, ``warning`` or ``error``), or None before the first valid observation.
        """
        with self._lock:
            return self._time_observation

    def _arm_expiry(self: Self) -> None:
        if self._expiry_timer is not None and self._expirations[0][0] < self._timer_deadline:
            self._expiry_timer.cancel()
            self._expiry_timer = None
        if not self._closed and self._expiry_timer is None and self._expirations:
            self._timer_deadline = self._expirations[0][0]
            delay = max(0, self._timer_deadline - time.monotonic())
            self._timer_generation += 1
            self._expiry_timer = Timer(delay, self._expire_passive, args=(self._timer_generation,))
            self._expiry_timer.daemon = True
            self._expiry_timer.start()

    def _expire_passive(self: Self, generation: int) -> None:
        with self._lock:
            if generation != self._timer_generation:
                return
            self._expiry_timer = None
            self._cleanup(time.monotonic())
            self._arm_expiry()

    def close(self: Self) -> None:
        """Stop passive expiry scheduling and discard retained passive contexts."""
        with self._lock:
            self._closed = True
            self._timer_generation += 1
            if self._expiry_timer is not None:
                self._expiry_timer.cancel()
                self._expiry_timer = None
            self._passive.clear()
            self._interactions.clear()
            self._expirations.clear()

    @staticmethod
    def _string(value: str | None, name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'{name} must be a non-empty string')
        return value

    @staticmethod
    def _incoming_route(event: QQEvent) -> Route:
        payload = event.raw_payload
        data = payload.get('d')
        if not isinstance(data, dict):
            raise ValueError('event has no object data')
        if payload.get('t') in ('GROUP_MESSAGE_CREATE', 'GROUP_AT_MESSAGE_CREATE', *_RELATIONSHIP_EVENTS):
            return Route.of('group', data.get('group_openid'), 'group_openid')
        if payload.get('t') == 'C2C_MESSAGE_CREATE':
            author = data.get('author')
            if not isinstance(author, dict):
                raise ValueError('message has no author')
            return Route.of('c2c', author.get('user_openid'), 'user_openid')
        raise ValueError('event does not have a supported message route')

    def _ready(self: Self) -> None:
        if not self.runtime.is_ready():
            raise NotReadyError('QQ runtime/gateway is not ready for new operations')

    def _cleanup(self: Self, now: float) -> None:
        while self._expirations and self._expirations[0][0] <= now:
            expiry, key = heapq.heappop(self._expirations)
            if key[0] == 'interaction':
                if self._interactions.get(key[1]) == expiry:
                    del self._interactions[key[1]]
                continue
            entry = self._passive.get(key)
            if entry is not None and entry.expires_at == expiry:
                del self._passive[key]

    @staticmethod
    def _platform_time(event: QQEvent) -> float:
        timestamp = event.raw_payload.get('d', {}).get('timestamp')
        relationship = event.raw_payload.get('t') in _RELATIONSHIP_EVENTS
        try:
            if relationship:
                if isinstance(timestamp, bool) or not isinstance(timestamp, int):
                    raise ValueError
                value = float(timestamp)
            else:
                if not isinstance(timestamp, str):
                    raise ValueError
                parsed = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                if parsed.tzinfo is None or parsed.utcoffset() is None:
                    raise ValueError
                value = parsed.timestamp()
            if not math.isfinite(value) or value <= 0:
                raise ValueError
            return value
        except (ValueError, TypeError, OverflowError, OSError):
            raise ValueError('passive context lacks a trustworthy original platform timestamp') from None

    def register_incoming(self: Self, event: QQEvent) -> None:
        """Record original supported incoming contexts and their platform-derived passive deadlines.
        
        :param event: Original QQ event; unsupported, malformed or already expired contexts are not retained.
        """
        if not isinstance(event, QQEvent):
            raise TypeError('incoming must be QQEvent')
        if self._closed:
            return
        kind = event.raw_payload.get('t')
        relationship = kind in _RELATIONSHIP_EVENTS
        if not relationship and kind not in ('GROUP_MESSAGE_CREATE', 'GROUP_AT_MESSAGE_CREATE', 'C2C_MESSAGE_CREATE'):
            return
        try:
            route = self._incoming_route(event)
            association = event.raw_payload.get('id') if relationship else event.raw_payload['d'].get('id')
            association = self._string(association, 'passive association id')
        except (ValueError, KeyError):
            return  # Parsing/command-source validation reports malformed incoming facts.
        field = 'event_id' if relationship else 'msg_id'
        key = (*route, field, association)
        now = time.monotonic()
        try:
            platform_time = self._platform_time(event)
        except ValueError:
            event._passive_deadline = float('-inf')
            return
        received_wall = time.time()
        offset = platform_time - received_wall
        status = 'error' if offset > 15 else 'warning' if offset > 5 else 'normal'
        with self._lock:
            self._time_observation = (offset, received_wall, status)
            generation = self.runtime.api_client.token_provider.refresh_generation
            warn = status == 'warning' and generation > self._time_warning_generation
            if warn:
                self._time_warning_generation = generation
        if warn:
            self.runtime.logger.warning('Platform time ahead by %.1fs; check system clock.', offset)
        event._timestamp_offset = offset
        if status == 'error':
            event._passive_deadline = float('-inf')
            return
        lifetime = self.PASSIVE_LIFETIME[route.scene]
        deadline = min(getattr(event, 'received_at', now) + lifetime,
                       now + lifetime - max(0, -offset))
        with self._lock:
            self._cleanup(now)
            if deadline <= now:
                event._passive_deadline = deadline
                return
            if key not in self._passive:
                first = getattr(event, 'received_at', now)
                entry = _Passive(first, deadline)
                self._passive[key] = entry
                heapq.heappush(self._expirations, (entry.expires_at, key))
                self._arm_expiry()
            entry = self._passive[key]
            event._passive_deadline = entry.expires_at

    def _passive_seq(self: Self, route: Route, field: str, association: str, context: QQEvent | None) -> int:
        if not isinstance(context, QQEvent):
            raise ValueError('passive sending requires the original incoming event')
        if self._incoming_route(context) != route:
            raise ValueError('passive context belongs to a different conversation')
        expected = context.raw_payload.get('id') if field == 'event_id' else context.raw_payload['d'].get('id')
        if expected != association:
            raise ValueError('passive id does not match the original incoming event')
        if getattr(context, '_timestamp_offset', 0) > 15:
            raise ValueError('platform timestamp is more than 15 seconds ahead of local receive time')
        key = (*route, field, association)
        now = time.monotonic()
        with self._lock:
            self._cleanup(now)
            entry = self._passive.get(key)
            if entry is None or now >= entry.expires_at or now >= getattr(context, '_passive_deadline', float('-inf')):
                raise PassiveReplyExpiredError('passive association is expired or was not registered on receipt')
            entry.sequence += 1
            return entry.sequence

    def _reference(self: Self, message: QQMessageReceived | QQMessageReceipt | None, route: Route) -> dict[str, str] | None:
        if message is None:
            return None
        if isinstance(message, QQMessageReceived):
            message_route = self._incoming_route(message)
            data = message.raw_payload.get('d', {})
            ext = data.get('message_scene', {}).get('ext') if isinstance(data.get('message_scene'), dict) else None
            index = None
            if isinstance(ext, list):
                for item in ext:
                    if isinstance(item, str) and item.startswith('msg_idx='):
                        index = item.partition('=')[2]
                        break
        elif isinstance(message, QQMessageReceipt):
            message_route = (message.scene, message.conversation)
            ext = message.raw_response.get('ext_info')
            index = ext.get('ref_idx') if isinstance(ext, dict) else None
        else:
            raise TypeError('refer_msg must be QQMessageReceived, QQMessageReceipt or None')
        if message_route != route:
            raise ValueError('reference belongs to a different conversation')
        return {'message_id': self._string(index, 'reference index')}

    def _content(self: Self, message: str | QTextBase) -> tuple[dict[str, Any], dict[str, QImage]]:
        if not isinstance(message, (str, QTextBase)):
            raise TypeError('message must be str, QTextBase or QMediaBase')
        evaluated = self.runtime.translation_manager.evaluate(message)
        text = QText(evaluated) if isinstance(evaluated, str) else evaluated
        if not isinstance(text, QTextBase):
            raise TypeError('evaluated message must be str or QTextBase')
        images = dict(text._images) if isinstance(text, QMarkdown) else {}
        payload = deepcopy(text._encode() if images else text.to_payload())
        if not isinstance(payload, dict):
            raise TypeError('message encoder must return a dict')
        # QQ does not render mention tags in plain-text messages yet; keep sending them until the platform adapts.
        if payload.get('msg_type') == 0 and '<qqbot-at-user ' in payload.get('content', ''):
            self.runtime.logger.warning('QQ does not render QTextAt mentions in plain-text messages yet; combine them into QMarkdown to show @')
        return payload, images

    def send(self: Self, target: Group | C2C, message: str | QTextBase | QMediaBase, *, refer_msg: QQMessageReceived | QQMessageReceipt | None = None, suggestions: Sequence[str] | None = None) -> Future[QQMessageReceipt]:
        """Validate routing and content synchronously, snapshot the payload, then submit an active send.
        
        :param target: Group or C2C conversation target.
        :param message: Literal or typed QQ text, or media uploaded to the target conversation before sending. Existing delayed translation objects are evaluated before payload snapshotting.
        :param refer_msg: Optional received message or receipt reference from the same conversation.
        :param suggestions: Up to three non-blank prompts for C2C text or Markdown. Groups omit them.
        :return: A future yielding the successful receipt or the network operation exception.
        """
        if not isinstance(target, (Group, C2C)):
            raise TypeError('target must be Group or C2C')
        return self._send(target.route(), message, refer_msg=refer_msg, suggestions=suggestions)

    def _send(self: Self, route: Route, message: str | QTextBase | QMediaBase, *,
              refer_msg: QQMessageReceived | QQMessageReceipt | None = None, suggestions: Sequence[str] | None = None,
              msg_id: str | None = None, event_id: str | None = None, passive_context: QQEvent | None = None,
              passive_route: Route | None = None) -> Future[QQMessageReceipt]:
        # Passive callers pass exactly one validated association ID together with its original event.
        media = message if isinstance(message, QMediaBase) else None
        payload, images = ({}, {}) if media is not None else self._content(message)
        if suggestions is not None:
            if isinstance(suggestions, str) or not isinstance(suggestions, Sequence):
                raise TypeError('suggestions must be a list or tuple of strings')
            if suggestions and media is not None:
                raise ValueError('media messages cannot carry suggestions')
            if len(suggestions) > 3:
                raise ValueError('at most three suggestions are allowed')
            for text in suggestions:
                if not isinstance(text, str):
                    raise TypeError('each suggestion must be a string')
                if not text.strip():
                    raise ValueError('suggestions cannot be blank')
            if suggestions and route.scene == 'c2c':
                payload['suggest_prompt'] = [{'text': text} for text in suggestions]
        reference = self._reference(refer_msg, route)
        if reference is not None:
            payload['message_reference'] = reference
        self._ready()
        deadline = None
        if msg_id is not None or event_id is not None:
            field, association = ('msg_id', msg_id) if msg_id is not None else ('event_id', event_id)
            sequence = self._passive_seq(passive_route or route, field, association, passive_context)
            deadline = passive_context._passive_deadline
            payload[field] = association
            if msg_id is not None:
                payload['msg_seq'] = sequence

        async def send_snapshot() -> QQMessageReceipt:
            stored: list[str] = []
            try:
                if media is not None:
                    payload['msg_type'] = 7
                    payload['media'] = {'file_info': await self._upload_media(route, media)}
                if images:
                    payload['markdown']['content'] = await self._upload_markdown_images(payload['markdown']['content'], images, stored)
                if (media is not None or images) and deadline is not None and time.monotonic() >= deadline:
                    raise PassiveReplyExpiredError('passive reply window ended during media upload')
                raw = await self.runtime.api_client.send_message(route, payload)
                return QQMessageReceipt(raw, *route)
            finally:
                if stored:
                    # Shielded so cancelling the send still attempts every deletion; the task set keeps it alive.
                    cleanup = asyncio.ensure_future(self._delete_markdown_images(stored))
                    self._image_cleanups.add(cleanup)
                    cleanup.add_done_callback(self._image_cleanups.discard)
                    await asyncio.shield(cleanup)

        return self.runtime.network_loop.submit(send_snapshot(), operation=f'send {route.scene} message')

    async def _upload_markdown_images(self: Self, content: str, images: dict[str, QImage], stored: list[str]) -> str:
        """Upload the images still referenced by content to the QQ media store and substitute their references.

        :param stored: Receives the image ID of every completed upload, for deletion after the send attempt.
        """
        api = self.runtime.api_client
        timeout = self.runtime.get_config().http.timeout
        urls: dict[int, str] = {}
        for placeholder, image in images.items():
            # Templates may drop a field (e.g. a translation not using it); never upload unused images.
            if placeholder not in content:
                continue
            if id(image) not in urls:
                name, content_type, data, md5, sha1 = await asyncio.to_thread(image._markdown_upload)
                plan = await api.prepare_media_image(name, len(data), content_type, md5, sha1)
                await api.upload_part(plan['presigned_url'], data, timeout, content_type=content_type, operation='upload markdown image')
                done = await api.complete_media_image(plan['upload_id'], md5)
                stored.append(done['image_id'])
                urls[id(image)] = done['url']
            content = content.replace(placeholder, markdown_url(urls[id(image)]))
        return content

    async def _delete_markdown_images(self: Self, image_ids: list[str]) -> None:
        # Sent messages keep QQ's own copy, so store entries only count against the 100-image quota.
        for image_id in image_ids:
            try:
                await self.runtime.api_client.delete_media_image(image_id)
            except Exception as error:
                self.runtime.logger.warning('Could not delete Markdown image %s from the QQ media store: %s', image_id, error)

    async def _upload_media(self: Self, route: Route, media: QMediaBase) -> str:
        api = self.runtime.api_client
        if media.url is not None:
            return (await api.upload_media_url(route, media.file_type, media.url, media.name))['file_info']
        reader = media._open()
        try:
            digest = await asyncio.to_thread(reader.digest)
            plan = await api.upload_prepare(route, media.file_type, media.name, digest)
            parts = plan['parts']
            config = plan.get('upload_config', {})
            retry_timeout = config.get('retry_timeout', 300)
            retry_delay = config.get('retry_delay', 1)
            size = digest['size']
            block_size = int(plan['block_size']) if parts else 0
            for position, part in enumerate(parts):
                # Byte offsets follow plan order; part['index'] is only echoed back to the platform.
                offset = position * block_size
                chunk, chunk_md5 = await asyncio.to_thread(reader.read_part, offset, min(block_size, size - offset))
                url = part['presigned_url']
                await self._retry_upload_step(lambda timeout: api.upload_part(url, chunk, timeout), retry_timeout, retry_delay)
                await self._retry_upload_step(
                    lambda timeout: api.upload_part_finish(route, plan['upload_id'], part['index'], len(chunk), chunk_md5, timeout),
                    retry_timeout, retry_delay)
            return (await api.upload_media_merge(route, media.file_type, plan['upload_id'], media.name))['file_info']
        finally:
            await asyncio.to_thread(reader.close)

    async def _retry_upload_step(self: Self, step: Callable[[float], Awaitable[None]], retry_timeout: int, retry_delay: int) -> None:
        # Only per-chunk steps are retried: repeating them cannot produce a duplicate message.
        # Cancellation propagates from these steps, so it is never mistaken for a retryable failure.
        if retry_timeout <= 0:
            return await step(self.runtime.get_config().http.timeout)
        deadline = time.monotonic() + retry_timeout
        retries = 0
        while True:
            try:
                return await step(deadline - time.monotonic())
            except NetworkError as error:
                delay = interval = max(retry_delay, 1)
                # upload_config paces 40093001 until retry_timeout. Other failures follow QQ's general policy:
                # https://bot.q.qq.com/wiki/develop/api-v2/dev-prepare/api-call-guide.html
                if error.err_code != 40093001:
                    if not (isinstance(error, ResultUnknownError) or error.retryable) or retries == _UPLOAD_MAX_RETRIES:
                        raise
                    delay = interval * 2 ** retries + random.uniform(0, 1)
                    retries += 1
                delay = max(delay, error.retry_after or 0)
                # Leave every retry at least 1 s; aiohttp treats a nonpositive timeout as no timeout.
                if time.monotonic() + delay + 1 >= deadline:
                    raise
                await asyncio.sleep(delay)

    def _reply_origin(self: Self, source: "QQCommandSource") -> tuple[QQMessageReceived, str]:
        from botqraft.command.command_source import QQCommandSource
        if not isinstance(source, QQCommandSource) or source._runtime is not self.runtime:
            raise TypeError('reply requires a real QQ source from this Runtime')
        msg_id = self._string(source.msg_id, 'source msg_id')
        origin = source.message_received
        if not isinstance(origin, QQMessageReceived):
            raise ValueError('source has no original incoming message')
        return origin, msg_id

    def reply(self: Self, source: "QQCommandSource", message: str | QTextBase | QMediaBase, *, refer_msg: QQMessageReceived | QQMessageReceipt | bool | None = None, suggestions: Sequence[str] | None = None) -> Future[QQMessageReceipt]:
        """Submit a passive reply to the command source's original conversation.
        
        :param source: QQ command source with an original incoming message and non-empty message ID.
        :param message: Literal or typed QQ text, or media uploaded before the passive reply is sent.
        :param refer_msg: True quotes the original message; False or None omits quoting, otherwise a same-conversation message or receipt.
        :param suggestions: Up to three non-blank prompts for C2C text or Markdown. Groups omit them.
        :return: A future yielding the successful receipt or the operation exception.
        """
        origin, msg_id = self._reply_origin(source)
        if refer_msg is True:
            refer_msg = origin
        elif refer_msg is False:
            refer_msg = None
        with source.preferred_language_context():
            return self._send(self._incoming_route(origin), message, refer_msg=refer_msg, suggestions=suggestions,
                              msg_id=msg_id, passive_context=origin)

    def reply_private(self: Self, source: "QQCommandSource", message: str | QTextBase | QMediaBase, *, suggestions: Sequence[str] | None = None) -> Future[QQMessageReceipt]:
        """Send to the author in C2C using the original conversation's passive window and sequence.

        :param source: Original QQ command source from this runtime.
        :param message: Text evaluated in the source's preferred language, or media uploaded to C2C.
        :param suggestions: Up to three non-blank prompts for text or Markdown.
        :return: A future yielding the C2C receipt or the operation exception.
        """
        origin, msg_id = self._reply_origin(source)
        passive_route = self._incoming_route(origin)
        target = passive_route
        if passive_route.scene == 'group':
            # Observed author.id equals the sender's C2C user_openid; QQ does not document this.
            author = origin.raw_payload['d'].get('author')
            target = Route.of('c2c', author.get('id') if isinstance(author, dict) else None, 'author.id')
        with source.preferred_language_context():
            return self._send(target, message, suggestions=suggestions, msg_id=msg_id, passive_context=origin,
                              passive_route=passive_route)

    def reply_event(self: Self, event: QQEvent, message: str | QTextBase | QMediaBase, *, refer_msg: QQMessageReceived | QQMessageReceipt | None = None) -> Future[QQMessageReceipt]:
        """Submit a passive group reply associated with an original supported relationship event.
        
        :param event: Original GROUP_ADD_ROBOT or GROUP_BOT_RECV_SCOPE_CHANGE event with a valid event ID.
        :param message: Literal or typed QQ text, or media uploaded before the passive reply is sent.
        :param refer_msg: Optional received message or receipt reference from the same conversation.
        :return: A future yielding the successful receipt or the operation exception.
        """
        if not isinstance(event, QQEvent) or event.raw_payload.get('t') not in _RELATIONSHIP_EVENTS:
            raise TypeError(f'reply_event requires {" or ".join(_RELATIONSHIP_EVENTS)} QQEvent')
        route = self._incoming_route(event)
        event_id = self._string(event.raw_payload.get('id'), 'event_id')
        return self._send(route, message, refer_msg=refer_msg, event_id=event_id, passive_context=event)

    def delete_message(self: Self, message: QQMessageReceived | QQMessageReceipt) -> Future[None]:
        """Validate message routing facts and submit deletion of a received or sent message.
        
        :param message: Original received message or send receipt containing the message ID and route.
        :return: A future completed with None on successful deletion or with the operation exception.
        """
        if isinstance(message, QQMessageReceived):
            route = self._incoming_route(message)
            id = self._string(message.raw_payload['d'].get('id'), 'message id')
        elif isinstance(message, QQMessageReceipt):
            route = Route.of(message.scene, message.conversation, 'conversation')
            id = self._string(message.raw_response.get('id'), 'message id')
        else:
            raise TypeError('delete_message requires QQMessageReceived or QQMessageReceipt')
        self._ready()
        return self.runtime.network_loop.submit(self.runtime.api_client.delete_message(route, id),
                                                operation=f'delete {route.scene} message')

    def delete_message_with_id(self: Self, target: Group | C2C, id: str) -> Future[None]:
        """Validate a target and explicit message ID, then submit deletion.
        
        :param target: Group or C2C conversation containing the message.
        :param id: Non-empty official message ID to delete.
        :return: A future completed with None on successful deletion or with the operation exception.
        """
        if not isinstance(target, (Group, C2C)):
            raise TypeError('target must be Group or C2C')
        route = target.route()
        id = self._string(id, 'message id')
        self._ready()
        return self.runtime.network_loop.submit(self.runtime.api_client.delete_message(route, id),
                                                operation=f'delete {route.scene} message')

    def respond_interaction(self: Self, event: QQInteraction, code: Enum | int) -> Future[None]:
        """Validate and submit one response for an interaction ID.
        
        :param event: Received QQ interaction with a valid original interaction ID.
        :param code: An integer from 0 through 5 or an enum with such an integer value; booleans are rejected.
        :return: A future completed with None on success. Success and uncertain PUT outcomes reserve the ID for 300 seconds.
        """
        if not isinstance(event, QQInteraction):
            raise TypeError('respond_interaction requires QQInteraction')
        value = code.value if isinstance(code, Enum) else code
        if isinstance(value, bool) or not isinstance(value, int) or value not in range(6):
            raise ValueError('interaction response code must be an integer from 0 through 5')
        data = event.raw_payload.get('d')
        id = self._string(data.get('id') if isinstance(data, dict) else None, 'interaction id')
        self._ready()
        with self._lock:
            self._cleanup(time.monotonic())
            if id in self._interactions:
                raise ValueError('this interaction response is already submitted')
            self._interactions[id] = None
        started = cancelled = False

        def release_unstarted(done: Future[None]) -> None:
            nonlocal cancelled
            if done.cancelled():
                with self._lock:
                    if not started:
                        cancelled = True
                        self._interactions.pop(id, None)

        async def respond_snapshot() -> None:
            nonlocal started
            with self._lock:
                if cancelled:
                    return
                started = True
            attempt = _InteractionAttempt()
            rejected = False
            try:
                await self.runtime.api_client.respond_interaction(id, value, attempt=attempt)
            except PlatformError:
                rejected = True
                raise
            finally:
                with self._lock:
                    if rejected or not attempt.sent or self._closed:
                        self._interactions.pop(id, None)
                    else:
                        expiry = time.monotonic() + 300
                        self._interactions[id] = expiry
                        heapq.heappush(self._expirations, (expiry, ('interaction', id)))
                        self._arm_expiry()

        try:
            future = self.runtime.network_loop.submit(respond_snapshot(), operation='respond interaction')
        except BaseException:
            with self._lock:
                self._interactions.pop(id, None)
            raise
        future.add_done_callback(release_unstarted)
        return future
