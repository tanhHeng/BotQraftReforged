"""Internal typed QQ OpenAPI client. No generic public request escape hatch."""
from __future__ import annotations
from typing import TYPE_CHECKING, Any, Callable, Mapping, Sequence
from typing_extensions import Self

if TYPE_CHECKING:
    from botqraft.runtime import Runtime
    from botqraft.message.user import Scene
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

from .access_token_provider import AccessTokenProvider
from .exception import ErrorCategory, NetworkError, PlatformError, ResultUnknownError, sanitize


# Categories derive from the documented public and per-interface numeric tables.
_AUTH = {11241, 11243}
_PERMISSION = {11282, 11253, 11254, 11264, 11265, 304004, 304036, 304064,
               40034101, 40034105, 40034127, 40054002, 40054003, 40054004,
               40054013, 40062003, 630003}
_TRANSIENT = {11281, 11252, 11263, 11242, 40030009, 630004, 630005, 50065001,
              50055001, 50055002, 50055006, 40054006}
_RATE = {20028, 40034100}
_INVALID = {11251, 11261, 11262, 11275, 12002, 22006, 304061, 304062, 304080,
            304103, 305007, 306009, 340069, 50059, 630001, 630007, 630008,
            40030001, 40030006, 40030008, 40030011, 40030012, 40030013, 40030015,
            40030016, 40030018, 40030020, 40030021, 40034005, 40034006, 40034008,
            40034009, 40034010, 40034011, 40034024, 40034025, 40034026, 40034027,
            40034029, 40034106, 40034108, 40034109, 40034124, 40034128, 40054005,
            40054007, 40054010, 40054018, 40061001, 40061002, 40064004}


