"""Configuration changes reach late callbacks and the live gateway."""
import asyncio
import time

PLUGIN = "PLUGIN_METADATA = {'id': 'config_probe', 'version': '1.0.0'}\n"


async def wait_for_intents(platform, mask, timeout=10):
    deadline = time.monotonic() + timeout
    while (platform.identify or {}).get('d', {}).get('intents') != mask:
        assert time.monotonic() < deadline, 'gateway did not identify with intents {}'.format(mask)
        await asyncio.sleep(0.05)


async def test_late_callback_runs_at_once_and_reload_reidentifies_the_gateway(bot_factory, platform):
    bot = await bot_factory(plugins={'config_probe': PLUGIN})
    runtime = bot.runtime
    calls = []

    runtime.add_config_changed_callback(lambda config, log: calls.append((config, log)))
    assert calls == [(runtime.get_config(), False)]

    runtime.config_manager.set_values({'gateway.intents': ['GROUP_AND_C2C_EVENT']})
    await asyncio.to_thread(runtime.on_config_changed, log=True)
    assert calls[1:] == [(runtime.get_config(), True)]
    await wait_for_intents(platform, runtime.get_config().gateway.intent_mask)
