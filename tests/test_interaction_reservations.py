"""Interaction reservations across cancellation, HTTP failures and expiry."""
import asyncio
from functools import partial
from types import SimpleNamespace

import pytest
from aiohttp import web

from botqraft.event.qq_interaction import QQInteraction, QQInteractionData
from botqraft.network import ApiClient, PlatformError, ResultUnknownError
from harness import faults

PATH = '/interactions/click'
DUPLICATE = 'this interaction response is already submitted'


@pytest.fixture
async def response(bot_factory):
    runtime = (await bot_factory()).runtime
    event = QQInteraction(runtime, {'d': {'id': 'click'}}, QQInteractionData())
    return runtime, partial(runtime.server_interface.respond_interaction, event, code=0)


@pytest.mark.parametrize('after_creation', [False, True])
async def test_cancel_before_first_step(response, platform, after_creation):
    runtime, respond = response

    async def cancel_before_start():
        future = respond()
        if after_creation:
            # _begin is already queued. The task it creates will run after this callback.
            loop = asyncio.get_running_loop()
            cancelled = loop.create_future()
            loop.call_soon(lambda: cancelled.set_result(future.cancel()))
            assert await cancelled
        else:
            assert future.cancel()
        return respond(code=1)

    retry = await asyncio.wrap_future(runtime.network_loop.submit(cancel_before_start()))
    await asyncio.wrap_future(retry)
    assert [call.json for call in platform.calls_to('PUT', PATH)] == [{'code': 1}]
    with pytest.raises(ValueError, match=DUPLICATE):
        respond()


async def test_closed_client_releases_id(response, platform, monkeypatch):
    runtime, respond = response
    # Closing the gateway's own session would reject submissions at the readiness check.
    client = ApiClient(runtime)
    await asyncio.wrap_future(runtime.network_loop.submit(client.close()))
    with monkeypatch.context() as patch:
        patch.setattr(runtime, 'api_client', client)
        for _ in range(2):
            with pytest.raises(RuntimeError, match='ApiClient is not open'):
                await asyncio.wrap_future(respond())
    assert not platform.calls_to('PUT', PATH)


async def test_unsent_or_rejected_response_releases_id(response, platform):
    runtime, respond = response
    provider = runtime.api_client.token_provider
    provider.invalidate(platform.tokens[-1])
    for fault, expected in [(faults.server_error(), PlatformError), (faults.malformed_success(), ResultUnknownError)]:
        platform.fail('POST', provider.TOKEN_PATH, fault)
        with pytest.raises(expected):
            await asyncio.wrap_future(respond())
        assert not platform.calls_to('PUT', PATH)
    for fault in (faults.reject(40054002, status=200), faults.server_error()):
        platform.fail('PUT', PATH, fault)
        with pytest.raises(PlatformError):
            await asyncio.wrap_future(respond())
    await asyncio.wrap_future(respond())
    assert len(platform.calls_to('PUT', PATH)) == 3


@pytest.mark.parametrize('code', [304023, 304024])
async def test_audit_retains_id(response, platform, code):
    _, respond = response
    platform.fail('PUT', PATH, faults.reject(code))
    with pytest.raises(ResultUnknownError):
        await asyncio.wrap_future(respond())
    with pytest.raises(ValueError, match=DUPLICATE):
        respond()


async def test_disconnect_never_replays_and_expires_from_settlement(response, platform, monkeypatch):
    runtime, respond = response
    now = 0
    monkeypatch.setattr('botqraft.message.message_sender.time', SimpleNamespace(monotonic=lambda: now))
    received, release = asyncio.Event(), asyncio.Event()
    connections = []

    async def warm(request):
        connections.append(request.transport)
        return web.json_response({'url': platform.gateway_url})

    async def drop(request):
        connections.append(request.transport)
        received.set()
        await release.wait()
        return await faults.drop_connection()(request)

    platform.fail('GET', '/gateway', warm)
    await asyncio.wrap_future(runtime.network_loop.submit(runtime.api_client.get_gateway()))
    platform.fail('PUT', PATH, drop)
    future = respond()
    try:
        await asyncio.wait_for(received.wait(), 5)
        assert connections[0] is connections[1]
        now = 400
        with pytest.raises(ValueError, match=DUPLICATE):
            respond()
    finally:
        release.set()
    with pytest.raises(ResultUnknownError):
        await asyncio.wrap_future(future)
    assert len(platform.calls_to('PUT', PATH)) == 1
    now = 699
    with pytest.raises(ValueError, match=DUPLICATE):
        respond()
    now = 700
    await asyncio.wrap_future(respond())
    with pytest.raises(ValueError, match=DUPLICATE):
        respond()


async def test_cancel_after_transmission_keeps_id(response, platform):
    runtime, respond = response
    received, release = asyncio.Event(), asyncio.Event()

    @platform.route('PUT', PATH)
    async def hold(call):
        received.set()
        await release.wait()
        return {}

    future = respond()
    try:
        await asyncio.wait_for(received.wait(), 5)
        assert future.cancel()
        await asyncio.wrap_future(runtime.network_loop.submit(runtime.api_client.get_gateway()))
        with pytest.raises(ValueError, match=DUPLICATE):
            respond()
    finally:
        release.set()
    assert len(platform.calls_to('PUT', PATH)) == 1
