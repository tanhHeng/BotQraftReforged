"""Raw response diagnostics preserve message whitespace without exposing credentials.

Credential absence in captured logs is checked by the network_factory teardown for every test.
"""
import json
from io import StringIO
from pathlib import Path

import pytest
from aiohttp import web

from botqraft.config import ConfigManager
from botqraft.logging.logger import SecretFilter, create_logger
from botqraft.network.exception import PlatformError
from botqraft.runtime import Runtime


def test_nested_credentials_and_gateway_address_are_redacted():
    filter_ = SecretFilter()
    body = {'access_token': 'new-token-before-cache', 'nested': [{'token': 'nested-token',
            'session_id': 'private-session', 'clientSecret': 'private-secret'}],
            'url': "wss://gateway.example/ws?x=a'b&ticket=private-ticket",
            'd': {'content': ' /echo exact  spaces ', 'author': {'avatar': 'https://avatar.example/?key=private-avatar'},
                  'message_scene': {'ext': ['auth_token=private-event-token', 'msg_idx=reference-index']}}}
    rendered = filter_.sanitize_response(json.dumps(body))
    redacted = json.loads(rendered)
    assert redacted['d']['content'] == ' /echo exact  spaces '
    assert redacted['d']['message_scene']['ext'] == ['auth_token=<redacted>', 'msg_idx=reference-index']
    for private in ('new-token-before-cache', 'nested-token', 'private-session', 'private-secret',
                    'private-ticket', 'private-event-token', 'private-avatar'):
        assert private not in rendered
    assert redacted['access_token'] == '<redacted>'
    assert body['access_token'] == 'new-token-before-cache'
    assert redacted['url'] == '<redacted>'


def test_non_json_and_control_characters_are_safe():
    filter_ = SecretFilter()
    filter_.add('known-secret')
    rendered = filter_.sanitize_response(b'failed\nsecret=unknown-secret known-secret \x1b[31m')
    assert 'unknown-secret' not in rendered
    assert 'known-secret' not in rendered
    assert '\x1b' not in rendered
    assert len(rendered.splitlines()) == 1
    assert 'failed\n' in json.loads(rendered)


@pytest.mark.parametrize('fragment', [
    'token=private-token client_secret=private-secret session_id=private-session',
    'Authorization: QQBot private-auth', 'authorization=Bearer private-auth', 'auth Bearer\nprivate-auth',
    'authorization:Bearer\r\nprivate-auth',
    'Authorization: Basic private-auth', 'gateway wss://example.invalid/ws?ticket=private-ticket',
    r'gateway ws:\/\/example.invalid\/private-ticket',
    '{"session_id":"private-session","clientSecret":"private secret',
    '{"token":"private-token","authorization":"Bearer private-auth',
    'raw_url=https://example.invalid/?signature=private-url',
])
def test_uncached_diagnostics_reach_both_handlers_safely(fragment: str, tmp_path: Path) -> None:
    logger = create_logger(log_directory=tmp_path, debug=True)
    console = StringIO()
    logger.console_handler.setStream(console)
    body = ' /echo  keep   spaces  ' + fragment
    try:
        rendered = logger.secret_filter.sanitize_response(body)
        assert 'private' not in rendered
        logger.debug('raw %s', rendered)
        logger.warning('plain %s', body)
    finally:
        logger.unset_file()
    for output in (console.getvalue(), (tmp_path / 'botqraft.log').read_text(encoding='utf-8')):
        assert output.count(' /echo  keep   spaces  ') == 2
        assert 'private' not in output and 'example.invalid' not in output
        assert '<redacted>' in output


@pytest.mark.parametrize('value', ['true', 1, None])
def test_raw_debug_switch_is_type_checked(value):
    manager = ConfigManager(Runtime().logger, 'unused-raw-test-config.yml')
    with pytest.raises(ValueError):
        manager.validate({'debug': {'raw_response': value}})


def raw_lines(stack):
    return [line for line in stack.log_lines if 'Raw response ' in line]


async def test_all_debug_does_not_implicitly_enable_raw_bodies(network_factory):
    stack = await network_factory(config={'debug.all': True, 'debug.raw_response': False})
    await stack.call(stack.runtime.api_client.get_gateway())
    assert raw_lines(stack) == []


async def test_http_response_diagnostics_redact_before_token_is_cached(network_factory, platform):
    stack = await network_factory(config={'debug.raw_response': True})
    assert await stack.call(stack.runtime.api_client.get_gateway()) == platform.gateway_url
    logs = '\n'.join(raw_lines(stack))
    assert '[HTTP]' in logs
    assert '[http_code:200]' in logs
    assert '"expires_in":7200' in logs
    # Redacting the logged body must not touch the cached credential itself.
    assert await stack.call(stack.runtime.api_client.token_provider.get_token()) == platform.tokens[-1]
    assert len(platform.calls_to('POST', '/app/getAppAccessToken')) == 1


async def test_malformed_http_response_still_logs_safe_body(network_factory, platform):
    platform.register_secret('private-error-token')

    @platform.route('GET', '/gateway')
    async def malformed(call):
        return web.Response(text='not-json auth_token=private-error-token')

    stack = await network_factory(config={'debug.raw_response': True})
    with pytest.raises(PlatformError) as raised:
        await stack.call(stack.runtime.api_client.get_gateway())
    assert raised.value.http_code == 200
    assert any('not-json' in line for line in raw_lines(stack))
