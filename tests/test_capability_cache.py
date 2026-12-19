"""A forced probe must invalidate any reusable success before it starts."""
import json
import logging
from importlib.metadata import version
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest

from botqraft.compatibility import capability_checker as checker
from botqraft.constants.core_constant import VERSION


@pytest.fixture
def cache(tmp_path, monkeypatch) -> Path:
    path = tmp_path / 'capabilities.json'
    monkeypatch.setattr(checker, '_CACHE_PATH', path)
    return path


@pytest.fixture
def probe():
    success = CompletedProcess([], 0, 'BOTQRAFT_CAPABILITY_REPORT={"ok":true,"stage":"cleaned"}\n')
    with patch.object(checker.subprocess, 'run', return_value=success) as run:
        yield run


def test_forced_probe_cannot_leave_reusable_success(cache, probe) -> None:
    cache.write_text(json.dumps({'botqraft': VERSION, 'mcdr': version('mcdreforged')}), encoding='utf8')
    with patch.object(Path, 'unlink', side_effect=PermissionError('removal denied')):
        with pytest.raises(checker.CapabilityCheckError, match='removal denied') as raised:
            checker.check_capabilities(logging.getLogger(__name__), force=True)
    assert str(cache) in str(raised.value)
    probe.assert_not_called()


@pytest.mark.parametrize('old', ['{"botqraft":"older","mcdr":"older"}', '{'])
def test_unremovable_invalid_cache_still_probes(cache, probe, caplog, old) -> None:
    cache.write_text(old, encoding='utf8')
    with patch.object(Path, 'unlink', side_effect=PermissionError('removal denied')):
        checker.check_capabilities(logging.getLogger(__name__))
    probe.assert_called_once()
    assert 'removal denied' in caplog.text


def test_passing_probe_does_not_require_writable_cache(cache, probe, caplog) -> None:
    with patch.object(checker, 'safe_write', side_effect=PermissionError('write denied')):
        checker.check_capabilities(logging.getLogger(__name__))
    probe.assert_called_once()
    assert 'write denied' in caplog.text
    assert not cache.exists()
