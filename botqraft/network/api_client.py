"""Internal typed QQ OpenAPI client. No generic public request escape hatch."""
from __future__ import annotations
from typing import TYPE_CHECKING, Any, Callable, Mapping, Sequence, TypeVar
from typing_extensions import Self

if TYPE_CHECKING:
    from botqraft.runtime import Runtime
    from botqraft.message.user import Route, Scene
import asyncio
from collections import deque
from dataclasses import dataclass
import json as json_module
import math
import time
from types import SimpleNamespace
from urllib.parse import quote

import aiohttp
from botqraft.logging.logger import log_raw_response
from botqraft.message.query_data import GroupAnnouncementPage, GroupBotState, GroupInfo, UserInfo
from botqraft.utils.serializer import QQSerializable

from .access_token_provider import AccessTokenProvider
from .exception import ErrorCategory, MessageAlreadyDeletedError, NetworkError, PlatformError, ResultUnknownError, sanitize

_ModelT = TypeVar('_ModelT', bound=QQSerializable)


# Categories derive from the documented public and per-interface numeric tables.
_AUTH = {11241, 11243}
_PERMISSION = {11282, 11253, 11254, 11264, 11265, 304004, 304036, 304064,
               40034101, 40034105, 40034127, 40054002, 40054003, 40054004,
               40054013, 40062003, 630003}
_TRANSIENT = {11281, 11252, 11263, 11242, 40030009, 630004, 630005, 40054006}
_RATE = {20028, 40034100}
_INVALID = {11251, 11261, 11262, 11275, 12002, 22006, 304061, 304062, 304080,
            304103, 305007, 306009, 340069, 50059, 630001, 630007, 630008,
            40030001, 40030006, 40030008, 40030011, 40030012, 40030013, 40030015,
            40030016, 40030018, 40030020, 40030021, 40034005, 40034006, 40034008,
            40034009, 40034010, 40034011, 40034024, 40034025, 40034026, 40034027,
            40034029, 40034106, 40034108, 40034109, 40034124, 40034128, 40054005,
            40054007, 40054010, 40054018, 40061001, 40061002, 40064004}

# Deletion rejections for a recalled message, mapped to whether this bot recalled it:
# https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_messages_message_id.delete.html
_DELETED_BY_BOT = {40064010: True, 40064009: False}


def _category(status: int, code: int | None, credential: bool) -> ErrorCategory:
    if credential:
        if code == 100001:
            return ErrorCategory.RATE_LIMIT
        if code in (100007, 100016, 10004):
            return ErrorCategory.AUTHENTICATION
    # Only err_code decides these: https://bot.q.qq.com/wiki/develop/api-v2/dev-prepare/api-call-guide.html
    elif code is not None and 50000000 <= code <= 59999999:
        return ErrorCategory.TRANSIENT
    elif code == 40011027:  # Access token invalid or expired.
        return ErrorCategory.AUTHENTICATION
    if status == 401 or code in _AUTH:
        return ErrorCategory.AUTHENTICATION
    if status == 403 or code in _PERMISSION:
        return ErrorCategory.PERMISSION
    if status == 429 or code in _RATE:
        return ErrorCategory.RATE_LIMIT
    if status >= 500 or code in _TRANSIENT:
        return ErrorCategory.TRANSIENT
    if 400 <= status < 500 or code in _INVALID:
        return ErrorCategory.INVALID_REQUEST
    return ErrorCategory.PLATFORM


