"""User and group queries through the server interface.

Paths, parameters and bodies follow the official API reference:
https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_users_user_openid_info.get.html
https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_info.get.html
https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_bot_state.get.html
https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_announces.get.html
"""
import asyncio

import pytest

from botqraft.api.exception import NotReadyError, PlatformError
from botqraft.api.types import (
    BotPermissionItem, C2C, Group, GroupAnnouncement, GroupAnnouncementPage, GroupBotState, GroupInfo, MemberRole, UserInfo,
)
from harness import GROUP_OPENID, USER_OPENID, faults

USER_INFO = f'/v2/users/{USER_OPENID}/info'
GROUP_INFO = f'/v2/groups/{GROUP_OPENID}/info'
BOT_STATE = f'/v2/groups/{GROUP_OPENID}/bot_state'
ANNOUNCES = f'/v2/groups/{GROUP_OPENID}/announces'

QUERIES = {
    USER_INFO: lambda server: server.get_user_info(C2C(USER_OPENID)),
    GROUP_INFO: lambda server: server.get_group_info(Group(GROUP_OPENID)),
    BOT_STATE: lambda server: server.get_group_bot_state(Group(GROUP_OPENID)),
    ANNOUNCES: lambda server: server.get_group_announcements(Group(GROUP_OPENID)),
}


@pytest.fixture
async def bot(bot_factory):
    return await bot_factory()


@pytest.fixture
def server(bot):
    return bot.runtime.server_interface


def respond(platform, path, body):
    @platform.route('GET', path)
    async def handler(call):
        return body


async def test_user_info(server, platform) -> None:
    info = await asyncio.wrap_future(QUERIES[USER_INFO](server))
    assert isinstance(info, UserInfo)
    assert (info.username, info.allow_proactive_msg) == ('Alice', True)
    assert info.avatar.startswith('https://thirdqq.qlogo.cn/')
    assert len(platform.calls_to('GET', USER_INFO)) == 1


async def test_group_info(server, platform) -> None:
    info = await asyncio.wrap_future(QUERIES[GROUP_INFO](server))
    assert info == GroupInfo(
        group_openid=GROUP_OPENID, group_name='Reading club', group_finger_memo='One good book a week',
        group_class_text='Culture', group_tags=['reading', 'literature'], group_member_num=256,
        owner_openid='owner-route', owner_union_openid='owner-union')
    assert len(platform.calls_to('GET', GROUP_INFO)) == 1


async def test_group_bot_state(server, platform) -> None:
    state = await asyncio.wrap_future(QUERIES[BOT_STATE](server))
    assert isinstance(state, GroupBotState)
    assert (state.member_openid, state.joined_at) == ('bot-member-route', '2025-06-15T14:30:00+08:00')
    assert (state.allow_proactive_msg, state.recv_msg_setting) == (False, 'only_mention')
    assert state.member_role is MemberRole.ADMIN
    assert state.admin_permissions == [
        BotPermissionItem(permission='remove_member', group_authorized=True),
        BotPermissionItem(permission='recall_others_message', group_authorized=True),
        BotPermissionItem(permission='at_all_members', group_authorized=False),
    ]
    assert len(platform.calls_to('GET', BOT_STATE)) == 1


async def test_group_announcements_pass_paging_parameters(server, platform) -> None:
    page = await asyncio.wrap_future(QUERIES[ANNOUNCES](server))
    assert isinstance(page, GroupAnnouncementPage)
    assert page.next_cursor == ''
    assert [item.type for item in page.announces] == ['instruction', 'announcement']
    assert page.announces[1] == GroupAnnouncement(
        content='Meeting tonight', publish_time='2026-12-03T16:31:08+08:00', pinned=True,
        publisher_openid='owner-route', publisher_name='Alice', read_count=2,
        images=['https://gdynamic.qpic.cn/gdynamic/fake-image/628'], type='announcement')

    await asyncio.wrap_future(server.get_group_announcements(Group(GROUP_OPENID), limit=50, cursor='next page&1'))
    assert [call.query for call in platform.calls_to('GET', ANNOUNCES)] == [
        {'limit': '10', 'cursor': ''}, {'limit': '50', 'cursor': 'next page&1'}]


