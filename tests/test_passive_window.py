"""Group passive replies follow the platform's 60-minute window, counted from the platform timestamp.

https://bot.q.qq.com/wiki/develop/api-v2/server-inter/message/overview.html
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from botqraft.api.exception import PassiveReplyExpiredError

OBSERVER = '''
import queue
PLUGIN_METADATA = {'id': 'message_observer', 'version': '1.0.0'}
received = queue.Queue()
def on_message(server, event):
    received.put(event)
'''


@pytest.fixture
async def receive_aged(bot_factory, platform):
    """Deliver a group message whose platform timestamp is ``minutes`` old and return its command source."""
    bot = await bot_factory(plugins={'message_observer': OBSERVER})
    received = bot.runtime.plugin_manager.get_plugin_from_id('message_observer').entry_module_instance.received

    async def receive(minutes: int):
        timestamp = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        await platform.push_group('hello', msg_id='aged-message', timestamp=timestamp.isoformat())
        event = await asyncio.to_thread(received.get, timeout=5)
        return event.get_command_source()

    return receive


async def test_group_message_just_inside_the_window_accepts_a_reply(receive_aged, platform) -> None:
    source = await receive_aged(59)
    await asyncio.wrap_future(source.reply('still here', return_future=True))
    sent = await platform.next_sent()
    assert (sent.payload['msg_id'], sent.payload['content']) == ('aged-message', 'still here')


async def test_group_message_older_than_the_window_is_refused_at_submission(receive_aged, platform) -> None:
    source = await receive_aged(61)
    with pytest.raises(PassiveReplyExpiredError):
        source.reply('too late')
    assert platform.no_pending_sent()
