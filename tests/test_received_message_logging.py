"""Received-message logging uses original facts and obeys the live configuration.

Events go through the fake gateway into a running bot; the log lines checked are the ones the
bot actually printed.
"""
import asyncio
import re

import pytest

from botqraft.config import ConfigManager
from botqraft.runtime import Runtime

OBSERVER = '''
import queue
PLUGIN_METADATA = {'id': 'log_observer', 'version': '1.0.0'}
events = queue.Queue()
def on_qq_event(server, event):
    events.put(event)
'''

_MESSAGE_LINE = re.compile(r'^INFO \[(C2C|Group):')


def message_lines(lines):
    return [line for line in lines if _MESSAGE_LINE.match(line)]


class Receiver:
    def __init__(self, bot, platform):
        self.bot = bot
        self.platform = platform
        self.events = bot.runtime.plugin_manager.get_plugin_from_id('log_observer').entry_module_instance.events

    async def receive(self, event_type, **fields):
        """Deliver one event and return it with the message log lines it produced."""
        data = {'id': 'original-message', 'author': {'id': 'official-user', 'user_openid': 'route-only'},
                'content': 'hello', **fields}
        before = len(self.bot.log_lines)
        envelope = await self.platform.push(event_type, data)
        # Logging happens before listener dispatch, so the line exists once the observer has the event.
        while True:
            event = await asyncio.to_thread(self.events.get, timeout=5)
            if event.event_id == envelope:
                return event, message_lines(self.bot.log_lines[before:])


@pytest.fixture
async def receiver(bot_factory, platform):
    return Receiver(await bot_factory(plugins={'log_observer': OBSERVER}), platform)


async def test_scene_and_official_identity_format(receiver, subtests):
    for event_type, scene, route in (('C2C_MESSAGE_CREATE', 'C2C', 'route-'), ('GROUP_MESSAGE_CREATE', 'Group', 'group-'),
                                     ('GROUP_AT_MESSAGE_CREATE', 'Group', 'group-')):
        with subtests.test(event_type=event_type):
            _, lines = await receiver.receive(event_type, group_openid='group-conversation')
            assert lines == [f'INFO [{scene}:{route}] [User:offici] hello']


async def test_rich_body_parts_are_not_lost(receiver):
    _, lines = await receiver.receive('C2C_MESSAGE_CREATE', content='plain', markdown={'content': '**bold**'},
                                      attachments=[{'filename': 'photo.jpg', 'content_type': 'image/jpeg'}],
                                      ark_data={'prompt': 'card'}, msg_elements=[{'content': 'quoted text'}])
    assert lines == ['INFO [C2C:route-] [User:offici] plain|**bold**|[attachments] [{"filename":"photo.jpg",'
                     '"content_type":"image/jpeg"}]|[ark_data] {"prompt":"card"}|[msg_elements] [{"content":"quoted text"}]']


async def test_configuration_changes_disable_and_reenable_message_logging(receiver):
    receiver.bot.set_config({'log_received_messages': False})
    _, hidden = await receiver.receive('C2C_MESSAGE_CREATE', content='hidden-body')
    receiver.bot.set_config({'log_received_messages': True})
    _, visible = await receiver.receive('C2C_MESSAGE_CREATE', content='visible-body')
    assert hidden == []
    assert visible == ['INFO [C2C:route-] [User:offici] visible-body']


async def test_control_characters_cannot_forge_log_lines(receiver):
    _, lines = await receiver.receive('C2C_MESSAGE_CREATE', id='message\nforged', author={'id': 'user\rforged'},
                                      content='first\nsecond\t\x1b[31m')
    assert lines == ['INFO [C2C:-] [User:user\\rf] first\\nsecond\\t\\x1b[31m']


async def test_known_credentials_are_redacted_from_body(receiver):
    receiver.bot.runtime.logger.secret_filter.add('sensitive-value')
    _, lines = await receiver.receive('C2C_MESSAGE_CREATE', content='sensitive-value access_token=other-sensitive-value')
    assert lines == ['INFO [C2C:route-] [User:offici] <redacted> access_token=<redacted>']


async def test_control_events_are_not_logged_as_messages(receiver):
    # The observer seeing READY proves startup's READY has been through the dispatcher.
    ready = await asyncio.to_thread(receiver.events.get, timeout=5)
    assert ready.event_type == 'READY'
    assert message_lines(receiver.bot.log_lines) == []
    _, lines = await receiver.receive('FRIEND_ADD', openid='friend-route', timestamp=1784570523)
    assert lines == []


async def test_missing_identity_is_not_invented_from_route(receiver):
    _, lines = await receiver.receive('C2C_MESSAGE_CREATE', author={'user_openid': 'route-only'}, content='')
    assert lines == ['INFO [C2C:route-] [User:-] [empty]']


async def test_user_identity_shortening_boundaries(receiver, subtests):
    for identity, displayed in (('A1B2C3D4E5F6', 'A1B2C3'), ('123456', '123456'), ('abc', 'abc'), ('', '-'), (None, '-')):
        with subtests.test(identity=identity):
            _, lines = await receiver.receive('C2C_MESSAGE_CREATE', author={'id': identity})
            assert lines == [f'INFO [C2C:-] [User:{displayed}] hello']


async def test_only_group_at_content_drops_leading_ascii_spaces(receiver, subtests):
    original = '   hello  world '
    for event_type, expected in (('GROUP_AT_MESSAGE_CREATE', 'hello  world '), ('GROUP_MESSAGE_CREATE', original),
                                 ('C2C_MESSAGE_CREATE', original)):
        with subtests.test(event_type=event_type):
            event, lines = await receiver.receive(event_type, content=original, msg_elements=[{'content': ' quoted '}])
            assert event.message_data.content == expected
            assert event.raw_payload['d']['content'] == original
            assert event.data['content'] == original
            assert event.message_data.msg_elements[0].content == ' quoted '
            assert len(lines) == 1
            assert lines[0].endswith(f'[User:offici] {expected}|[msg_elements] [{{"content":" quoted "}}]')


async def test_group_at_does_not_strip_nonspace_whitespace_or_missing_content(receiver, subtests):
    for content, expected in ((' \ttext ', '\ttext '), (' \ntext ', '\ntext '), (' \u3000text ', '\u3000text '),
                              ('   ', ''), ('', ''), (None, None)):
        with subtests.test(content=content):
            event, _ = await receiver.receive('GROUP_AT_MESSAGE_CREATE', content=content)
            assert event.message_data.content == expected
            assert event.raw_payload['d']['content'] == content


@pytest.mark.parametrize('value', ['false', 0, None])
def test_invalid_log_switch_is_rejected(value):
    manager = ConfigManager(Runtime().logger, 'unused-logging-config.yml')
    with pytest.raises(ValueError):
        manager.validate({'log_received_messages': value})
