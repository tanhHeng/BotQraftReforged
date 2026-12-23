"""Injected platform failures, for ``FakeQQPlatform.fail(method, pattern, fault)``.

Each fault answers one request in place of the route. The outcomes the framework must report are
documented in docs/api-reference/exception.md: PlatformError for definite rejections, ResultUnknownError
whenever the platform may already have applied the operation.
"""
import asyncio
from typing import Awaitable, Callable

from aiohttp import web

Fault = Callable[[web.Request], Awaitable[web.StreamResponse]]


def reject(err_code: int, *, status: int = 400) -> Fault:
    """A definite business rejection carrying an official error code."""
    async def fault(request: web.Request) -> web.StreamResponse:
        return web.json_response({'code': err_code, 'err_code': err_code, 'message': 'injected rejection'}, status=status)
    return fault


def server_error(status: int = 503) -> Fault:
    """An HTTP failure status without a business code."""
    async def fault(request: web.Request) -> web.StreamResponse:
        return web.json_response({'message': 'injected server error'}, status=status)
    return fault


def audit_pending() -> Fault:
    """Accepted but held for manual audit (304023 / 304024 in the global error code table)."""
    async def fault(request: web.Request) -> web.StreamResponse:
        return web.json_response({'code': 304023, 'err_code': 304023, 'message': 'waiting for audit'})
    return fault


def malformed_success() -> Fault:
    """A 2xx response whose body is not JSON."""
    async def fault(request: web.Request) -> web.StreamResponse:
        return web.Response(text='not json', content_type='text/plain')
    return fault


def drop_connection() -> Fault:
    """Close the connection after the request arrived, without any response."""
    async def fault(request: web.Request) -> web.StreamResponse:
        request.transport.close()
        raise asyncio.CancelledError
    return fault


def stall(seconds: float = 30) -> Fault:
    """Hold the request open longer than the client's timeout."""
    async def fault(request: web.Request) -> web.StreamResponse:
        await asyncio.sleep(seconds)
        return web.json_response({'message': 'too late'})
    return fault
