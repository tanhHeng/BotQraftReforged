"""Private replies to group messages use the author's C2C route and the group's passive limits.

https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_users_user_openid_messages.post.html
"""
import asyncio
from datetime import datetime, timedelta, timezone
import time

import pytest
from mcdreforged.preference.preference_manager import PreferenceItem

from botqraft.api.exception import PassiveReplyExpiredError, PlatformError
from botqraft.api.qtext import QImage
from harness import GROUP_OPENID, USER_ID, USER_OPENID, faults

OBSERVER = '''
import queue
PLUGIN_METADATA = {'id': 'private_observer', 'version': '1.0.0'}
sources = queue.Queue()
def on_message(server, event):
    sources.put(event.get_command_source())
'''


@pytest.fixture
async def receive(bot_factory):
    bot = await bot_factory(plugins={'private_observer': OBSERVER})
    sources = bot.runtime.plugin_manager.get_plugin_from_id('private_observer').entry_module_instance.sources

    async def receive_message(push, **fields):
        await push('hello', msg_id='incoming', **fields)
        return await asyncio.to_thread(sources.get, timeout=5)

    return receive_message


async def test_private_and_group_replies_share_the_original_sequence(receive, platform) -> None:
    source = await receive(platform.push_group_at)
    source.message_data.author.id = 'edited-author'
    await asyncio.wrap_future(source.reply('first', return_future=True))
    receipt = await asyncio.wrap_future(source.reply_private('second', suggestions=['more'], return_future=True))
    assert (receipt.scene, receipt.conversation) == ('c2c', USER_ID)
    with pytest.raises(ValueError, match='different conversation'):
        source.reply('cannot quote a private message here', refer_msg=receipt)
    await asyncio.wrap_future(source.reply('third', return_future=True))
    assert [(sent.scene, sent.conversation, sent.payload['msg_id'], sent.payload['msg_seq']) for sent in platform.sent] == [
        ('group', GROUP_OPENID, 'incoming', 1), ('c2c', USER_ID, 'incoming', 2), ('group', GROUP_OPENID, 'incoming', 3)]
    private = platform.sent[1].payload
    assert private['suggest_prompt'] == [{'text': 'more'}]
    assert 'message_reference' not in private


async def test_expired_group_message_cannot_be_answered_privately(receive, platform) -> None:
    timestamp = datetime.now(timezone.utc) - timedelta(minutes=61)
    source = await receive(platform.push_group, timestamp=timestamp.isoformat())
    with pytest.raises(PassiveReplyExpiredError):
        source.reply_private('late')
    assert platform.no_pending_sent()


async def test_private_reply_in_c2c_keeps_the_conversation_openid(receive, platform) -> None:
    source = await receive(platform.push_c2c)
    source.get_server().reply_private(source, 'hello')
    sent = await platform.next_sent()
    assert (sent.scene, sent.conversation) == ('c2c', USER_OPENID)
    assert sent.payload == {'msg_type': 0, 'content': 'hello', 'msg_id': 'incoming', 'msg_seq': 1}


async def test_private_image_is_uploaded_to_the_author(receive, platform) -> None:
    source = await receive(platform.push_group)
    image = QImage('https://example.com/image.png')
    await asyncio.wrap_future(source.reply_private(image, return_future=True))
    sent = await platform.next_sent()
    assert (sent.scene, sent.conversation, sent.payload['msg_type']) == ('c2c', USER_ID, 7)
    assert len(platform.calls_to('POST', f'/v2/users/{USER_ID}/files')) == 1


async def test_upload_outlasting_the_window_sends_nothing(receive, platform, monkeypatch) -> None:
    source = await receive(platform.push_group)

    async def slow_upload(*args):
        await asyncio.sleep(0.4)
        return {'file_info': 'too-late'}

    monkeypatch.setattr(source._runtime.api_client, 'upload_media_url', slow_upload)
    source.message_received._passive_deadline = time.monotonic() + 0.2
    with pytest.raises(PassiveReplyExpiredError):
        await asyncio.wrap_future(source.reply_private(QImage('https://example.com/image.png'), return_future=True))
    assert platform.no_pending_sent()


async def test_both_replies_use_the_preferred_language(receive, platform) -> None:
    source = await receive(platform.push_group)
    runtime = source._runtime
    key = 'botqraft.permission.unknown_user'
    contents = []
    for language in ('en_us', 'zh_cn'):
        runtime.preference_manager.set_preference(source, PreferenceItem(language=language))
        for reply in (source.reply, source.reply_private):
            await asyncio.wrap_future(reply(source.get_server().rtr(key), return_future=True))
            contents.append((await platform.next_sent()).payload['content'])
    english, chinese = (runtime.translation_manager.tr(key, language=language) for language in ('en_us', 'zh_cn'))
    assert english != chinese
    assert contents == [english, english, chinese, chinese]


async def test_missing_friendship_is_reported_on_the_future(receive, platform) -> None:
    source = await receive(platform.push_group)
    platform.fail('POST', f'/v2/users/{USER_ID}/messages', faults.reject(40054004))
    future = source.reply_private('hello', return_future=True)
    with pytest.raises(PlatformError) as error:
        await asyncio.wrap_future(future)
    assert error.value.err_code == 40054004
