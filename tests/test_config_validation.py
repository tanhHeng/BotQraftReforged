"""Configuration files are validated before native repair and after merging defaults."""
import logging
from pathlib import Path

import pytest

from botqraft.config import ConfigManager

VALID = 'appid: "10001"\nsecret: original-secret\nhttp:\n  timeout: 5.0\n'


@pytest.fixture
def manager(tmp_path):
    path = tmp_path / 'config.yml'
    path.write_text(VALID, encoding='utf8')
    manager = ConfigManager(logging.getLogger('test-config'), path)
    manager.load()
    return manager


def test_missing_fields_are_repaired_on_startup(manager):
    config = manager.get_config()
    assert (config.appid, config.http.timeout, config.permission.mode) == ('10001', 5.0, 'mixed')
    repaired = Path(manager.path).read_text(encoding='utf8')
    assert 'permission:' in repaired and 'timeout: 5.0' in repaired


@pytest.mark.parametrize('content', [
    pytest.param('- not a mapping\n', id='top-level-list'),
    pytest.param(VALID.replace('http:\n  timeout: 5.0\n', 'http: 5\n'), id='scalar-section'),
    pytest.param(VALID + 'permission:\n  - mixed\n', id='list-section'),
    pytest.param(VALID + 'debug: null\n', id='null-section'),
    pytest.param(VALID.replace('5.0', 'true'), id='boolean-timeout'),
    pytest.param(VALID.replace('5.0', '-1'), id='negative-timeout'),
])
def test_malformed_file_keeps_current_config(manager, content):
    Path(manager.path).write_text(content, encoding='utf8')
    with pytest.raises(ValueError, match='Invalid BotQraft configuration') as raised:
        manager.load(initial=False)
    assert 'original-secret' not in str(raised.value)
    assert manager.get_config().http.timeout == 5.0
    assert Path(manager.path).read_text(encoding='utf8') == content


def test_boolean_timeout_is_rejected_at_runtime(manager):
    with pytest.raises(ValueError):
        manager.set_values({'http.timeout': True})
    manager.set_values({'http.timeout': 7})
    assert manager.get_config().http.timeout == 7
