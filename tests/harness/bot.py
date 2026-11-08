"""A complete Runtime wired to FakeQQPlatform, plus the checks every test gets on teardown."""
import asyncio
import logging
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from ruamel.yaml import YAML

from botqraft.bootstrap import initialize_environment
from botqraft.runtime import Runtime
from botqraft.runtime_args import RuntimeArgs
from botqraft.state import RuntimeState

from .fake_platform import FakeQQPlatform

APPID = 'fake-appid'
SECRET = 'fake-app-secret-private'

# Plugin sources: a Path (file or directory, copied) or Python source text written as <name>.py.
PluginSource = Path | str


class _Capture(logging.Handler):
    # Sees records after the logger's own secret filter, i.e. exactly what any log output would contain.
    def __init__(self) -> None:
        super().__init__(logging.NOTSET)
        self.lines: list[str] = []
        self._formatter = logging.Formatter('%(levelname)s %(message)s')

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self._formatter.format(record))


class Bot:
    """A started Runtime. Plugins live in ./plugins of the test's working directory."""

    def __init__(self, runtime: Runtime, platform: FakeQQPlatform, capture: _Capture, threads: set[threading.Thread]) -> None:
        self.runtime = runtime
        self.platform = platform
        # Set when a test intentionally leaves images in the media store.
        self.keep_media = False
        self._capture = capture
        self._threads_before = threads
        self._stopped = False
        self._app_secret = runtime.get_config().secret

    @property
    def log_lines(self) -> list[str]:
        return list(self._capture.lines)

    def set_config(self, values: Mapping[str, Any]) -> None:
        """Apply dotted-key configuration values to the running bot."""
        self.runtime.config_manager.set_values(dict(values))
        self.runtime.on_config_changed()

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        try:
            # A failed start has already stopped itself; stopping twice would rerun shutdown hooks.
            if self.runtime.state not in (RuntimeState.STOPPED, RuntimeState.FAILED):
                await asyncio.to_thread(self.runtime.stop, interrupted=True)
        finally:
            self.runtime.logger.removeHandler(self._capture)
            self.runtime.logger.unset_file()

    def assert_clean(self) -> None:
        """Invariants every bot must hold after stopping, whatever the test did."""
        leaked = [secret for secret in (self._app_secret, *self.platform.secrets)
                  if any(secret in line for line in self._capture.lines)]
        assert not leaked, 'credentials reached the log: {}'.format(leaked)
        assert not any('QQBot ' in line for line in self._capture.lines), 'an Authorization header reached the log'
        if not self.keep_media:
            assert not self.platform.media_images, 'media store images left behind: {}'.format(sorted(self.platform.media_images))
        deadline = time.monotonic() + 5
        while True:
            # Threads named asyncio_* belong to the test loop's default executor, not to the Runtime.
            alive = [thread.name for thread in threading.enumerate()
                     if thread not in self._threads_before and not thread.name.startswith('asyncio_')]
            if not alive or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        assert not alive, 'threads still running after stop: {}'.format(alive)


def _write_plugins(plugins: Mapping[str, PluginSource]) -> None:
    for name, source in plugins.items():
        if isinstance(source, Path):
            target = Path('plugins') / source.name
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                shutil.copyfile(source, target)
        else:
            (Path('plugins') / (name + '.py')).write_text(source, encoding='utf8')


def _write_config(config: Mapping[str, Any]) -> None:
    yaml = YAML()
    path = Path('config.yml')
    with path.open(encoding='utf8') as stream:
        document = yaml.load(stream)
    values = {'appid': APPID, 'secret': SECRET, 'plugin_directories': ['plugins'],
              'disable_console_thread': True, 'disable_console_color': True, **config}
    for key, value in values.items():
        *parents, leaf = key.split('.')
        node = document
        for parent in parents:
            node = node[parent]
        node[leaf] = value
    with path.open('w', encoding='utf8') as stream:
        yaml.dump(document, stream)


async def start_bot(platform: FakeQQPlatform, *, plugins: Mapping[str, PluginSource], config: Mapping[str, Any]) -> Bot:
    """Initialize a deployment in the current directory and start it against ``platform``.

    :param plugins: Plugins to install before start, keyed by name.
    :param config: Dotted-key overrides written to config.yml before start.
    """
    threads = set(threading.enumerate())
    args = RuntimeArgs()
    initialize_environment(args)
    _write_plugins(plugins)
    _write_config(config)
    runtime = Runtime(args)
    capture = _Capture()
    runtime.logger.addHandler(capture)
    runtime.initialize_local()
    # The only seam into ApiClient's host; every HTTP call, including token refresh, uses it.
    runtime.api_client._base_url = platform.base_url
    bot = Bot(runtime, platform, capture, threads)
    # Cancelling a to_thread await leaves the worker running, so keep the task and let it finish before stopping.
    startup = asyncio.ensure_future(asyncio.to_thread(runtime.start))
    try:
        await asyncio.shield(startup)
        await platform.wait_connected()
    except BaseException:
        await asyncio.gather(startup, return_exceptions=True)
        await bot.stop()
        raise
    return bot
