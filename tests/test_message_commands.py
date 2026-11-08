"""Incoming commands against real plugins and sources, through the fake platform."""
import asyncio
import json
from pathlib import Path

import pytest
from mcdreforged.utils.string_utils import clean_minecraft_color_code

from harness import GROUP_OPENID, USER_ID, USER_OPENID

ECHO = Path(__file__).resolve().parents[1] / 'example_plugins' / 'echo.py'
ROUTES = {'group': GROUP_OPENID, 'c2c': USER_OPENID}


@pytest.fixture
async def echo_bot(bot_factory):
    return await bot_factory(plugins={'echo': ECHO})


async def command(platform, scene, content, msg_id):
    """Send ``content`` as a group @-message or a C2C message and return the bot's reply."""
    if scene == 'group':
        await platform.push_group_at(content, msg_id=msg_id)
    else:
        await platform.push_c2c(content, msg_id=msg_id)
    reply = await platform.next_sent()
    assert (reply.scene, reply.conversation) == (scene, ROUTES[scene])
    return reply.payload


@pytest.mark.parametrize('scene, content', [('group', '  /echo hello  world '), ('c2c', '/echo hello  world ')])
async def test_group_at_spaces_and_unpadded_c2c_preserve_echo_arguments(echo_bot, platform, scene, content):
    payload = await command(platform, scene, content, 'incoming-' + scene)
    assert payload == {'msg_type': 0, 'content': 'hello  world ', 'msg_id': 'incoming-' + scene, 'msg_seq': 1}


@pytest.mark.parametrize('scene, content', [('group', ' /botqraft'), ('c2c', '/botqraft')])
async def test_builtin_root_shows_version_and_input_help(echo_bot, platform, scene, content):
    payload = await command(platform, scene, content, 'root-' + scene)
    assert payload['msg_type'] == 2
    markdown = payload['markdown']['content']
    assert 'BotQraft' in markdown
    assert '<qqbot-cmd-input text="%2Fbotqraft" show="%2Fbotqraft" reference="false" />' in markdown
    assert '<qqbot-cmd-input text="%2Fecho" show="%2Fecho" reference="false" />' in markdown
    assert (payload['msg_id'], payload['msg_seq']) == ('root-' + scene, 1)
    assert [item['name'] for item in platform.panel_items(scene)] == ['/botqraft', '/echo']


@pytest.mark.parametrize('scene', ['group', 'c2c'])
async def test_preference_still_works_without_a_separate_help_registration(echo_bot, platform, scene):
    await command(platform, scene, '/botqraft pref language set en_us', 'set-' + scene)
    assert echo_bot.runtime.preference_manager.preferences[USER_ID].language == 'en_us'
    payload = await command(platform, scene, '/botqraft pref', 'pref-' + scene)
    assert 'en_us' in payload['content']
    alias = await command(platform, scene, '/botqraft preference', 'alias-' + scene)
    assert alias['content'] == payload['content']
    assert (payload['msg_id'], payload['msg_seq']) == ('pref-' + scene, 1)


