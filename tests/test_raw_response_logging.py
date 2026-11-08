"""Raw response diagnostics preserve message whitespace without exposing credentials.

Credential absence in captured logs is checked by the network_factory teardown for every test.
"""
import json

import pytest
from aiohttp import web

from botqraft.config import ConfigManager
from botqraft.logging.logger import SecretFilter
from botqraft.network.exception import PlatformError
from botqraft.runtime import Runtime


def test_nested_credentials_and_gateway_address_are_redacted():
    filter_ = SecretFilter()
    body = {'access_token': 'new-token-before-cache', 'nested': [{'token': 'nested-token',
            'session_id': 'private-session', 'clientSecret': 'private-secret'}],
            'url': 'wss://gateway.example/ws?ticket=private-ticket',
            'd': {'content': ' /echo exact  spaces ', 'message_scene': {
                'ext': ['auth_token=private-event-token', 'msg_idx=reference-index']}}}
    rendered = filter_.sanitize_response(json.dumps(body))
    redacted = json.loads(rendered)
    assert redacted['d']['content'] == ' /echo exact  spaces '
    assert redacted['d']['message_scene']['ext'] == ['auth_token=<redacted>', 'msg_idx=reference-index']
    for private in ('new-token-before-cache', 'nested-token', 'private-session', 'private-secret',
                    'private-ticket', 'private-event-token'):
        assert private not in rendered
    assert redacted['access_token'] == '<redacted>'
    assert body['access_token'] == 'new-token-before-cache'


def test_non_json_and_control_characters_are_safe():
    filter_ = SecretFilter()
    filter_.add('known-secret')
    rendered = filter_.sanitize_response(b'failed\nsecret=unknown-secret known-secret \x1b[31m')
    assert 'unknown-secret' not in rendered
    assert 'known-secret' not in rendered
    assert '\x1b' not in rendered
    assert len(rendered.splitlines()) == 1
    assert 'failed\n' in json.loads(rendered)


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
