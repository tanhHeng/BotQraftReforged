"""Passive replies to group relationship events, through a real plugin and the fake platform."""
import time

import pytest

from botqraft.api.event import QQEvent
from harness import GROUP_OPENID

GREETER = '''
from botqraft.api.decorator import qq_event_listener

PLUGIN_METADATA = {'id': 'scope_greeter', 'version': '1.0.0'}

@qq_event_listener('GROUP_BOT_RECV_SCOPE_CHANGE')
def on_scope_change(server, event):
    server.reply_event(event, 'scope changed')
'''


async def test_scope_change_reply_is_associated_with_the_event(bot_factory, platform) -> None:
    await bot_factory(plugins={'scope_greeter': GREETER})
    event_id = await platform.push('GROUP_BOT_RECV_SCOPE_CHANGE', {
        'timestamp': int(time.time()), 'group_openid': GROUP_OPENID,
        'recv_msg_setting': 'all', 'previous_recv_msg_setting': 'only_mention'})
    # The platform only records sends that pass its rules, including the events that accept event_id.
    sent = await platform.next_sent()
    assert (sent.scene, sent.conversation) == ('group', GROUP_OPENID)
    assert sent.payload == {'msg_type': 0, 'content': 'scope changed', 'event_id': event_id}


async def test_other_event_types_are_refused(bot_factory, platform) -> None:
    bot = await bot_factory(plugins={'scope_greeter': GREETER})
    server = bot.runtime.plugin_manager.get_plugin_from_id('scope_greeter').server_interface
    event = QQEvent(bot.runtime, {'op': 0, 't': 'GROUP_DEL_ROBOT', 'id': 'removed-event',
                                  'd': {'timestamp': int(time.time()), 'group_openid': GROUP_OPENID}})
    with pytest.raises(TypeError, match='GROUP_ADD_ROBOT or GROUP_BOT_RECV_SCOPE_CHANGE'):
        server.reply_event(event, 'goodbye')
    assert platform.no_pending_sent()
