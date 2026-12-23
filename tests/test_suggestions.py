"""C2C suggestions are validated before submission even when the destination is a group."""
import asyncio

import pytest

from botqraft.api.qtext import QImage, QMarkdown
from harness import GROUP_OPENID, USER_OPENID

OBSERVER = '''
import queue
PLUGIN_METADATA = {'id': 'suggestion_observer', 'version': '1.0.0'}
sources = queue.Queue()
def on_message(server, event):
    sources.put(event.get_command_source())
'''


@pytest.fixture(params=['c2c', 'group'])
async def source(request, bot_factory, platform):
    bot = await bot_factory(plugins={'suggestion_observer': OBSERVER})
    sources = bot.runtime.plugin_manager.get_plugin_from_id('suggestion_observer').entry_module_instance.sources
    push = platform.push_c2c if request.param == 'c2c' else platform.push_group
    await push('hello', msg_id='question')
    return await asyncio.to_thread(sources.get, timeout=5)


async def test_reply_and_active_send_snapshot_prompts_only_in_c2c(source, platform) -> None:
    suggestions = ['today', 'tomorrow', 'next week']
    future = source.reply('Choose a day', suggestions=suggestions, return_future=True)
    suggestions.clear()
    await asyncio.wrap_future(future)
    reply = await platform.next_sent()
    assert (reply.payload['content'], reply.payload['msg_id']) == ('Choose a day', 'question')

    server = source.get_server()
    await asyncio.wrap_future(server.send(source.target, QMarkdown('**More**'), suggestions=('next',), return_future=True))
    active = await platform.next_sent()
    assert active.payload['msg_type'] == 2
    assert 'msg_id' not in active.payload
    if source.scene == 'c2c':
        assert reply.conversation == active.conversation == USER_OPENID
        assert reply.payload['suggest_prompt'] == [{'text': 'today'}, {'text': 'tomorrow'}, {'text': 'next week'}]
        assert active.payload['suggest_prompt'] == [{'text': 'next'}]
    else:
        assert reply.conversation == active.conversation == GROUP_OPENID
        assert 'suggest_prompt' not in reply.payload
        assert 'suggest_prompt' not in active.payload


async def test_invalid_suggestions_do_not_consume_a_reply_sequence(source, platform) -> None:
    server = source.get_server()
    image = QImage('https://example.com/a.png')
    for message, suggestions, error in [
        ('text', 'one', TypeError), ('text', ['one', 2], TypeError),
        ('text', ['one'] * 4, ValueError), ('text', [''], ValueError),
        ('text', [' \t'], ValueError), (image, ['one'], ValueError),
    ]:
        with pytest.raises(error):
            server.reply(source, message, suggestions=suggestions)
        with pytest.raises(error):
            server.send(source.target, message, suggestions=suggestions)

    await asyncio.wrap_future(source.reply(image, suggestions=[], return_future=True))
    sent = await platform.next_sent()
    assert (sent.payload['msg_type'], sent.payload['msg_seq']) == (7, 1)
    assert 'suggest_prompt' not in sent.payload
