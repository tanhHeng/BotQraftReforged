"""Every event example in the official docs reaches plugins intact.

Fixtures come from tests/tools/extract_event_fixtures.py; a new official event needs only a
re-extraction, not a new test.
"""
import asyncio
import json
import queue
from pathlib import Path

from botqraft.api.event import QQEvent, QQInteraction, QQMessageReceived

FIXTURES = sorted((Path(__file__).parent / 'fixtures' / 'qq' / 'events').glob('*.json'))
SAMPLES = [(fixture['event'], example) for fixture in (json.loads(path.read_text(encoding='utf8')) for path in FIXTURES)
           for example in fixture['examples']]

# Events the framework models for plugins; every other event arrives as a plain QQEvent.
MODELED = {'GROUP_AT_MESSAGE_CREATE': QQMessageReceived, 'GROUP_MESSAGE_CREATE': QQMessageReceived,
           'C2C_MESSAGE_CREATE': QQMessageReceived, 'INTERACTION_CREATE': QQInteraction}

# Pushed after the last sample, so a trailing duplicate delivery shows up as an out-of-order event.
SENTINEL = ('FRIEND_DEL', {'openid': 'sentinel-user', 'timestamp': 1784570523})

OBSERVER = '''
import queue
PLUGIN_METADATA = {{'id': 'event_observer', 'version': '1.0.0'}}
every = queue.Queue()
specific = queue.Queue()
def on_qq_event(server, event):
    every.put((None, event))
def listener(event_id):
    return lambda server, event: specific.put((event_id, event))
def on_load(server, prev_module):
    for event_id in {event_ids!r}:
        server.register_event_listener(event_id, listener(event_id))
'''


async def _take(source: queue.Queue, envelope_id: str):
    # READY reaches on_qq_event during startup; anything else out of order is a real duplicate or loss.
    while True:
        listener_id, event = await asyncio.to_thread(source.get, timeout=5)
        if event.event_type != 'READY':
            assert event.event_id == envelope_id
            return listener_id, event


def _assert_model(event_type: str, data: dict, event: QQEvent) -> None:
    assert type(event) is MODELED.get(event_type, QQEvent)
    assert not event.model_parse_failed, event.parse_error
    if isinstance(event, QQMessageReceived):
        model = event.message_data
        assert (model.id, model.author.id, model.timestamp) == (data['id'], data['author']['id'], data['timestamp'])
        assert model.group_openid == data.get('group_openid')
        assert model.message_type == data.get('message_type')
    elif isinstance(event, QQInteraction):
        assert (event.interaction_data.id, event.interaction_data.type) == (data['id'], data['type'])


async def test_documented_examples_reach_generic_and_specific_listeners(bot_factory, platform, subtests):
    assert SAMPLES, 'no fixtures; run tests/tools/extract_event_fixtures.py'
    event_ids = sorted({event.lower() for event, _ in SAMPLES})
    bot = await bot_factory(plugins={'event_observer': OBSERVER.format(event_ids=event_ids)})
    observer = bot.runtime.plugin_manager.get_plugin_from_id('event_observer').entry_module_instance
    for event_type, example in SAMPLES:
        with subtests.test(event=event_type, example=example['label']):
            envelope_id = await platform.push(event_type, example['data'])
            _, every = await _take(observer.every, envelope_id)
            listener_id, specific = await _take(observer.specific, envelope_id)
            assert listener_id == event_type.lower()
            for delivered in (every, specific):
                assert delivered.event_type == event_type
                assert delivered.raw_payload['d'] == example['data']
                _assert_model(event_type, example['data'], delivered)
    envelope_id = await platform.push(*SENTINEL)
    await _take(observer.every, envelope_id)
    await _take(observer.specific, envelope_id)
    assert not any('Failed to parse QQ event' in line or 'Traceback' in line for line in bot.log_lines)
