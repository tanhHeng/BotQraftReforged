"""Shared fixtures: a fake QQ platform, a bot running against it, or its network layer alone.

Teardown of ``bot_factory`` and ``network_factory`` runs the harness invariants, so every test
also checks for leaked credentials and surviving threads (and, for bots, media-store residue).
"""
from typing import Any, Mapping

import pytest

from harness import Bot, FakeQQPlatform, start_bot
from harness.bot import PluginSource
from harness.network import NetworkStack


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
async def network_factory(platform, tmp_path, monkeypatch):
    """Start the network layer alone, with ApiClient open: ``await network_factory(config={...})``."""
    monkeypatch.chdir(tmp_path)
    stacks: list[NetworkStack] = []

    async def start(*, config: Mapping[str, Any] | None = None) -> NetworkStack:
        stack = NetworkStack(platform, config or {})
        stacks.append(stack)
        await stack.start()
        return stack

    yield start
    for stack in stacks:
        await stack.close()
        stack.assert_clean()
