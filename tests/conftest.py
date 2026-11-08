"""Shared fixtures: a fake QQ platform and a bot running against it.

Teardown of ``bot_factory`` runs Bot.assert_clean, so every bot test also checks for leaked
credentials, media-store residue and surviving threads.
"""
from typing import Any, Mapping

import pytest

from harness import Bot, FakeQQPlatform, start_bot
from harness.bot import PluginSource


@pytest.fixture
async def platform():
    fake = FakeQQPlatform()
    await fake.start()
    try:
        yield fake
    finally:
        await fake.close()


@pytest.fixture
async def bot_factory(platform, tmp_path, monkeypatch):
    """Start one bot per test: ``await bot_factory(plugins={...}, config={...})``."""
    monkeypatch.chdir(tmp_path)
    started: list[Bot] = []

    async def start(*, plugins: Mapping[str, PluginSource] | None = None,
                    config: Mapping[str, Any] | None = None) -> Bot:
        # Runtime allows only one running instance per process.
        assert not started, 'a test may start only one bot'
        bot = await start_bot(platform, plugins=plugins or {}, config=config or {})
        started.append(bot)
        return bot

    yield start
    for bot in started:
        await bot.stop()
        bot.assert_clean()


@pytest.fixture
async def bot(bot_factory) -> Bot:
    """A bot with only the built-in plugins."""
    return await bot_factory()
