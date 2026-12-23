"""Deleting an already recalled message fails with MessageAlreadyDeletedError.

https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_messages_message_id.delete.html
"""
import asyncio

import pytest
from aiohttp import web

from botqraft.api.exception import ErrorCategory, MessageAlreadyDeletedError, PlatformError
from botqraft.api.types import Group
from harness import GROUP_OPENID, faults


@pytest.mark.parametrize('err_code, by_bot', [(40064010, True), (40064009, False)])
async def test_recalled_message_reports_who_recalled_it_and_keeps_the_evidence(bot_factory, platform, err_code, by_bot) -> None:
    bot = await bot_factory()

    @platform.route('DELETE', f'/v2/groups/{GROUP_OPENID}/messages/recalled')
    async def reject(call):
        return web.json_response({'err_code': err_code, 'message': 'already recalled', 'trace_id': 'trace-1'},
                                 status=400, headers={'Retry-After': '3'})

    # Existing handlers catch PlatformError.
    with pytest.raises(PlatformError) as raised:
        await asyncio.wrap_future(
            bot.runtime.server_interface.delete_message_with_id(Group(GROUP_OPENID), 'recalled', return_future=True))
    error = raised.value
    assert isinstance(error, MessageAlreadyDeletedError)
    assert error.by_bot is by_bot
    assert (error.category, error.http_code, error.err_code) == (ErrorCategory.INVALID_REQUEST, 400, err_code)
    assert (error.message, error.trace_id, error.retry_after) == ('already recalled', 'trace-1', 3)


async def test_other_rejections_stay_plain_platform_errors(bot_factory, platform) -> None:
    server = (await bot_factory()).runtime.server_interface
    target = Group(GROUP_OPENID)
    # 40064004: the message is too old to recall.
    platform.fail('DELETE', '/v2/groups/.*', faults.reject(40064004))
    with pytest.raises(PlatformError) as raised:
        await asyncio.wrap_future(server.delete_message_with_id(target, 'too-old', return_future=True))
    assert (type(raised.value), raised.value.err_code) == (PlatformError, 40064004)

    # The recall codes only have this meaning for deletions.
    platform.fail('POST', '/v2/groups/.*/messages', faults.reject(40064010))
    with pytest.raises(PlatformError) as raised:
        await asyncio.wrap_future(server.send(target, 'hello', return_future=True))
    assert (type(raised.value), raised.value.err_code) == (PlatformError, 40064010)
