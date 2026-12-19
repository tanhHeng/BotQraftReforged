"""Runtime startup rollback, terminal outcomes and CLI status."""
import asyncio
import threading
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

import pytest

from botqraft.bootstrap import initialize_environment
from botqraft.entrypoint import entrypoint
from botqraft.network.gateway_client import GatewayState
from botqraft.plugin.si.qq_server_interface_mixin import ServerInterfaceMixin
from botqraft.runtime import Runtime
from botqraft.state import RuntimeState
from harness.bot import _write_config, _write_plugins
from harness.checks import assert_no_new_threads


PROBE = '''
PLUGIN_METADATA = {'id': 'lifecycle', 'version': '1.0.0'}
def on_botqraft_stop(server):
    with open('events', 'a') as stream:
        stream.write('stop;')
def on_unload(server):
    with open('events', 'a') as stream:
        stream.write('unload;')
'''


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    before = set(threading.enumerate())
    instance = Runtime()
    initialize_environment(instance.args)
    _write_config({})
    _write_plugins({'lifecycle': PROBE})
    instance.initialize_local()
    with patch('botqraft.compatibility.capability_checker.check_capabilities'):
        try:
            yield instance
        finally:
            instance.logger.unset_file()
    assert ServerInterfaceMixin._instance is None
    assert_no_new_threads(before, timeout=0)


@pytest.mark.parametrize('boundary', ['asyncio.events.new_event_loop', 'asyncio.new_event_loop',
                                      'asyncio.events.set_event_loop', 'asyncio.set_event_loop'])
def test_worker_failure_rolls_back(runtime, boundary):
    failure = OSError('loop setup failed')
    completion = Future()
    loops = []

    def fail(*args):
        loops.extend(args)
        raise failure

    def start():
        try:
            completion.set_result(runtime.start())
        except BaseException as error:
            completion.set_exception(error)

    with patch(boundary, fail):
        # A stuck startup must not block pytest's executor shutdown.
        worker = threading.Thread(target=start, daemon=True)
        worker.start()
        worker.join(timeout=5)
        with pytest.raises(OSError) as caught:
            completion.result(timeout=0)
    assert caught.value is failure
    assert runtime.state is RuntimeState.FAILED
    assert all(loop.is_closed() for loop in loops)
    if 'events.' not in boundary:
        assert Path('events').read_text() == 'unload;'
    runtime.stop()
    assert runtime.state is RuntimeState.FAILED


def test_interrupt_during_start(runtime):
    executor = runtime.async_task_executor
    with patch.object(runtime.network_loop, 'start', side_effect=KeyboardInterrupt), \
            patch.object(executor, 'join', wraps=executor.join) as join, pytest.raises(KeyboardInterrupt):
        runtime.run()
    assert runtime.state is RuntimeState.STOPPED
    assert Path('events').read_text() == 'unload;'
    assert 0 < join.call_args.kwargs['timeout'] <= 10


@pytest.mark.parametrize('action', ['exit', 'interrupt', 'failure', 'failure_with_exit'])
async def test_serving_outcome(runtime, platform, action):
    platform.attach(runtime.api_client)
    executor = runtime.async_task_executor

    def serve(timeout):
        assert runtime.state is RuntimeState.READY
        if action == 'interrupt':
            raise KeyboardInterrupt
        if action.startswith('failure'):
            runtime.gateway.state = GatewayState.FAILED
        if action != 'failure':
            runtime.exit()
        return runtime._exit_requested.is_set()

    def run():
        if action == 'interrupt':
            with pytest.raises(KeyboardInterrupt):
                runtime.run()
        elif action.startswith('failure'):
            with pytest.raises(RuntimeError, match='^Gateway entered an unrecoverable state$'):
                runtime.run()
        else:
            assert runtime.run() is None

    with patch.object(runtime._exit_requested, 'wait', serve), \
            patch.object(runtime.network_loop, 'stop', wraps=runtime.network_loop.stop) as close, \
            patch.object(executor, 'join', wraps=executor.join) as join:
        await asyncio.wait_for(asyncio.to_thread(run), timeout=10)
        terminal = RuntimeState.FAILED if action.startswith('failure') else RuntimeState.STOPPED
        assert runtime.state is terminal
        runtime.stop()
        assert runtime.state is terminal
        assert Path('events').read_text() == 'stop;unload;'
        close.assert_called_once()
        timeout = join.call_args.kwargs['timeout']
        assert 0 < timeout <= 10 if action == 'interrupt' else 10 < timeout <= 600


@pytest.mark.parametrize(('error', 'code'), [(None, 0), (KeyboardInterrupt(), 130), (OSError('loop failed'), 1)])
def test_entrypoint_status(error, code, capsys):
    with patch('botqraft.cli.cli_entry.cli_dispatch', side_effect=error, return_value=0), pytest.raises(SystemExit) as exit:
        entrypoint()
    assert exit.value.code == code
    assert capsys.readouterr().err == ('BotQraft: loop failed\n' if code == 1 else '')
