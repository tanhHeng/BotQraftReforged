"""Exercise permission persistence and console scopes without a QQ connection."""
from collections.abc import Iterator
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from harness import USER_ID, USER_OPENID, c2c_message

from botqraft.bootstrap import initialize_environment
from botqraft.command.command_source import ConsoleSource
from botqraft.event.event_parser import EventParser
from botqraft.message.message_received import QQMessageReceived
from botqraft.message.user import User
from botqraft.permission.permission_manager import PermissionManager
from botqraft.runtime import Runtime
from botqraft.runtime_args import RuntimeArgs


@pytest.fixture
def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Runtime]:
    monkeypatch.chdir(tmp_path)
    args = RuntimeArgs()
    initialize_environment(args)
    bot = Runtime(args)
    try:
        bot.start_local()
        yield bot
    finally:
        bot.stop(interrupted=True)
        bot.logger.unset_file()


def reload_permissions(runtime: Runtime) -> PermissionManager:
    manager = PermissionManager(runtime, 'permissions.yml')
    manager.load_permission_file()
    return manager


# permissions.md: an explicit zero takes precedence over the owner's role default.
@pytest.mark.parametrize('remove', [False, True])
def test_failed_write_preserves_restriction(runtime: Runtime, remove: bool) -> None:
    manager = runtime.permission_manager
    owner = User(id='member', scene='group', group_openid='room', member_role='owner')
    assert manager.get_permission(owner) == 4
    manager.set_permission(owner, 0)
    with patch('os.replace', side_effect=PermissionError('write denied')), pytest.raises(PermissionError):
        if remove:
            manager.remove_permission(owner)
        else:
            manager.set_permission(owner, 1)
    assert manager.get_permission(owner) == 0
    assert reload_permissions(runtime).get_permission(owner) == 0


def test_replace_all_grants_in_one_write(runtime: Runtime) -> None:
    manager = runtime.permission_manager
    user = User(id='member', scene='group', group_openid='room')
    key = manager.encode_key(user)
    manager.add_player(key, 4)
    manager.add_player(key, 0)
    manager.set_permission(user, 3, global_scope=True)
    with patch('os.replace', wraps=os.replace) as replace:
        manager.set_permission(user, 2)
    assert replace.call_count == 1
    restored = reload_permissions(runtime)
    assert restored.get_permission(user) == 2
    assert key not in restored.get_permission_group_list(0)
    restored.remove_permission(user)
    assert restored.get_permission(user) == 3


def test_changed_avatar_url_does_not_rewrite_known_users(runtime: Runtime) -> None:
    def seen(username: str, avatar: str) -> User:
        return User(id='member', scene='c2c', user_openid='private-route', username=username, avatar=avatar)

    assert runtime.users.record(seen('old', 'https://qlogo.invalid/1'))
    assert not runtime.users.record(seen('old', 'https://qlogo.invalid/2'))
    assert runtime.users.record(seen('new', 'https://qlogo.invalid/2'))


def console(runtime: Runtime, arguments: str) -> str:
    with patch.object(runtime.logger, 'info') as log:
        runtime.execute_console('/botqraft permission ' + arguments).result(timeout=5)
    return log.call_args.args[1]


# operations.md: only private scopes require a known private conversation.
@pytest.mark.parametrize('scope, key', [('--group room', 'group:room:member'), ('--global', 'global:member'),
                                        ('-g', 'global:member'), ('--c2c', 'c2c:private-route:member')])
def test_console_grant_lifecycle(runtime: Runtime, scope: str, key: str) -> None:
    if scope == '--c2c':
        runtime.users.record(User(id='member', scene='c2c', user_openid='private-route'))
    console(runtime, f'set member 2 {scope}')
    assert reload_permissions(runtime).get_player_permission_level(key, auto_add=False) == 2
    reply = console(runtime, f'query member {scope}')
    assert 'member' in reply and '2' in reply
    console(runtime, f'remove member {scope}')
    assert reload_permissions(runtime).get_player_permission_level(key, auto_add=False) is None


def test_console_requires_unambiguous_scope_and_known_private_route(runtime: Runtime) -> None:
    language = ConsoleSource(runtime).get_preference().language
    tr = runtime.translation_manager.tr
    for command in ('set member 2', 'query member', 'remove member'):
        assert console(runtime, command + ' --c2c') == tr('botqraft.permission.unknown_user', language=language)
    with patch.object(runtime.users, 'get_user', side_effect=AssertionError('unexpected lookup')):
        for flags in ('--c2c --group room', '--global --c2c', '--group room -g'):
            assert console(runtime, 'set member 2 ' + flags) == tr('botqraft.permission.scope_conflict', language=language)
    assert not any(runtime.permission_manager.get_permission_group_list(i) for i in range(5))


def test_console_scope_conflicts_preserve_grants(runtime: Runtime) -> None:
    language = ConsoleSource(runtime).get_preference().language
    conflict = runtime.translation_manager.tr('botqraft.permission.scope_conflict', language=language)
    console(runtime, 'set member 2 -g')
    with patch.object(runtime.users, 'get_user') as lookup:
        assert console(runtime, 'remove --c2c member -g') == conflict
        for action in ('query', 'remove'):
            assert console(runtime, f'{action} --group a member --group b') == conflict
        assert console(runtime, 'set member 3 --group a --group b') == conflict
        lookup.assert_not_called()
    restored = reload_permissions(runtime)
    assert restored.get_player_permission_level('global:member', auto_add=False) == 2
    assert not restored.get_permission_group_list(3)


def test_console_scope_before_target(runtime: Runtime) -> None:
    console(runtime, 'set member 2 -g')
    expected = console(runtime, 'query member --global')
    assert 'member' in expected and '2' in expected
    assert console(runtime, 'query --global member') == expected
    assert console(runtime, 'query --global member -g') == expected
    console(runtime, 'remove --global member')
    assert reload_permissions(runtime).get_player_permission_level('global:member', auto_add=False) is None
    console(runtime, 'set member 3 --group room --group room')
    assert '3' in console(runtime, 'query --group room member --group room')


def test_console_requires_scope_and_user_in_preferred_language(runtime: Runtime) -> None:
    tr = runtime.translation_manager.tr
    for language in ('en_us', 'zh_cn'):
        runtime.execute_console('/botqraft pref language set ' + language).result(timeout=5)
        assert console(runtime, 'query member') == tr('botqraft.permission.console_scope_required', language=language)
        assert console(runtime, 'query -g') == tr('botqraft.permission.console_user_required', language=language)


@pytest.mark.parametrize('flag', ['', ' --c2c'])
def test_c2c_self_grant_verifies_message_route(runtime: Runtime, flag: str) -> None:
    runtime.config_manager.set_values({'permission.super_admins': [USER_ID]})
    runtime.on_config_changed()
    command = '/botqraft permission set 2' + flag
    message = EventParser(runtime).parse({'t': 'C2C_MESSAGE_CREATE', 'd': c2c_message(command, msg_id='grant')})
    assert isinstance(message, QQMessageReceived)
    source = message.get_command_source()
    runtime.users.record(User(id=USER_ID, scene='c2c', user_openid='other-route'))
    with patch.object(source, 'reply') as reply:
        runtime.server_interface.execute_command(command, source)
        reply.assert_called_once_with('C2C permissions require a known User with its verified private route')
        assert not reload_permissions(runtime).get_permission_group_list(2)
        runtime.users.record(source.user)
        runtime.server_interface.execute_command(command, source)
    key = f'c2c:{USER_OPENID}:{USER_ID}'
    assert reload_permissions(runtime).get_player_permission_level(key, auto_add=False) == 2
