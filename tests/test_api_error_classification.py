"""API error categories follow err_code, as documented at
https://bot.q.qq.com/wiki/develop/api-v2/dev-prepare/api-call-guide.html
"""
import pytest

from botqraft.network.exception import ErrorCategory, NetworkError, PlatformError, ResultUnknownError

from harness import faults

TOKEN_PATH = '/app/getAppAccessToken'


async def rejection(stack, coroutine):
    with pytest.raises(PlatformError) as raised:
        await stack.call(coroutine)
    return raised.value


@pytest.mark.parametrize('status, err_code, category, retryable', [
    (400, 49999999, ErrorCategory.INVALID_REQUEST, False),
    (400, 50000000, ErrorCategory.TRANSIENT, True),
    (400, 59999999, ErrorCategory.TRANSIENT, True),
    (400, 60000000, ErrorCategory.INVALID_REQUEST, False),
    (200, 50000001, ErrorCategory.TRANSIENT, True),
    (403, 50000001, ErrorCategory.TRANSIENT, True),
    (429, 50000001, ErrorCategory.TRANSIENT, True),
    (401, 11241, ErrorCategory.AUTHENTICATION, False),
    (403, 40034005, ErrorCategory.PERMISSION, False),
    (429, 40034005, ErrorCategory.RATE_LIMIT, True),
])
async def test_err_code_range_decides_the_category(network_factory, platform, status, err_code, category, retryable):
    stack = await network_factory()
    platform.fail('GET', '/gateway', faults.reject(err_code, status=status))
    error = await rejection(stack, stack.runtime.api_client.get_gateway())
    assert (error.category, error.retryable) == (category, retryable)
    assert (error.http_code, error.err_code) == (status, err_code)


async def test_server_error_code_keeps_the_token_even_with_http_401(network_factory, platform):
    stack = await network_factory()
    platform.fail('GET', '/gateway', faults.reject(50000001, status=401))
    error = await rejection(stack, stack.runtime.api_client.get_gateway())
    assert (error.category, error.retryable) == (ErrorCategory.TRANSIENT, True)
    await stack.call(stack.runtime.api_client.get_gateway())
    assert len(platform.tokens) == 1


@pytest.mark.parametrize('status', [200, 400, 403, 429, 500])
async def test_expired_token_code_is_not_replayed_and_the_next_call_uses_a_new_token(network_factory, platform, status):
    stack = await network_factory()
    api = stack.runtime.api_client
    platform.fail('GET', '/gateway', faults.reject(40011027, status=status))
    error = await rejection(stack, api.get_gateway())
    assert (error.category, error.retryable) == (ErrorCategory.AUTHENTICATION, False)
    assert len(platform.calls_to('GET', '/gateway')) == 1

    await stack.call(api.get_gateway())
    assert [call.headers['Authorization'] for call in platform.calls_to('GET', '/gateway')] == [
        'QQBot ' + token for token in platform.tokens]
    assert len(platform.tokens) == 2


@pytest.mark.parametrize('status, code, category', [
    (400, 50000001, ErrorCategory.INVALID_REQUEST),
    (400, 40011027, ErrorCategory.INVALID_REQUEST),
    (401, 50000001, ErrorCategory.AUTHENTICATION),
    (400, 100001, ErrorCategory.RATE_LIMIT),
    (400, 100007, ErrorCategory.AUTHENTICATION),
])
async def test_credential_codes_do_not_follow_the_openapi_rules(network_factory, platform, status, code, category):
    stack = await network_factory()
    provider = stack.runtime.api_client.token_provider
    provider.invalidate(platform.tokens[-1])
    platform.fail('POST', TOKEN_PATH, faults.reject(code, status=status))
    error = await rejection(stack, provider.get_token())
    assert (error.category, error.code) == (category, code)


async def test_interrupted_token_fetch_leaves_the_waiting_write_definitely_unsent(network_factory, platform):
    stack = await network_factory()
    api = stack.runtime.api_client
    api.token_provider.invalidate(platform.tokens[-1])
    platform.fail('POST', TOKEN_PATH, faults.drop_connection())
    with pytest.raises(NetworkError) as raised:
        await stack.call(api.delete_panel('unsent'))
    assert (raised.value.category, raised.value.retryable) == (ErrorCategory.NETWORK, True)
    assert platform.calls_to('DELETE', '/v2/panels/unsent') == []


@pytest.mark.parametrize('err_code', [304023, 304024])
async def test_audit_codes_still_report_an_unknown_result(network_factory, platform, err_code):
    stack = await network_factory()
    platform.fail('GET', '/gateway', faults.reject(err_code, status=202))
    with pytest.raises(ResultUnknownError) as raised:
        await stack.call(stack.runtime.api_client.get_gateway())
    assert (raised.value.err_code, raised.value.retryable) == (err_code, False)
