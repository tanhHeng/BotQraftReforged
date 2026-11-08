"""Log capture plus the teardown invariants shared by every harness."""
import logging
import re
import threading
import time
from typing import Iterable

_RAW_AUTHORIZATION = re.compile(r'QQBot (?!<redacted>)')


class LogCapture(logging.Handler):
    """Collects formatted records from a botqraft logger.

    Attach it after the logger's console handler: that handler's SecretFilter rewrites records
    in place, so the captured lines are exactly what the console and log file show.
    """

    def __init__(self) -> None:
        super().__init__(logging.NOTSET)
        self.lines: list[str] = []
        self._formatter = logging.Formatter('%(levelname)s %(message)s')

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self._formatter.format(record))


def capture_raw(logger: logging.Logger) -> LogCapture:
    """Capture log calls before any SecretFilter runs: credentials must never be passed to a log call at all."""
    capture = LogCapture()
    logger.handlers.insert(0, capture)
    return capture


def assert_no_leaks(lines: Iterable[str], secrets: Iterable[str]) -> None:
    lines = list(lines)
    leaked = [secret for secret in secrets if any(secret in line for line in lines)]
    assert not leaked, 'credentials reached the log: {}'.format(leaked)
    assert not any(_RAW_AUTHORIZATION.search(line) for line in lines), 'an Authorization header reached the log'


def assert_no_violations(violations: list[str]) -> None:
    # Tests that provoke a violation on purpose consume it with platform.take_violations().
    assert not violations, 'requests broke official platform rules: {}'.format(violations)


def assert_no_new_threads(before: set[threading.Thread], timeout: float = 5) -> None:
    deadline = time.monotonic() + timeout
    while True:
        # Threads named asyncio_* belong to the test loop's default executor, not to the code under test.
        alive = [thread.name for thread in threading.enumerate()
                 if thread not in before and not thread.name.startswith('asyncio_')]
        if not alive or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    assert not alive, 'threads still running after stop: {}'.format(alive)