async def test_permission_and_friend_rejections_fail_the_future(server, platform, subtests) -> None:
    for path, query in QUERIES.items():
        err_code = 40184001 if path == USER_INFO else 11253
        with subtests.test(path=path):
            platform.fail('GET', path, faults.reject(err_code))
            with pytest.raises(PlatformError) as raised:
                await asyncio.wrap_future(query(server))
            assert raised.value.err_code == err_code
            # A rejected query is not retried.
            assert len(platform.calls_to('GET', path)) == 1


async def test_wrong_field_types_fail_the_future_with_platform_error(server, platform, subtests) -> None:
    for path, body in [
        (USER_INFO, {'allow_proactive_msg': 'true'}),
        (GROUP_INFO, {'group_member_num': '256'}),
        (GROUP_INFO, {'group_tags': ['reading', 1]}),
        (BOT_STATE, {'member_role': 1}),
        (BOT_STATE, {'admin_permissions': [{'permission': 'remove_member', 'group_authorized': 1}]}),
        (ANNOUNCES, {'announces': {}, 'next_cursor': ''}),
        (ANNOUNCES, {'announces': [{'read_count': True}]}),
    ]:
        with subtests.test(path=path, body=body):
            respond(platform, path, body)
            with pytest.raises(PlatformError) as raised:
                await asyncio.wrap_future(QUERIES[path](server))
            assert raised.value.http_code == 200


async def test_missing_fields_are_none_and_unknown_fields_are_ignored(server, platform) -> None:
    respond(platform, USER_INFO, {'username': 'Bob', 'level': 3})
    info = await asyncio.wrap_future(QUERIES[USER_INFO](server))
    assert info.serialize() == {'union_openid': None, 'username': 'Bob', 'avatar': None, 'allow_proactive_msg': None}

    # Values outside the documented set pass through unchanged.
    respond(platform, BOT_STATE, {'member_role': 'visitor'})
    state = await asyncio.wrap_future(QUERIES[BOT_STATE](server))
    assert (state.member_role, state.admin_permissions) == ('visitor', None)


async def test_invalid_arguments_raise_without_a_request(server, platform, subtests) -> None:
    user, group = C2C(USER_OPENID), Group(GROUP_OPENID)
    for name, call, expected in [
        ('user info of a group', lambda: server.get_user_info(group), TypeError),
        ('group info of a user', lambda: server.get_group_info(user), TypeError),
        ('bot state of a user', lambda: server.get_group_bot_state(user), TypeError),
        ('announcements of a user', lambda: server.get_group_announcements(user), TypeError),
        ('plain OpenID', lambda: server.get_group_info(GROUP_OPENID), TypeError),
        ('missing user OpenID', lambda: server.get_user_info(C2C()), ValueError),
        ('blank group OpenID', lambda: server.get_group_info(Group(' ')), ValueError),
        ('limit 0', lambda: server.get_group_announcements(group, limit=0), ValueError),
        ('limit 51', lambda: server.get_group_announcements(group, limit=51), ValueError),
        ('boolean limit', lambda: server.get_group_announcements(group, limit=True), TypeError),
        ('string limit', lambda: server.get_group_announcements(group, limit='10'), TypeError),
        ('missing cursor', lambda: server.get_group_announcements(group, cursor=None), TypeError),
    ]:
        with subtests.test(name), pytest.raises(expected):
            call()
    assert platform.calls_to('GET', '/v2/(users|groups)/.*') == []


async def test_queries_are_refused_while_the_bot_is_not_ready(bot, server, platform, subtests) -> None:
    await bot.stop()
    for path, query in QUERIES.items():
        with subtests.test(path=path), pytest.raises(NotReadyError):
            query(server)
    assert platform.calls_to('GET', '/v2/(users|groups)/.*') == []
