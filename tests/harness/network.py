"""The network layer alone (loop, ApiClient, GatewayClient) against FakeQQPlatform.

For protocol tests that must observe intermediate gateway states or HTTP edge cases that a
fully started Runtime would hide behind its startup sequence.
"""
import asyncio
import logging
import threading
from concurrent.futures import Future
from types import SimpleNamespace
from typing import Any, Coroutine, Mapping

from botqraft.config import ConfigManager
from botqraft.network.api_client import ApiClient
from botqraft.network.gateway_client import GatewayClient
from botqraft.network.network_loop import NetworkLoop
from botqraft.runtime import Runtime

from .bot import APPID, SECRET
from .checks import LogCapture, assert_no_leaks, assert_no_new_threads, assert_no_violations, capture_raw
from .fake_platform import FakeQQPlatform


class NetworkStack:
    """A Runtime holding only network services. Gateway dispatches are collected in ``dispatched``."""

    def __init__(self, platform: FakeQQPlatform, config: Mapping[str, Any]) -> None:
        self.platform = platform
        self._threads_before = set(threading.enumerate())
        runtime = Runtime()
        runtime.config_manager = ConfigManager(runtime.logger, 'config.yml')
        settings = dict(config)
        # set_values refuses credential changes, as a live Runtime would; this one has not started yet.
        runtime.get_config().appid = settings.pop('appid', APPID)
        runtime.get_config().secret = settings.pop('secret', SECRET)
        if settings:
            runtime.config_manager.set_values(settings)
        runtime.logger.setLevel(logging.DEBUG if runtime.get_config().is_debug_on() else logging.INFO)
        runtime.logger.set_debug_options(runtime.get_config().debug)
        self._raw = capture_raw(runtime.logger)
        self._capture = LogCapture()
        runtime.logger.addHandler(self._capture)
        runtime.network_loop = NetworkLoop(runtime)
        runtime.api_client = ApiClient(runtime)
        platform.attach(runtime.api_client)
        runtime.gateway = GatewayClient(runtime)
        self.dispatched: list[dict[str, Any]] = []
        runtime.event_dispatcher = SimpleNamespace(submit_payload=self.dispatched.append)
        self.runtime = runtime
        self._app_secret = runtime.get_config().secret

    @property
    def log_lines(self) -> list[str]:
        return list(self._capture.lines)

    def submit(self, coroutine: Coroutine, operation: str = 'network test') -> Future:
        """Run ``coroutine`` on the network loop without waiting for it."""
        return self.runtime.network_loop.submit(coroutine, operation=operation)

    async def call(self, coroutine: Coroutine, operation: str = 'network test') -> Any:
        """Run ``coroutine`` on the network loop and return its result."""
        return await asyncio.wrap_future(self.submit(coroutine, operation))

    async def start(self) -> None:
        self.runtime.network_loop.start()
        await self.call(self.runtime.api_client.start(), 'HTTP start')

    async def close(self) -> None:
        try:
            await self.call(self.runtime.gateway.close(), 'gateway close')
            await self.call(self.runtime.api_client.close(), 'HTTP close')
        finally:
            self.runtime.network_loop.stop()
            self.runtime.logger.removeHandler(self._capture)
            self.runtime.logger.removeHandler(self._raw)

    def assert_clean(self) -> None:
        assert_no_leaks(self._raw.lines, (self._app_secret, *self.platform.secrets))
        assert_no_violations(self.platform.violations)
        assert_no_new_threads(self._threads_before)
