"""Manual dispatch is for custom plugin events, not QQ or lifecycle events; registered QQ events are recognized."""
import asyncio

import pytest

from botqraft.api.event import LiteralEvent
from botqraft.api.exception import UnsupportedOperationError


OBSERVER = '''
PLUGIN_METADATA = {'id': 'custom_observer', 'version': '1.0.0'}
received = []
def on_load(server, prev_module):
    server.register_event_listener('example.changed', lambda server, value: received.append(value))
'''

QQ_OBSERVER = '''
import queue
PLUGIN_METADATA = {'id': 'qq_observer', 'version': '1.0.0'}
received = queue.Queue()
def on_qq_event(server, event):
    received.put(event.event_type)
'''


async def test_manual_dispatch_reserves_platform_ids_in_any_case(bot_factory, subtests) -> None:
    bot = await bot_factory(plugins={'custom_observer': OBSERVER})
    plugin = bot.runtime.plugin_manager.get_plugin_from_id('custom_observer')
    server = plugin.server_interface
    for name in (
        'GROUP_BOT_PROACTIVE_MSG_CHANGE', 'GROUP_BOT_PERMISSION_CHANGE', 'GROUP_MEMBER_ROLE_CHANGE', 'SUBSCRIBE_MESSAGE_STATUS',
        'GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE', 'C2C_MESSAGE_CREATE', 'INTERACTION_CREATE',
        'GROUP_ADD_ROBOT', 'GROUP_DEL_ROBOT', 'FRIEND_ADD', 'FRIEND_DEL', 'GROUP_BOT_RECV_SCOPE_CHANGE',
        'C2C_MSG_REJECT', 'C2C_MSG_RECEIVE', 'READY', 'RESUMED',
        'mcdr.plugin_loaded', 'botqraft.custom',
    ):
        for event_id in (name.upper(), name.lower(), name.title()):
            for event in (event_id, LiteralEvent(event_id)):
                with subtests.test(event=event), pytest.raises(UnsupportedOperationError, match='Cannot manually dispatch built-in events'):
                    server.dispatch_event(event, on_executor_thread=False)
    with pytest.raises(UnsupportedOperationError):
        server.dispatch_event('EXAMPLE.CHANGED')

    for event_id in ('example.changed', 'Example.Changed'):
        for event in (event_id, LiteralEvent(event_id)):
            server.dispatch_event(event, (event_id,), on_executor_thread=False)
    assert plugin.entry_module_instance.received == ['example.changed', 'example.changed', 'Example.Changed', 'Example.Changed']


async def test_only_unregistered_qq_events_log_an_unknown_type_warning(bot_factory, platform) -> None:
    bot = await bot_factory(plugins={'qq_observer': QQ_OBSERVER})
    received = bot.runtime.plugin_manager.get_plugin_from_id('qq_observer').entry_module_instance.received
    for event_type in ('GROUP_BOT_PROACTIVE_MSG_CHANGE', 'GROUP_BOT_PERMISSION_CHANGE', 'GROUP_MEMBER_ROLE_CHANGE',
                       'SUBSCRIBE_MESSAGE_STATUS', 'EXAMPLE_UNKNOWN_EVENT'):
        await platform.push(event_type, {})
    # Events are parsed in order, so the last one arriving means every warning has been logged.
    while await asyncio.to_thread(received.get, timeout=5) != 'EXAMPLE_UNKNOWN_EVENT':
        pass
    warnings = [line for line in bot.log_lines if 'Unknown QQ event type' in line]
    assert len(warnings) == 1 and 'EXAMPLE_UNKNOWN_EVENT' in warnings[0]


async def test_listener_decorator_validates_during_import(bot_factory) -> None:
    source = '''
from botqraft.api.decorator import event_listener
from botqraft.api.event import LiteralEvent

PLUGIN_METADATA = {'id': 'invalid_listener', 'version': '1.0.0'}
errors = []
for event in (None, '', LiteralEvent('')):
    try:
        @event_listener(event)
        def invalid(server):
            pass
    except TypeError as error:
        errors.append(str(error))
'''
    bot = await bot_factory(plugins={'invalid_listener': source})
    plugin = bot.runtime.plugin_manager.get_plugin_from_id('invalid_listener')
    assert plugin.entry_module_instance.errors == [
        'An event parameter is required',
        'event must be PluginEvent or non-empty str',
        'event must be PluginEvent or non-empty str',
    ]


async def test_deferred_listeners_follow_defaults_and_dispatch_by_priority(bot_factory) -> None:
    source = '''
from botqraft.api.decorator import event_listener, qq_event_listener
from botqraft.api.event import LiteralEvent

PLUGIN_METADATA = {'id': 'ordered_listener', 'version': '1.0.0'}
received = []

@event_listener('McDr.Plugin_Loaded')
def loaded(server, previous):
    received.append('decorated load')

@qq_event_listener(LiteralEvent('Example.Changed'))
def first(server):
    received.append('first')

@event_listener('example.changed', priority=10)
def early(server):
    received.append('early')

def on_load(server, previous):
    received.append('default load')
    server.register_event_listener('EXAMPLE.CHANGED', lambda server: received.append('second'))
'''
    bot = await bot_factory(plugins={'ordered_listener': source})
    plugin = bot.runtime.plugin_manager.get_plugin_from_id('ordered_listener')
    plugin.server_interface.dispatch_event('example.changed', on_executor_thread=False)
    assert plugin.entry_module_instance.received == ['default load', 'decorated load', 'early', 'first', 'second']
