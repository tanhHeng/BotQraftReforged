"""Manual dispatch is for custom plugin events, not QQ or lifecycle events."""
import pytest

from botqraft.api.event import LiteralEvent
from botqraft.api.exception import UnsupportedOperationError


OBSERVER = '''
PLUGIN_METADATA = {'id': 'custom_observer', 'version': '1.0.0'}
received = []
def on_load(server, prev_module):
    server.register_event_listener('example.changed', lambda server, value: received.append(value))
'''


async def test_manual_dispatch_reserves_platform_ids_in_any_case(bot_factory, subtests) -> None:
    bot = await bot_factory(plugins={'custom_observer': OBSERVER})
    plugin = bot.runtime.plugin_manager.get_plugin_from_id('custom_observer')
    server = plugin.server_interface
    for name in (
        'GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE', 'C2C_MESSAGE_CREATE', 'INTERACTION_CREATE',
        'GROUP_ADD_ROBOT', 'GROUP_DEL_ROBOT', 'FRIEND_ADD', 'FRIEND_DEL', 'GROUP_MSG_REJECT',
        'GROUP_MSG_RECEIVE', 'C2C_MSG_REJECT', 'C2C_MSG_RECEIVE', 'READY', 'RESUMED',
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
