from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from typing_extensions import Self

if TYPE_CHECKING:
    from botqraft.runtime import Runtime
import copy

from botqraft.event.qq_event import QQEvent
from botqraft.event.qq_interaction import QQInteraction, QQInteractionData
from botqraft.event.dev_group_message_prefix import normalize_group_message_content
from botqraft.message.message_data import QQMessageReceivedData
from botqraft.message.message_received import QQMessageReceived


QQ_EVENT_KINDS = MappingProxyType({
    'GROUP_AT_MESSAGE_CREATE': 'message',
    'GROUP_MESSAGE_CREATE': 'message',
    'C2C_MESSAGE_CREATE': 'message',
    'INTERACTION_CREATE': 'interaction',
    'GROUP_ADD_ROBOT': 'generic',
    'GROUP_DEL_ROBOT': 'generic',
    'FRIEND_ADD': 'generic',
    'FRIEND_DEL': 'generic',
    'GROUP_BOT_RECV_SCOPE_CHANGE': 'generic',
    'C2C_MSG_REJECT': 'generic',
    'C2C_MSG_RECEIVE': 'generic',
    'GROUP_BOT_PROACTIVE_MSG_CHANGE': 'generic',
    'GROUP_BOT_PERMISSION_CHANGE': 'generic',
    'GROUP_MEMBER_ROLE_CHANGE': 'generic',
    'SUBSCRIBE_MESSAGE_STATUS': 'generic',
    'READY': 'generic',
    'RESUMED': 'generic',
})


class EventParser:
    """Parse known QQ dispatch models while retaining malformed and unknown envelopes."""
    MESSAGE_EVENTS = frozenset(name for name, kind in QQ_EVENT_KINDS.items() if kind == 'message')

    def __init__(self: Self, runtime: "Runtime") -> None:
        """Create a platform dispatch parser associated with a runtime.
        
        :param runtime: Runtime used by parsed events and parser diagnostics.
        """
        self._runtime = runtime

    def parse(self: Self, payload: dict[str, Any]) -> QQEvent:
        """Parse a platform dispatch envelope, preserving raw events when model parsing fails.
        
        :param payload: Platform JSON envelope containing the event type and dispatch data.
        :return: A received message, interaction, or generic event. Model failures yield a generic event with parse_error and model_parse_failed set.
        """
        if not isinstance(payload, dict):
            raise TypeError('QQ dispatch payload must be a dict')
        event_type = payload.get('t')
        try:
            kind = QQ_EVENT_KINDS.get(event_type)
            if kind == 'message':
                model = QQMessageReceivedData.deserialize(copy.deepcopy(payload.get('d')))
                if event_type == 'GROUP_AT_MESSAGE_CREATE' and isinstance(model.content, str):
                    model.content = model.content.lstrip(' ')
                elif event_type == 'GROUP_MESSAGE_CREATE':
                    model.content = normalize_group_message_content(model.content, model.mentions)
                return QQMessageReceived(self._runtime, payload, model)
            if kind == 'interaction':
                model = QQInteractionData.deserialize(copy.deepcopy(payload.get('d')))
                return QQInteraction(self._runtime, payload, model)
        except (TypeError, ValueError, KeyError) as error:
            event = QQEvent(self._runtime, payload)
            event.model_parse_failed = True
            event.parse_error = error
            self._runtime.logger.warning('Failed to parse QQ event %r: %s', event_type, error, exc_info=True)
            return event
        event = QQEvent(self._runtime, payload)
        if kind is None:
            self._runtime.logger.warning('Unknown QQ event type: %r', event_type)
        return event
