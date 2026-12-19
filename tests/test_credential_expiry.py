"""Access tokens leave redaction once expired; permanent credentials never do."""
from io import StringIO
from types import SimpleNamespace

import pytest

from botqraft.config import ConfigManager
from botqraft.logging.logger import create_logger
from botqraft.network import ApiClient, PlatformError
from botqraft.runtime import Runtime


async def test_literal_expiry_in_logs_and_error_evidence(platform, tmp_path, monkeypatch):
    now = 0
    clock = SimpleNamespace(monotonic=lambda: now)
    monkeypatch.setattr('botqraft.network.access_token_provider.time', clock)
    monkeypatch.setattr('botqraft.logging.logger.time', clock)
    logger = create_logger(log_directory=tmp_path)
    console = StringIO()
    logger.console_handler.setStream(console)
    runtime = Runtime(logger=logger)
    runtime.config_manager = ConfigManager(logger, str(tmp_path / 'config.yml'))
    runtime.get_config().secret = 'permanent-sample'
    api = ApiClient(runtime)
    platform.attach(api)
    provider = api.token_provider
    sample = 'fake-access-token-1 fake-access-token-2 permanent-sample'

    @platform.route('GET', '/gateway')
    async def reject(call):
        return {'err_code': 40054002, 'message': sample}

    try:
        await api.start()
        now = 7140
        await provider.get_token()
        for now, first in [(7199, '[REDACTED]'), (7200, 'fake-access-token-1')]:
            logger.warning(sample)
            with pytest.raises(PlatformError) as error:
                await api.get_gateway()
            assert error.value.message == first + ' [REDACTED] [REDACTED]'
        for generation in range(2, 22):
            now = generation * 7140
            await provider.get_token()
            assert set(provider.secrets) == {'permanent-sample', *platform.tokens[-2:]}
    finally:
        await api.close()
        logger.unset_file()
    for output in (console.getvalue(), (tmp_path / 'botqraft.log').read_text(encoding='utf8')):
        assert '<redacted> <redacted> <redacted>' in output
        assert 'fake-access-token-1 <redacted> <redacted>' in output
        assert output.count('fake-access-token-1') == 1
        assert 'permanent-sample' not in output and 'fake-access-token-2' not in output
