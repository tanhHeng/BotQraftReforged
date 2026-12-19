"""The async executor keeps only live tasks: a finished result is not held behind a running task."""
import asyncio
import gc
import threading
import time
import weakref

PLUGIN = "PLUGIN_METADATA = {'id': 'holder', 'version': '1.0.0'}\n"


async def test_finished_async_results_are_released_while_earlier_task_runs(bot_factory):
    bot = await bot_factory(plugins={'holder': PLUGIN})
    server = bot.runtime.plugin_manager.get_plugin_from_id('holder').server_interface
    release = threading.Event()

    class Payload:
        pass

    async def hold():
        while not release.is_set():
            await asyncio.sleep(0.01)

    async def produce():
        return Payload()

    held = server.schedule_task(hold())
    try:
        finished = server.schedule_task(produce())
        payload = weakref.ref(await asyncio.to_thread(finished.result, 5))
        del finished
        # The caller can wake before the loop finishes running the task's done callbacks.
        deadline = time.monotonic() + 2
        while payload() is not None and time.monotonic() < deadline:
            gc.collect()
            await asyncio.sleep(0.05)
        assert payload() is None
        assert not held.done()
    finally:
        release.set()
    assert await asyncio.to_thread(held.result, 5) is None