def _category(status: int, code: int | None, credential: bool) -> ErrorCategory:
    if credential:
        if code == 100001:
            return ErrorCategory.RATE_LIMIT
        if code in (100007, 100016, 10004):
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
        :return: No return value.
        """
        self.runtime = runtime
        self._session = None
        self._closed = False
        self._base_url = self.BASE_URL
        self.token_provider = AccessTokenProvider(runtime, self._request)
        self._panel_writes = deque()
        self._panel_queries = deque()
        self._panel_write_lock = asyncio.Lock()
        self._panel_query_lock = asyncio.Lock()

    async def start(self: Self) -> None:
        """Open the HTTP session and acquire an initial access token.
        
        :return: No return value.
        """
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
        """Close token-refresh work and the HTTP session.
        
        :return: No return value.
        """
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
        except (PlatformError, ResultUnknownError):
            raise
        except asyncio.CancelledError:
            if modifying and context.sent and not propagate_cancel:
                raise ResultUnknownError(operation + ' interrupted after request headers were sent',
                                         http_code=status, trace_id=trace_id) from None
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as error:
            cls = ResultUnknownError if modifying and context.sent else NetworkError
            # No URL/header/response dump: aiohttp exceptions may retain authorization.
            reason = sanitize(f'{operation}: {type(error).__name__}', self.token_provider.secrets)
            raise cls(reason, http_code=status, trace_id=trace_id) from None

    async def get_gateway(self: Self) -> str:
        """Discover the QQ websocket gateway URL.
        
        :return: Gateway websocket URL reported by QQ.
        """
        data = await self._request('GET', '/gateway', operation='gateway discovery', required=('url',))
        return data['url']

    async def send_message(self: Self, scene: str | Scene, conversation: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Send a message to a supported QQ conversation without automatic replay.
        
        :param scene: Supported group or c2c conversation scene.
        :param conversation: Platform conversation OpenID.
        :param payload: Open QQ message protocol fields.
        :return: Validated platform response containing the sent message identifier.
        """
        kind = 'groups' if _scene(scene) == 'group' else 'users'
        return await self._request('POST', f'/v2/{kind}/{_id(conversation, "conversation")}/messages',
                                   json=payload, operation='send message', required=('id',))

    async def delete_message(self: Self, scene: str | Scene, conversation: str, id: str) -> None:
        """Delete a QQ conversation message by its platform identifier.
        
        :param scene: Supported group or c2c conversation scene.
        :param conversation: Platform conversation OpenID.
        :param id: Platform message or interaction identifier.
        :return: No return value.
        """
        kind = 'groups' if _scene(scene) == 'group' else 'users'
        await self._request('DELETE', f'/v2/{kind}/{_id(conversation, "conversation")}/messages/{_id(id, "message id")}',
                            operation='delete message', allow_empty=True)

    async def upload_media_url(self: Self, scene: str | Scene, conversation: str, file_type: int, url: str, file_name: str | None) -> dict[str, Any]:
        """Ask QQ to download a public URL into the conversation's media store without sending a message.

        :param scene: Supported group or c2c conversation scene; uploads are bound to it.
        :param conversation: Platform conversation OpenID.
        :param file_type: QQ media type, 1 to 4.
        :param url: Public http(s) media URL.
        :param file_name: Optional file name shown by QQ.
        :return: Validated upload response containing file_info.
        """
        body = {'file_type': file_type, 'url': url, 'srv_send_msg': False}
        if file_name is not None:
            body['file_name'] = file_name
        return await self._request('POST', self._media_path(scene, conversation, 'files'), json=body,
                                   operation='upload media', required=('file_info',))

    async def upload_prepare(self: Self, scene: str | Scene, conversation: str, file_type: int, file_name: str, digest: Mapping[str, str | int]) -> dict[str, Any]:
        """Start a chunked media upload and return its validated upload plan.

        :param scene: Supported group or c2c conversation scene; uploads are bound to it.
        :param conversation: Platform conversation OpenID.
        :param file_type: QQ media type, 1 to 4.
        :param file_name: File name shown by QQ.
        :param digest: Whole-file size, md5, sha1 and md5_10m.
        :return: Response with upload_id, ordered parts and optional upload_config.
        """
        body = {'file_type': file_type, 'file_size': str(digest['size']), 'file_name': file_name,
                'md5': digest['md5'], 'sha1': digest['sha1'], 'md5_10m': digest['md5_10m']}
        return await self._request('POST', self._media_path(scene, conversation, 'upload_prepare'), json=body,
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
        :return: No return value.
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
        except PlatformError:
            raise
        # A presigned PUT cannot create a message, so cancellation stays cancellation instead of an unknown result.
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as error:
            cls = ResultUnknownError if context.sent else NetworkError
            raise cls(f'{operation}: {type(error).__name__}', http_code=status) from None

    async def upload_part_finish(self: Self, scene: str | Scene, conversation: str, upload_id: str, index: int, size: int, md5: str, timeout: float) -> None:
        """Confirm that one chunk was stored.

        :param scene: Scene used by upload_prepare.
        :param conversation: Conversation used by upload_prepare.
        :param upload_id: Upload task identifier.
        :param index: Part index from the upload plan.
        :param size: Actual chunk size in bytes.
        :param md5: Chunk MD5 hex digest.
        :param timeout: Total seconds allowed for this attempt.
        :return: No return value.
        """
        await self._request('POST', self._media_path(scene, conversation, 'upload_part_finish'),
                            json={'upload_id': upload_id, 'part_index': index, 'block_size': str(size), 'md5': md5},
                            operation='finish media part', allow_empty=True, timeout=timeout, propagate_cancel=True)

    async def upload_media_merge(self: Self, scene: str | Scene, conversation: str, file_type: int, upload_id: str, file_name: str) -> dict[str, Any]:
        """Merge uploaded chunks and return the response containing file_info.

        :param scene: Scene used by upload_prepare.
        :param conversation: Conversation used by upload_prepare.
        :param file_type: QQ media type, 1 to 4.
        :param upload_id: Upload task identifier.
        :param file_name: File name shown by QQ.
        :return: Validated upload response containing file_info.
        """
        return await self._request('POST', self._media_path(scene, conversation, 'files'),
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
        :return: No return value.
        """
        await self._request('DELETE', f'/v2/media-images/{_id(image_id, "image id")}/delete',
                            operation='delete markdown image', allow_empty=True)

    @staticmethod
    def _media_path(scene: str | Scene, conversation: str, endpoint: str) -> str:
        kind = 'groups' if _scene(scene) == 'group' else 'users'
        return f'/v2/{kind}/{_id(conversation, "conversation")}/{endpoint}'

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
        ordered = sorted(parts, key=lambda part: part['index'])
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
        :return: No return value.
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
    def _validate_panel_page(data: dict[str, Any], scope: str) -> str | None:
        if not isinstance(data.get('records'), list):
            return 'invalid panel records'
        for record in data['records']:
            if not isinstance(record, dict) or record.get('scope') != scope or not isinstance(record.get('panel_id'), str) or not record['panel_id']:
                return 'invalid panel record or wrong scope'
        # QQ may omit next_cursor when is_end explicitly marks the final page.
        next_cursor = data.get('next_cursor', '' if data.get('is_end') is True else None)
        if not isinstance(next_cursor, str) or not isinstance(data.get('is_end'), bool):
            return 'invalid panel pagination metadata'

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
                                       validate=lambda data: self._validate_panel_page(data, scope) or (
                                           'repeated panel pagination cursor' if data.get('next_cursor') in seen else None))
            page = data.get('records')
            for record in page:
                records.append(record)
            next_cursor = data.get('next_cursor')
            if data.get('is_end') is True or next_cursor == '':
                return records
            if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen:
                raise PlatformError('invalid or repeated panel pagination cursor', category=ErrorCategory.INVALID_REQUEST)
            seen.add(next_cursor)
            cursor = next_cursor

    async def create_panel(self: Self, scope: str, items: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Create a scoped panel containing the supplied protocol items.
        
        :param scope: Supported group or c2c panel scope.
        :param items: Panel item protocol mappings.
        :return: Result of the operation.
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
        :return: Result of the operation.
        """
        await self._panel_slot(True)
        return await self._request('PUT', '/v2/panels/' + _id(panel_id, 'panel id'),
                                   json={'panel': {'items': items, 'remark': 'BotQraft'}},
                                   operation='modify panel', validate=self._validate_panel_version)

    async def delete_panel(self: Self, panel_id: str) -> None:
        """Delete an existing QQ panel.
        
        :param panel_id: QQ panel identifier.
        :return: No return value.
        """
        await self._panel_slot(True)
        await self._request('DELETE', '/v2/panels/' + _id(panel_id, 'panel id'),
                            operation='delete panel', allow_empty=True)
