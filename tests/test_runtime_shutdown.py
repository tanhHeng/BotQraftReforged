"""Shutdown continues after individual cleanup failures."""
import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from botqraft.network.gateway_client import GatewayState
from botqraft.plugin.si.qq_server_interface_mixin import ServerInterfaceMixin
from botqraft.state import RuntimeState


PLUGIN = '''
PLUGIN_METADATA = {'id': '%s', 'version': '1.0.0'}
def on_unload(server):
    with open('unloaded', 'a') as stream:
        stream.write(PLUGIN_METADATA['id'] + '\\n')
'''


async def test_failed_unload_continues_with_next_plugin(bot_factory):
    bot = await bot_factory(plugins={name: PLUGIN % name for name in ('first', 'second')})
    manager = bot.runtime.plugin_manager
    first, second = manager.get_regular_plugins()
    manipulate = manager.manipulate_plugins

    def fail():
        raise RuntimeError('unload operation failed')

    def manipulate_plugins(**kwargs):
        if kwargs['unload'] == [first]:
            # Listener exceptions are contained by receive_event. Fail the actual operation instead.
            kwargs['entered_callback'] = fail
        return manipulate(**kwargs)

    try:
        with patch.object(manager, 'manipulate_plugins', manipulate_plugins):
            await bot.stop()
    finally:
        # The failed operation never unloads `first`, so its solo module stays cached unless removed here.
        sys.modules.pop(first.module_name, None)

    assert bot.runtime.state is RuntimeState.STOPPED
    assert Path('unloaded').read_text().splitlines() == [second.get_id()]
    assert [line for line in bot.log_lines if 'unload operation failed' in line] == [
        'WARNING plugin operation: unload operation failed'
    ]
    assert ServerInterfaceMixin._instance is None


async def test_stop_unloads_dependents_once_without_loading_them_again(bot_factory):
    source = '''
PLUGIN_METADATA = {'id': '%s', 'version': '1.0.0', 'dependencies': {%s}}
def record(action):
    with open('events', 'a') as stream:
        stream.write(action + ' ' + PLUGIN_METADATA['id'] + '\\n')
record('load')
def on_unload(server):
    record('unload')
'''
    bot = await bot_factory(plugins={
        'a_base': source % ('a_base', ''),
        'b_child': source % ('b_child', "'a_base': '*'"),
    })
    events = Path('events')
    assert sorted(events.read_text().splitlines()) == ['load a_base', 'load b_child']
    events.unlink()

    await bot.stop()

    assert sorted(events.read_text().splitlines()) == ['unload a_base', 'unload b_child']
    assert not [line for line in bot.log_lines if line.startswith('ERROR')]


async def test_sender_close_failure_still_disconnects(bot_factory, platform):
    bot = await bot_factory()
    with patch.object(bot.runtime.sender, 'close', side_effect=OSError('sender close failed')):
        await bot.stop()

    await platform.wait_disconnected(timeout=2)
    assert bot.runtime.gateway.state is GatewayState.STOPPED
    assert bot.runtime.state is RuntimeState.STOPPED
    assert [line for line in bot.log_lines if 'sender close failed' in line] == [
        'WARNING sender close: sender close failed'
    ]
    assert ServerInterfaceMixin._instance is None


async def test_stop_from_network_thread_is_rejected_before_shutdown(bot_factory):
    bot = await bot_factory()

    async def stop_on_network_thread():
        bot.runtime.stop()

    future = bot.runtime.network_loop.submit(stop_on_network_thread(), operation='stop probe')
    with pytest.raises(RuntimeError, match='cannot wait for itself'):
        await asyncio.to_thread(future.result, 5)
    assert bot.runtime.state is RuntimeState.READY
    assert bot.runtime.is_ready()
