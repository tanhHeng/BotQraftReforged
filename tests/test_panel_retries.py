"""Panel synchronization against the local QQ platform, with virtual retry and quota time."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from aiohttp import web

from botqraft.network import api_client
from botqraft.panel import panel_synchronizer as panels
from botqraft.panel.panel_synchronizer import PanelState, PanelSynchronizer
from harness import faults


@pytest.fixture
async def panel(network_factory, monkeypatch):
    stack = await network_factory()
    runtime = stack.runtime
    records = []
    runtime.plugin_manager = SimpleNamespace(registry_storage=SimpleNamespace(panel_help_messages=records))
    runtime.translation_manager = SimpleNamespace(language='en_us')
    sync = PanelSynchronizer(runtime)
    clock = SimpleNamespace(now=0.0)
    clock.time = clock.monotonic = lambda: clock.now

    async def advance(seconds):
        assert 0 < seconds <= 1
        clock.now += seconds
        await asyncio.sleep(0)

    monkeypatch.setattr(panels, 'time', clock)
    monkeypatch.setattr(api_client, 'time', clock)
    monkeypatch.setattr(api_client, 'asyncio', SimpleNamespace(**(vars(asyncio) | {'sleep': advance})))
    monkeypatch.setattr(panels, 'asyncio', Mock(wraps=asyncio, sleep=advance))
    monkeypatch.setattr(panels, 'random', SimpleNamespace(uniform=lambda low, high: (low + high) / 2))
    await stack.call(sync.rebuild())
    help_entry = SimpleNamespace(prefix='/help', message='first', scope=('group',), only_admin=False)
    records.append(help_entry)

    async def run():
        # Join on the network loop so the worker cannot finish between scheduling and taking its future.
        sync.schedule_sync()
        await asyncio.wrap_future(sync._worker)

    yield SimpleNamespace(sync=sync, clock=clock, help=help_entry, stack=stack, run=run,
                          group='/v2/panels/' + sync.get_status('group').panel_id,
                          c2c='/v2/panels/' + sync.get_status('c2c').panel_id)
    await stack.call(sync.close())


async def test_exhaustion_is_per_scope_and_unchanged_help_cannot_restart_backoff(panel, platform, monkeypatch):
    sync = panel.sync
    panel.help.scope = ('group', 'c2c')
    monkeypatch.setattr(panel.stack.runtime.api_client, 'panel_write_delay', lambda: max(0, 3 - panel.clock.now))
    attempts = []
    observed = []
    loop = asyncio.get_running_loop()
    report = panels.report_error

    async def reschedule():
        observed.append(sync.get_status('group').state)
        sync.schedule_sync()

    def report_and_reschedule(*args):
        report(*args)
        if not observed:
            asyncio.run_coroutine_threadsafe(reschedule(), loop).result(timeout=2)

    monkeypatch.setattr(panels, 'report_error', report_and_reschedule)

    async def reject(request):
        attempts.append(panel.clock.now)
        return web.json_response({'err_code': 50000001, 'message': 'busy'}, status=503,
                                 headers={'X-Tps-trace-ID': f'trace-{len(attempts)}'})

    platform.fail('PUT', panel.group, reject, times=7)
    platform.fail('PUT', panel.c2c, faults.reject(50000001), times=5)
    await panel.stack.call(panel.run())
    assert observed == [PanelState.DEFERRED]
    assert attempts == [3, 9.5, 22, 46.5, 95, 191.5]
    status = sync.get_status('group')
    assert status.state == PanelState.FAILED and status.next_sync_at is None
    assert (status.err_code, status.http_code, status.trace_id) == (50000001, 503, 'trace-6')
    assert 'busy' in status.reason
    assert sync.get_status('c2c').state == PanelState.ACTIVE
    assert platform.panel_items('c2c')[0]['desc'] == 'first'

    await panel.stack.call(panel.run())
    assert attempts[-1] == 191.5 and panel.clock.now == 198
    assert len(platform.calls_to('PUT', panel.group)) == 8
    assert sync.get_status('group').state == PanelState.ACTIVE
    assert sync.get_status('group').err_code is None


async def test_new_help_during_last_failure_keeps_platform_wait_but_gets_fresh_retries(panel, platform):
    platform.fail('PUT', panel.group, faults.reject(50000001), times=5)

    async def change_help(request):
        panel.help.message = 'replacement'
        panel.sync.schedule_sync()
        return web.json_response({'err_code': 50000001, 'trace_id': 'stale-write'}, headers={'Retry-After': '120'})

    platform.fail('PUT', panel.group, change_help)
    platform.fail('PUT', panel.group, faults.reject(50000001))
    await panel.stack.call(panel.run())
    assert sum('stale-write' in line for line in panel.stack.log_lines) == 1
    assert sum('Panel synchronization deferred' in line for line in panel.stack.log_lines) == 7
    assert panel.clock.now == 188.5 + 120 + 6.5
    assert platform.panel_items('group')[0]['desc'] == 'replacement'
    status = panel.sync.get_status('group')
    assert status.state == PanelState.ACTIVE and status.desired_version == status.confirmed_version

    panel.help.message = 'third'
    platform.fail('PUT', panel.group, faults.reject(50000001))
    await panel.stack.call(panel.run())
    assert panel.clock.now == 188.5 + 120 + 6.5 + 6.5
    assert platform.panel_items('group')[0]['desc'] == 'third'


async def test_help_change_during_backoff_retains_only_platform_deadline(panel, platform, monkeypatch):
    panel.help.scope = ('group', 'c2c')
    advance = panels.asyncio.sleep
    deadlines = []
    writes = []

    async def reject(request):
        return web.json_response({'err_code': 50000001}, headers={'Retry-After': '120'})

    async def accept(request):
        writes.append((request.path, panel.clock.now, (await request.json())['panel']['items'][0]['desc']))
        return web.json_response({'version': 1})

    async def change_help(seconds):
        await advance(seconds)
        if not deadlines:
            deadlines.extend(panel.sync.get_status(scope).next_sync_at for scope in ('group', 'c2c'))
            panel.help.message = 'replacement'
            panel.sync.schedule_sync()

    monkeypatch.setattr(panels.asyncio, 'sleep', change_help)
    platform.fail('PUT', panel.group, reject)
    platform.fail('PUT', panel.c2c, faults.reject(50000001))
    platform.fail('PUT', '/v2/panels/.*', accept, times=2)
    await panel.stack.call(panel.run())
    assert deadlines == [120, 6.5]
    assert writes == [(panel.c2c, 1, 'replacement'), (panel.group, 120, 'replacement')]


@pytest.mark.parametrize(('field', 'text', 'accepted'), [
    ('message', '描' * 15, True), ('message', '描' * 15 + 'a', False),
    ('message', 'a' * 30, True), ('message', 'a' * 31, False),
    ('prefix', '/' + '令' * 6 + 'a', True), ('prefix', '/' + '令' * 7, False),
])
async def test_chinese_characters_count_as_two_towards_panel_limits(panel, platform, field, text, accepted):
    setattr(panel.help, field, text)
    await panel.run()
    status = panel.sync.get_status('group')
    if accepted:
        assert status.state == PanelState.ACTIVE
        assert platform.panel_items('group')[0]['desc' if field == 'message' else 'name'] == text
    else:
        assert status.state == PanelState.FAILED
        assert 'too long' in status.reason
        assert platform.calls_to('PUT', panel.group) == []


@pytest.mark.parametrize(('fault', 'state'), [(faults.reject(40030001), PanelState.FAILED),
                                             (faults.audit_pending(), PanelState.UNKNOWN)])
async def test_definite_rejection_and_unknown_result_stop_writing(panel, platform, fault, state):
    async def reject(request):
        if state == PanelState.UNKNOWN:
            panel.help.message = 'replacement'
            panel.sync.schedule_sync()
        return await fault(request)

    platform.fail('PUT', panel.group, reject)
    await panel.stack.call(panel.run())
    assert panel.sync.get_status('group').state == state
    assert len(platform.calls_to('PUT', panel.group)) == 1


async def test_close_during_backoff_stops_before_next_write(panel, platform, monkeypatch):
    async def reject(request):
        return web.json_response({'err_code': 50000001}, headers={'Retry-After': '120'})

    platform.fail('PUT', panel.group, reject)
    waiting = asyncio.Event()
    resume = asyncio.Event()

    async def pause(seconds):
        waiting.set()
        await resume.wait()
        panel.clock.now += seconds
        await asyncio.sleep(0)

    async def stop():
        panel.sync.schedule_sync()
        await waiting.wait()
        assert panel.sync.get_status('group').next_sync_at == 120
        resume.set()
        await panel.sync.close()

    monkeypatch.setattr(panels.asyncio, 'sleep', pause)
    await asyncio.wait_for(panel.stack.call(stop()), timeout=2)
    assert len(platform.calls_to('PUT', panel.group)) == 1
