"""A complete Runtime wired to FakeQQPlatform, plus the checks every test gets on teardown."""
import asyncio
import shutil
import threading
from pathlib import Path
from typing import Any, Mapping

from ruamel.yaml import YAML

from botqraft.bootstrap import initialize_environment
from botqraft.runtime import Runtime
from botqraft.runtime_args import RuntimeArgs
from botqraft.state import RuntimeState

from .checks import LogCapture, assert_no_leaks, assert_no_new_threads, assert_no_violations, capture_raw
from .fake_platform import FakeQQPlatform

APPID = 'fake-appid'
SECRET = 'fake-app-secret-private'

# Plugin sources: a Path (file or directory, copied) or Python source text written as <name>.py.
PluginSource = Path | str


class Bot:
    """A started Runtime. Plugins live in ./plugins of the test's working directory."""

    def __init__(self, runtime: Runtime, platform: FakeQQPlatform, capture: LogCapture, raw: LogCapture,
                 threads: set[threading.Thread]) -> None:
        self.runtime = runtime
        self.platform = platform
        # Set when a test intentionally leaves images in the media store.
        self.keep_media = False
        self._capture = capture
        self._raw = raw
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
            self.runtime.logger.removeHandler(self._raw)
            self.runtime.logger.unset_file()

    def assert_clean(self) -> None:
        """Invariants every bot must hold after stopping, whatever the test did."""
        assert_no_leaks(self._raw.lines, (self._app_secret, *self.platform.secrets))
        assert_no_violations(self.platform.violations)
        if not self.keep_media:
            assert not self.platform.media_images, 'media store images left behind: {}'.format(sorted(self.platform.media_images))
        assert_no_new_threads(self._threads_before)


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
    raw = capture_raw(runtime.logger)
    capture = LogCapture()
    runtime.logger.addHandler(capture)
    runtime.initialize_local()
    platform.attach(runtime.api_client)
    bot = Bot(runtime, platform, capture, raw, threads)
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