def _id(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{name} must be a non-empty string')
    return quote(value, safe='')


def _positive_size(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return value if isinstance(value, int) and value > 0 else None


def _scene(scene: str | Scene) -> str:
    scene = getattr(scene, 'value', scene)
    if scene not in ('group', 'c2c'):
        raise ValueError('Only group and c2c are supported')
    return scene


@dataclass
class _InteractionAttempt:
    sent: bool = False


class ApiClient:
    BASE_URL = 'https://api.bot.qq.com'

    def __init__(self: Self, runtime: Runtime) -> None:
        """Create the internal QQ HTTP client and shared access-token provider.
        
        :param runtime: Runtime supplying configuration and protocol logging.
        """
        self.runtime = runtime
        self._session: aiohttp.ClientSession | None = None
        self._closed = False
        self._base_url = self.BASE_URL
        self.token_provider = AccessTokenProvider(runtime, self._request)
        self._panel_writes: deque[float] = deque()
        self._panel_queries: deque[float] = deque()
        self._panel_write_lock = asyncio.Lock()
        self._panel_query_lock = asyncio.Lock()

    async def start(self: Self) -> None:
        """Open the HTTP session and acquire an initial access token."""
        if self._session is not None or self._closed:
            raise RuntimeError('ApiClient may be started only once')
        trace = aiohttp.TraceConfig()

        async def headers_sent(session: aiohttp.ClientSession, context: SimpleNamespace, params: aiohttp.TraceRequestHeadersSentParams) -> None:
            request = context.trace_request_ctx
            if request is not None:
                # aiohttp 3.14.4 (client.py:739-921) retries PUT on disconnect. Never replay an acknowledgement.
                if isinstance(request, _InteractionAttempt) and request.sent:
                    raise ResultUnknownError('respond interaction disconnected after sending headers')
                request.sent = True

        trace.on_request_headers_sent.append(headers_sent)
        self._session = aiohttp.ClientSession(trace_configs=[trace])
        await self.token_provider.get_token()

    async def close(self: Self) -> None:
        """Close token-refresh work and the HTTP session."""
        self._closed = True
        await self.token_provider.close()
        if self._session is not None:
            await self._session.close()

    async def _request(self: Self, method: str, path: str, *, json: Mapping[str, Any] | None = None, params: Mapping[str, str | int | float] | None = None, credential: bool = False,
                       operation: str, allow_empty: bool = False, required: Sequence[str] = (), validate: Callable[[dict[str, Any]], str | None] | None = None,
                       timeout: float | None = None, propagate_cancel: bool = False,
                       interaction: _InteractionAttempt | None = None) -> dict[str, Any]:
        if self._session is None or self._closed:
            raise RuntimeError('ApiClient is not open')
        token = None if credential else await self.token_provider.get_token()
        headers = {'Content-Type': 'application/json; charset=utf-8'}
        if token is not None:
            headers['Authorization'] = 'QQBot ' + token
        config = self.runtime.get_config()
        timeout = aiohttp.ClientTimeout(total=config.http.timeout if timeout is None else timeout)
        context = interaction if interaction is not None else SimpleNamespace(sent=False)
        status = None
        trace_id = None
        modifying = method != 'GET'
        try:
            async with self._session.request(method, self._base_url + path, json=json, params=params,
                                             headers=headers, timeout=timeout, allow_redirects=False,
                                             trace_request_ctx=context) as response:
                status = response.status
                trace_id = response.headers.get('X-Tps-trace-ID')
                trace_id = sanitize(trace_id, self.token_provider.secrets) if trace_id else None
                raw = await response.read()
                secrets = self.token_provider.secrets
                log_raw_response(self.runtime, 'HTTP', raw, operation=operation, http_code=status)
                try:
                    data = json_module.loads(raw) if raw else {}
                except (ValueError, UnicodeError):
                    evidence = {'http_code': status, 'trace_id': sanitize(trace_id, secrets) if trace_id else None}
                    cls = ResultUnknownError if modifying and 200 <= status < 300 else PlatformError
                    raise cls('response is not valid JSON', **evidence) from None
                if not isinstance(data, dict):
                    cls = ResultUnknownError if modifying and 200 <= status < 300 else PlatformError
                    raise cls('response is not a JSON object', http_code=status, trace_id=trace_id)
                key = 'code' if credential else 'err_code'
                code = data.get(key)
                if code is not None and (isinstance(code, bool) or not isinstance(code, int)):
                    cls = ResultUnknownError if modifying and 200 <= status < 300 else PlatformError
                    raise cls('invalid business error code', http_code=status, trace_id=trace_id)
                evidence = {'http_code': status, key: code,
                            'message': sanitize(data['message'], secrets) if 'message' in data else None,
                            'trace_id': sanitize(data.get('trace_id', trace_id), secrets) if data.get('trace_id', trace_id) else None}
                retry_after = response.headers.get('Retry-After')
                try:
                    delay = float(retry_after) if retry_after else None
                    evidence['retry_after'] = max(0, delay) if delay is not None and math.isfinite(delay) else None
                except ValueError:
                    pass
                if code in (304023, 304024):
                    raise ResultUnknownError(operation + ' awaiting platform audit', **evidence)
                if code not in (None, 0) or not 200 <= status < 300:
                    category = _category(status, code, credential)
                    if category == ErrorCategory.AUTHENTICATION and token is not None:
                        self.token_provider.invalidate(token)
                    raise PlatformError(operation + ' rejected', category=category, **evidence)
                # Interface success data confirms a creation/update independently
                # of status; audit business codes above never count as completion.
                if status in (201, 202) and not required and validate is None:
                    raise ResultUnknownError(operation + ' accepted asynchronously, outcome unconfirmed', **evidence)
                if not raw and not allow_empty:
                    cls = ResultUnknownError if modifying else PlatformError
                    raise cls('missing response body', **evidence)
                for field in required:
                    if not isinstance(data.get(field), str) or not data[field]:
                        cls = ResultUnknownError if modifying else PlatformError
                        raise cls('missing response field ' + field, **evidence)
                if validate is not None:
                    reason = validate(data)
                    if reason is not None:
                        cls = ResultUnknownError if modifying else PlatformError
                        raise cls(reason, **evidence)
                return data
        except asyncio.CancelledError:
            if modifying and context.sent and not propagate_cancel:
                raise ResultUnknownError(operation + ' interrupted after request headers were sent',
                                         http_code=status, trace_id=trace_id) from None
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as error:
            # Fetching a token is safe to repeat, so an interrupted fetch leaves the waiting operation definitely unsent.
            cls = ResultUnknownError if modifying and context.sent and not credential else NetworkError
            # No URL/header/response dump: aiohttp exceptions may retain authorization.
            reason = sanitize(f'{operation}: {type(error).__name__}', self.token_provider.secrets)
            raise cls(reason, http_code=status, trace_id=trace_id) from None

    async def get_gateway(self: Self) -> str:
        """Discover the QQ websocket gateway URL.
        
        :return: Gateway websocket URL reported by QQ.
        """
        data = await self._request('GET', '/gateway', operation='gateway discovery', required=('url',))
        return data['url']

    async def send_message(self: Self, route: Route, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Send a message to a supported QQ conversation without automatic replay.
        
        :param route: Validated conversation route.
        :param payload: Open QQ message protocol fields.
        :return: Validated platform response containing the sent message identifier.
        """
        return await self._request('POST', f'{route.path}/messages',
                                   json=payload, operation='send message', required=('id',))

    async def delete_message(self: Self, route: Route, id: str) -> None:
        """Delete a QQ conversation message by its platform identifier.
        
        :param route: Validated conversation route.
        :param id: Platform message or interaction identifier.
        :raises MessageAlreadyDeletedError: The message was already recalled.
        """
        try:
            await self._request('DELETE', f'{route.path}/messages/{_id(id, "message id")}',
                                operation='delete message', allow_empty=True)
        except PlatformError as error:
            if error.err_code not in _DELETED_BY_BOT:
                raise
            raise MessageAlreadyDeletedError(
                error.reason, by_bot=_DELETED_BY_BOT[error.err_code], category=error.category,
                http_code=error.http_code, err_code=error.err_code, message=error.message,
                trace_id=error.trace_id, retry_after=error.retry_after) from None

    async def _query(self: Self, path: str, model: type[_ModelT], *, operation: str,
                     params: Mapping[str, str | int] | None = None) -> _ModelT:
        parsed: _ModelT

        def parse(data: dict[str, Any]) -> str | None:
            nonlocal parsed
            try:
                parsed = model.deserialize(data)
            except TypeError as error:
                # The serializer names the mismatched types only, never the received values.
                return f'{operation} returned invalid field types: {error}'

        await self._request('GET', path, params=params, operation=operation, validate=parse)
        return parsed

    async def get_user_info(self: Self, route: Route) -> UserInfo:
        """Query the profile and active-message switch of a user.

        :param route: Validated C2C route.
        :return: Parsed user information.
        """
        return await self._query(f'{route.path}/info', UserInfo, operation='get user info')

    async def get_group_info(self: Self, route: Route) -> GroupInfo:
        """Query the basic information of a group.

        :param route: Validated group route.
        :return: Parsed group information.
        """
        return await self._query(f'{route.path}/info', GroupInfo, operation='get group info')

    async def get_group_bot_state(self: Self, route: Route) -> GroupBotState:
        """Query this bot's role, permissions and message settings in a group.

        :param route: Validated group route.
        :return: Parsed bot state.
        """
        return await self._query(f'{route.path}/bot_state', GroupBotState, operation='get group bot state')

    async def get_group_announcements(self: Self, route: Route, limit: int, cursor: str) -> GroupAnnouncementPage:
        """Query one page of group announcements.

        :param route: Validated group route.
        :param limit: Page size, 1 to 50.
        :param cursor: The next_cursor of the previous page, empty for the first page.
        :return: Parsed announcement page.
        """
        return await self._query(f'{route.path}/announces', GroupAnnouncementPage, operation='get group announcements',
                                 params={'limit': limit, 'cursor': cursor})

    async def upload_media_url(self: Self, route: Route, file_type: int, url: str, file_name: str | None) -> dict[str, Any]:
        """Ask QQ to download a public URL into the conversation's media store without sending a message.

        :param route: Validated conversation route; uploads are bound to it.
        :param file_type: QQ media type, 1 to 4.
        :param url: Public http(s) media URL.
        :param file_name: Optional file name shown by QQ.
        :return: Validated upload response containing file_info.
        """
        body = {'file_type': file_type, 'url': url, 'srv_send_msg': False}
        if file_name is not None:
            body['file_name'] = file_name
        return await self._request('POST', f'{route.path}/files', json=body,
                                   operation='upload media', required=('file_info',))

    async def upload_prepare(self: Self, route: Route, file_type: int, file_name: str, digest: Mapping[str, str | int]) -> dict[str, Any]:
        """Start a chunked media upload and return its validated upload plan.

        :param route: Validated conversation route; uploads are bound to it.
        :param file_type: QQ media type, 1 to 4.
        :param file_name: File name shown by QQ.
        :param digest: Whole-file size, md5, sha1 and md5_10m.
        :return: Response with upload_id, ordered parts and optional upload_config.
        """
        body = {'file_type': file_type, 'file_size': str(digest['size']), 'file_name': file_name,
                'md5': digest['md5'], 'sha1': digest['sha1'], 'md5_10m': digest['md5_10m']}
        return await self._request('POST', f'{route.path}/upload_prepare', json=body,
                                   operation='prepare media upload', required=('upload_id',),
                                   validate=lambda data: self._validate_upload_plan(data, int(digest['size'])))

    async def upload_part(self: Self, url: str, data: bytes, timeout: float, *, content_type: str | None = None,
                          operation: str = 'upload media part') -> None:
        """PUT bytes to a presigned URL. The URL is a credential and never appears in logs or errors.

        :param url: Presigned upload URL from upload_prepare or prepare_media_image.
        :param data: Chunk or file bytes.
        :param timeout: Total seconds allowed for this attempt.
        :param content_type: Content-Type header; the media store requires the type declared in prepare.
        :param operation: Operation name used in errors.
        """
        if self._session is None or self._closed:
            raise RuntimeError('ApiClient is not open')
        context = SimpleNamespace(sent=False)
        status = None
        headers = {'Content-Type': content_type} if content_type is not None else None
        try:
            async with self._session.put(url, data=data, headers=headers, timeout=aiohttp.ClientTimeout(total=timeout),
                                         allow_redirects=False, trace_request_ctx=context) as response:
                status = response.status
                await response.read()
                if not 200 <= status < 300:
                    raise PlatformError(operation + ' rejected', category=_category(status, None, False), http_code=status)
        # A presigned PUT cannot create a message, so cancellation stays cancellation instead of an unknown result.
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as error:
            cls = ResultUnknownError if context.sent else NetworkError
            raise cls(f'{operation}: {type(error).__name__}', http_code=status) from None

    async def upload_part_finish(self: Self, route: Route, upload_id: str, index: int, size: int, md5: str, timeout: float) -> None:
        """Confirm that one chunk was stored.

        :param route: Route used by upload_prepare.
        :param upload_id: Upload task identifier.
        :param index: Part index from the upload plan.
        :param size: Actual chunk size in bytes.
        :param md5: Chunk MD5 hex digest.
        :param timeout: Total seconds allowed for this attempt.
        """
        await self._request('POST', f'{route.path}/upload_part_finish',
                            json={'upload_id': upload_id, 'part_index': index, 'block_size': str(size), 'md5': md5},
                            operation='finish media part', allow_empty=True, timeout=timeout, propagate_cancel=True)

    async def upload_media_merge(self: Self, route: Route, file_type: int, upload_id: str, file_name: str) -> dict[str, Any]:
        """Merge uploaded chunks and return the response containing file_info.

        :param route: Route used by upload_prepare.
        :param file_type: QQ media type, 1 to 4.
        :param upload_id: Upload task identifier.
        :param file_name: File name shown by QQ.
        :return: Validated upload response containing file_info.
        """
        return await self._request('POST', f'{route.path}/files',
                                   json={'file_type': file_type, 'srv_send_msg': False,
                                         'file_name': file_name, 'upload_id': upload_id},
                                   operation='merge media upload', required=('file_info',))

    async def prepare_media_image(self: Self, file_name: str, file_size: int, content_type: str, md5: str, sha1: str) -> dict[str, Any]:
        """Start a Markdown image upload to the bot's QQ media store.

        :param file_name: File name whose extension matches content_type.
        :param file_size: Size in bytes.
        :param content_type: image/png, image/jpeg, image/gif or image/webp.
        :param md5: Whole-file MD5 hex digest.
        :param sha1: Whole-file SHA-1 hex digest.
        :return: Response with upload_id and the presigned_url to PUT the bytes to.
        """
        body = {'file_name': file_name, 'file_size': file_size, 'content_type': content_type, 'md5': md5, 'sha1': sha1}
        return await self._request('POST', '/v2/media-images/prepare', json=body,
                                   operation='prepare markdown image', required=('upload_id', 'presigned_url'))

    async def complete_media_image(self: Self, upload_id: str, md5: str) -> dict[str, Any]:
        """Finish a media store upload and return its Markdown reference.

        :param upload_id: Upload task identifier from prepare_media_image.
        :param md5: MD5 hex digest of the uploaded bytes, compared by QQ with the stored object.
        :return: Response with image_id and the ``qqbot-media://`` url.
        """
        return await self._request('POST', '/v2/media-images/complete', json={'upload_id': upload_id, 'md5': md5},
                                   operation='complete markdown image', required=('image_id', 'url'),
                                   validate=self._validate_media_image)

    async def delete_media_image(self: Self, image_id: str) -> None:
        """Delete an image from the media store; messages already sent keep their copy.

        :param image_id: Image ID from complete_media_image.
        """
        await self._request('DELETE', f'/v2/media-images/{_id(image_id, "image id")}/delete',
                            operation='delete markdown image', allow_empty=True)

    @staticmethod
    def _validate_media_image(data: dict[str, Any]) -> str | None:
        return None if data['url'].startswith('qqbot-media://') else 'media image url is not a qqbot-media reference'

    @staticmethod
    def _validate_upload_plan(data: dict[str, Any], size: int) -> str | None:
        parts = data.get('parts', [])
        if not isinstance(parts, list) or not all(isinstance(part, dict) and type(part.get('index')) is int for part in parts):
            return 'invalid upload parts'
        if parts:
            # Chunks follow the top-level block_size; the final chunk carries the remainder.
            block_size = _positive_size(data.get('block_size'))
            if block_size is None:
                return 'invalid upload block_size'
            if len(parts) != -(-size // block_size):
                return 'upload parts do not cover the file'
        # Docs say parts start at 0, but the live platform starts at 1; accept either contiguous run.
        # The plan keeps the sorted list, so callers upload in index order without sorting again.
        ordered = data['parts'] = sorted(parts, key=lambda part: part['index'])
        first = ordered[0]['index'] if ordered else 0
        for position, part in enumerate(ordered):
            if first not in (0, 1) or part['index'] != first + position:
                return 'upload parts are not indexed contiguously from 0 or 1'
            if not isinstance(part.get('presigned_url'), str) or not part['presigned_url'].startswith(('http://', 'https://')):
                return 'invalid upload part URL'
        config = data.get('upload_config', {})
        if not isinstance(config, dict):
            return 'invalid upload_config'
        for key in ('retry_timeout', 'retry_delay'):
            value = config.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                return 'invalid upload_config.' + key
        return None

    async def respond_interaction(self: Self, id: str, code: int, *, attempt: _InteractionAttempt | None = None) -> None:
        """Submit a platform interaction response code.
        
        :param id: Platform message or interaction identifier.
        :param code: QQ interaction response code.
        :param attempt: Tracks transmission of the acknowledgement separately from token acquisition.
        """
        await self._request('PUT', f'/interactions/{_id(id, "interaction id")}', json={'code': code},
                            operation='respond interaction', allow_empty=True, interaction=attempt or _InteractionAttempt())

    @staticmethod
    def _delay(history: deque[float], limit: int) -> float:
        now = time.monotonic()
        while history and history[0] <= now - 60:
            history.popleft()
        return max(0, history[0] + 60 - now) if len(history) >= limit else 0

    def panel_write_delay(self: Self) -> float:
        """Return the current wait before the next panel write slot.
        
        :return: Seconds remaining until the next write slot is available.
        """
        return self._delay(self._panel_writes, 10)

    async def _panel_slot(self: Self, write: bool) -> None:
        lock = self._panel_write_lock if write else self._panel_query_lock
        history = self._panel_writes if write else self._panel_queries
        limit = 10 if write else 30
        async with lock:
            delay = self._delay(history, limit)
            if delay:
                await asyncio.sleep(delay)
            history.append(time.monotonic())  # Failures consume exactly the same slot.

    @staticmethod
    def _validate_panel_page(data: dict[str, Any], scope: str, seen: set[str]) -> str | None:
        # QQ omits empty fields: a final page may lack next_cursor, and also records when the scope has no panels.
        if data.get('is_end') is True:
            data.setdefault('records', [])
        if not isinstance(data.get('records'), list):
            return 'invalid panel records'
        for record in data['records']:
            if not isinstance(record, dict) or record.get('scope') != scope or not isinstance(record.get('panel_id'), str) or not record['panel_id']:
                return 'invalid panel record or wrong scope'
        next_cursor = data.get('next_cursor', '' if data.get('is_end') is True else None)
        if not isinstance(next_cursor, str) or not isinstance(data.get('is_end'), bool):
            return 'invalid panel pagination metadata'
        if next_cursor in seen:
            return 'repeated panel pagination cursor'

    @staticmethod
    def _validate_panel_version(data: dict[str, Any]) -> str | None:
        version = data.get('version')
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            return 'invalid panel version response'

    async def list_panels(self: Self, scope: str | Scene) -> list[dict[str, Any]]:
        """List all panels in a supported scope using validated cursor pagination.
        
        :param scope: Supported group or c2c panel scope.
        :return: Validated panel records across all pages.
        """
        scope = _scene(scope)
        records = []
        cursor = ''
        seen = set()
        while True:
            await self._panel_slot(False)
            data = await self._request('GET', '/v2/panels', params={'scope': scope, 'limit': 50, 'cursor': cursor},
                                       operation='list ' + scope + ' panels',
                                       validate=lambda data: self._validate_panel_page(data, scope, seen))
            records.extend(data['records'])
            # The official contract also marks the last page with an empty next_cursor.
            cursor = data.get('next_cursor', '')
            if data['is_end'] or not cursor:
                return records
            seen.add(cursor)

    async def create_panel(self: Self, scope: str, items: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Create a scoped panel containing the supplied protocol items.
        
        :param scope: Supported group or c2c panel scope.
        :param items: Panel item protocol mappings.
        :return: The QQ response containing the new panel's ``panel_id``.
        """
        await self._panel_slot(True)
        return await self._request('POST', '/v2/panels',
                                   json={'scope': _scene(scope), 'target_type': 'all',
                                         'panel': {'items': items, 'remark': 'BotQraft'}},
                                   operation='create ' + scope + ' panel', required=('panel_id',))

    async def modify_panel(self: Self, panel_id: str, items: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Replace the items of an existing QQ panel.
        
        :param panel_id: QQ panel identifier.
        :param items: Panel item protocol mappings.
        :return: The QQ response containing the updated panel's nonnegative ``version``.
        """
        await self._panel_slot(True)
        return await self._request('PUT', '/v2/panels/' + _id(panel_id, 'panel id'),
                                   json={'panel': {'items': items, 'remark': 'BotQraft'}},
                                   operation='modify panel', validate=self._validate_panel_version)

    async def delete_panel(self: Self, panel_id: str) -> None:
        """Delete an existing QQ panel.
        
        :param panel_id: QQ panel identifier.
        """
        await self._panel_slot(True)
        await self._request('DELETE', '/v2/panels/' + _id(panel_id, 'panel id'),
                            operation='delete panel', allow_empty=True)