async def test_plugin_list_groups_states_in_one_recipient_language_reply(echo_bot, platform):
    runtime = echo_bot.runtime
    echo_bot.set_config({'permission.super_admins': [USER_ID]})
    Path('plugins/disabled_sample.py.disabled').write_text(
        "PLUGIN_METADATA = {'id': 'disabled_sample', 'version': '1.0.0'}\n", encoding='utf8')
    Path('plugins/unloaded_sample.py').write_text(
        "PLUGIN_METADATA = {'id': 'unloaded_sample', 'version': '1.0.0'}\n", encoding='utf8')
    directory = Path('plugins/unloaded_directory')
    directory.mkdir()
    (directory / 'botqraft.plugin.json').write_text(json.dumps({
        'id': 'unloaded_directory', 'version': '1.0.0', 'entrypoint': 'unloaded_directory',
    }), encoding='utf8')
    loaded = list(runtime.plugin_manager.get_all_plugins())
    expected_loaded = {f'- {plugin.get_metadata().name} ({plugin.get_identifier()})' for plugin in loaded}
    assert {'botqraft', 'python', 'echo'} <= {plugin.get_id() for plugin in loaded}
    translator = runtime.translation_manager

    def header(key, count, language):
        return clean_minecraft_color_code(translator.tr('mcdreforged.mcdr_command.list_plugin.' + key, count, language=language))

    for language in ('en_us', 'zh_cn'):
        for scene in ('group', 'c2c'):
            await command(platform, scene, '/botqraft pref language set ' + language, f'list-language-{language}-{scene}')
            message_id = f'plugin-list-{language}-{scene}'
            payload = await command(platform, scene, '/botqraft plugin list', message_id)
            lines = payload['content'].splitlines()
            assert lines[0] == header('info_loaded_plugin', len(loaded), language)
            disabled_index = lines.index(header('info_disabled_plugin', 1, language))
            unloaded_index = lines.index(header('info_not_loaded_plugin', 2, language))
            assert set(lines[1:disabled_index]) == expected_loaded
            assert lines[disabled_index + 1:unloaded_index] == ['- disabled_sample.py.disabled']
            assert set(lines[unloaded_index + 1:]) == {'- unloaded_sample.py', '- unloaded_directory'}
            assert (payload['msg_id'], payload['msg_seq']) == (message_id, 1)
            following = await command(platform, scene, '/echo after-list', f'after-plugin-list-{language}-{scene}')
            assert following['content'] == 'after-list'
    for plugin_id in ('disabled_sample', 'unloaded_sample', 'unloaded_directory'):
        assert runtime.plugin_manager.get_plugin_from_id(plugin_id) is None


OBSERVER = '''
from threading import Event
from botqraft.api.command import GreedyText, SimpleCommandBuilder
PLUGIN_METADATA = {'id': 'command_observer', 'version': '1.0.0'}
received = []
invoked = []
complete = Event()
def on_load(server, prev_module):
    builder = SimpleCommandBuilder()
    builder.command('/probe', lambda source: invoked.append(None))
    builder.command('/probe <text>', lambda source, context: invoked.append(context['text']))
    builder.arg('text', GreedyText)
    builder.register(server)
def on_message(server, message):
    received.append(message)
    complete.set()
'''


async def test_other_message_events_keep_leading_spaces_without_running_commands(bot_factory, platform):
    bot = await bot_factory(plugins={'command_observer': OBSERVER})
    observer = bot.runtime.plugin_manager.get_plugin_from_id('command_observer').entry_module_instance

    async def deliver(push, content, msg_id):
        observer.complete.clear()
        await push(content, msg_id=msg_id)
        # Commands run synchronously before message listeners, so `invoked` is final once on_message fires.
        assert await asyncio.to_thread(observer.complete.wait, 5), 'message callback did not complete'
        return observer.received[-1]

    original = '  /probe unchanged  text '
    for push in (platform.push_group, platform.push_c2c):
        event = await deliver(push, original, 'padded-' + push.__name__)
        assert event.message_data.content == original
        assert event.raw_payload['d']['content'] == original
        assert observer.invoked == [], 'a padded non-AT message unexpectedly ran a command'
    await deliver(platform.push_c2c, '/probe ran', 'unpadded-probe')
    assert observer.invoked == ['ran']


async def test_raw_gateway_logs_preserve_received_whitespace_and_obey_switch(echo_bot, platform):
    echo_bot.set_config({'debug.raw_response': True})
    reply = await command(platform, 'group', ' /echo raw-body  ', 'raw-enabled-message')
    assert reply['content'] == 'raw-body  '
    echo_bot.set_config({'debug.raw_response': False})
    await command(platform, 'group', ' /echo hidden-raw-body ', 'raw-disabled-message')
    await echo_bot.stop()
    logs = Path('logs/botqraft.log').read_text(encoding='utf8').splitlines()
    gateway_bodies = [json.loads(line.partition('[Gateway] ')[2]) for line in logs if 'Raw response [Gateway] ' in line]
    assert [payload['d']['content'] for payload in gateway_bodies
            if payload.get('t') == 'GROUP_AT_MESSAGE_CREATE'] == [' /echo raw-body  ']
    raw_lines = '\n'.join(line for line in logs if 'Raw response ' in line)
    assert 'raw-enabled-message' in raw_lines
    assert 'raw-disabled-message' not in raw_lines
