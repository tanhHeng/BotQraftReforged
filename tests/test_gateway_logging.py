"""Gateway log state ordering through the fake platform's HTTP and websocket endpoints.

Credential absence in captured logs (token, ticket, session, close reasons) is checked by the
network_factory teardown for every test.
"""
import asyncio
import logging
import threading
import time

import pytest

from botqraft.network.exception import GatewayError
from botqraft.network.gateway_client import GatewayState

from harness import APPID, SECRET

CLOSE_REASON = 'fake-close-reason-private'


class StateLog(logging.Handler):
    """Records the gateway state at the moment each log call happens."""

    def __init__(self, gateway):
        super().__init__()
        self.gateway = gateway
        self.records = []

    def emit(self, record):
        self.records.append((record.levelno, self.gateway.state, record.getMessage()))

    def info_states(self):
        states = []
        for level, state, _ in self.records:
            if level == logging.INFO and (not states or states[-1] != state):
                states.append(state)
        return states

    def failures(self):
        return [message for level, _, message in self.records if level >= logging.WARNING]


async def start_gateway(network_factory, platform, script, config=None):
    """Start ApiClient, then the gateway with ``script`` answering Identify."""
    platform.gateway_script = script
    stack = await network_factory(config=config)
    log = StateLog(stack.runtime.gateway)
    stack.runtime.logger.addHandler(log)
    start = stack.submit(stack.runtime.gateway.start(), 'gateway test start')
    await platform.wait_identified()
    return stack, log, start


def close_with(platform, code):
    platform.register_secret(CLOSE_REASON)

    async def script(ws):
        await ws.close(code=code, message=CLOSE_REASON.encode())
    return script


async def wait_for_failure(log):
    """Wait for the logged failure; the gateway changes state just before logging, on another thread."""
    async def wait():
        while not log.failures():
            await asyncio.sleep(0.01)
    await asyncio.wait_for(wait(), timeout=2)


@pytest.mark.parametrize('received_logging', [False, True])
async def test_ready_waits_for_dispatch_and_logs_are_independent_of_received_switch(
        network_factory, platform, received_logging):
    release = asyncio.Event()

    async def script(ws):
        await release.wait()
        await platform.send_ready(ws)
        await platform.serve_heartbeats(ws)

    stack, log, start = await start_gateway(network_factory, platform, script,
                                            config={'log_received_messages': received_logging})
    gateway = stack.runtime.gateway
    assert gateway.state == GatewayState.IDENTIFYING
    assert GatewayState.READY not in log.info_states()
    assert not start.done()
    assert platform.identify['op'] == 2
    assert platform.identify['d']['token'] == 'QQBot ' + platform.tokens[-1]
    assert platform.identify['d']['intents'] == stack.runtime.get_config().gateway.intent_mask
    assert platform.gateway_query == {'ticket': platform.GATEWAY_TICKET}
    release.set()
    await asyncio.wait_for(asyncio.wrap_future(start), timeout=2)
    assert gateway.is_ready()
    assert stack.runtime.bot_user_id == 'fake-bot'
    assert [payload['t'] for payload in stack.dispatched] == ['READY']
    await stack.call(gateway.close())
    await platform.wait_disconnected(timeout=2)
    assert gateway.state == GatewayState.STOPPED
    assert log.failures() == []


async def test_invalid_session_never_logs_ready_and_reports_failure_once(network_factory, platform):
    async def script(ws):
        await ws.send_json({'op': 9, 'd': False})
        await platform.serve_heartbeats(ws)

    stack, log, start = await start_gateway(network_factory, platform, script)
    with pytest.raises(GatewayError) as raised:
        await asyncio.wait_for(asyncio.wrap_future(start), timeout=2)
    assert not raised.value.recoverable
    assert stack.runtime.gateway.state == GatewayState.FAILED
    assert not stack.runtime.gateway.is_ready()
    assert stack.dispatched == []
    assert GatewayState.READY not in log.info_states()
    assert len(log.failures()) == 1


async def test_close_interrupts_the_wait_before_the_next_gateway_discovery(network_factory, platform, monkeypatch):
    stack = await network_factory()
    gateway = stack.runtime.gateway
    waiting = threading.Event()
    wait_until = gateway._wait_until

    async def signal_wait(deadline):
        waiting.set()
        await wait_until(deadline)

    monkeypatch.setattr(gateway, '_wait_until', signal_wait)
    gateway._last_discovery = time.monotonic()
    start = stack.submit(gateway.start(), 'gateway test start')
    assert await asyncio.to_thread(waiting.wait, 5)
    await asyncio.wait_for(stack.call(gateway.close()), timeout=2)
    assert gateway.state == GatewayState.STOPPED
    assert platform.calls_to('GET', '/gateway') == []
    assert not any('stop timed out' in line for line in stack.log_lines)
    await asyncio.wait([asyncio.wrap_future(start)], timeout=2)
    assert start.cancelled()


@pytest.mark.parametrize('close_code', [4003, 4004])
async def test_unrecognized_close_codes_do_not_change_recovery(network_factory, platform, close_code):
    stack, log, start = await start_gateway(network_factory, platform, close_with(platform, close_code))
    await wait_for_failure(log)
    assert stack.runtime.gateway.state == GatewayState.OFFLINE
    assert not start.done()
    assert not stack.runtime.gateway.is_ready()
    assert stack.dispatched == []
    assert GatewayState.READY not in log.info_states()
    failures = log.failures()
    assert len(failures) == 1
    assert str(close_code) in failures[0]


async def test_unauthorized_intents_never_reach_ready(network_factory, platform):
    stack, log, start = await start_gateway(network_factory, platform, close_with(platform, 4014))
    with pytest.raises(GatewayError) as raised:
        await asyncio.wait_for(asyncio.wrap_future(start), timeout=2)
    assert raised.value.close_code == 4014
    assert not raised.value.recoverable
    assert stack.runtime.gateway.state == GatewayState.FAILED
    assert not stack.runtime.gateway.is_ready()
    assert stack.dispatched == []
    assert GatewayState.READY not in log.info_states()
    assert len(log.failures()) == 1


async def test_token_is_cached_until_invalidated(network_factory, platform):
    stack = await network_factory()
    provider = stack.runtime.api_client.token_provider
    first = platform.tokens[-1]
    assert await stack.call(provider.get_token()) == first
    credentials = {'appId': APPID, 'clientSecret': SECRET}
    assert [call.json for call in platform.calls_to('POST', '/app/getAppAccessToken')] == [credentials]
    provider.invalidate(first)
    second = await stack.call(provider.get_token())
    assert second != first
    assert [call.json for call in platform.calls_to('POST', '/app/getAppAccessToken')] == [credentials] * 2
