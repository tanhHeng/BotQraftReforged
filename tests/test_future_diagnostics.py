"""Each failed or cancelled framework future yields one labelled diagnostic and keeps its outcome."""
import asyncio
import threading
import time
from functools import partial

import pytest
from mcdreforged.plugin.operation_result import PluginResultType

PROBE = '''
PLUGIN_METADATA = {'id': 'probe', 'version': '1.0.0'}
def on_qq_event(server, event):
    if event.event_type == 'C2C_MESSAGE_CREATE':
        raise RuntimeError('listener boom')
'''


def boom(message):
    def fail(*_):
        raise RuntimeError(message)
    return fail


@pytest.fixture
async def bot(bot_factory):
    return await bot_factory(plugins={'probe': PROBE})


def reports_of(bot, text):
    """Every captured line mentioning ``text``, at any level; tracebacks are part of their line."""
    return [line for line in bot.log_lines if text in line]


def server_of(bot):
    return bot.runtime.plugin_manager.get_plugin_from_id('probe').server_interface


async def wait_for_reports(bot, text, timeout=5):
    deadline = time.monotonic() + timeout
    while not reports_of(bot, text) and time.monotonic() < deadline:
        await asyncio.sleep(0.05)

    async def noop():
        pass

    # Observers run in the completing executor right after waiters wake; a later task on
    # each executor finishes only after those callbacks have returned.
    server = server_of(bot)
    for barrier in (server.schedule_task(lambda: None), server.schedule_task(noop())):
        await asyncio.to_thread(barrier.result, 5)
    return reports_of(bot, text)


async def test_failing_qq_listener_reports_once(bot, platform):
    await platform.push_c2c('hello', msg_id='listener-failure')
    assert await wait_for_reports(bot, 'listener boom') == ['WARNING plugin listener: listener boom']


async def test_scheduled_failures_keep_error_and_report_once(bot):
    server = server_of(bot)

    async def fail_async():
        raise RuntimeError('async boom')

    for task, message in ((boom('sync boom'), 'sync boom'), (fail_async(), 'async boom')):
        future = server.schedule_task(task)
        error = await asyncio.to_thread(future.exception, 5)
        assert isinstance(error, RuntimeError) and str(error) == message
        assert await wait_for_reports(bot, message) == ['WARNING schedule_task: ' + message]


async def test_cancelled_scheduled_task_reports_once(bot):
    server = server_of(bot)
    release = threading.Event()
    blocker = server.schedule_task(lambda: release.wait(5))
    queued = server.schedule_task(lambda: 'never')
    try:
        assert queued.cancel()
    finally:
        release.set()
    await asyncio.to_thread(blocker.result, 5)
    assert queued.cancelled()
    assert await wait_for_reports(bot, 'cancellation') == ['WARNING schedule_task: cancellation']


def operate_and_check(operate):
    """Run a waited plugin operation and record, before anything else runs, whether it is already done."""
    operation = operate()
    return operation, operation.done()


@pytest.mark.parametrize('on_executor', [False, True])
async def test_failing_plugin_operation_reports_once(bot, on_executor):
    manager = bot.runtime.plugin_manager
    plugin = manager.get_plugin_from_id('probe')
    operate = partial(operate_and_check, lambda: manager.manipulate_plugins(reload=[plugin], entered_callback=boom('operation boom')))
    if on_executor:
        operation, done = await asyncio.to_thread(server_of(bot).schedule_task(operate).result, 5)
    else:
        operation, done = await asyncio.to_thread(operate)
    # Callers such as server.reload_plugin read the outcome as soon as the call returns.
    assert done
    error = operation.exception()
    assert isinstance(error, RuntimeError) and str(error) == 'operation boom'
    assert await wait_for_reports(bot, 'operation boom') == ['WARNING plugin operation: operation boom']


async def test_plugin_operation_is_complete_when_waited_call_returns(bot):
    manager = bot.runtime.plugin_manager
    for _ in range(20):
        operation, done = await asyncio.to_thread(operate_and_check, lambda: manager.manipulate_plugins(reload=[manager.get_plugin_from_id('probe')]))
        assert done and operation.result().get_if_success(PluginResultType.RELOAD)
