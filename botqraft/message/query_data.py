"""Response models of the user and group queries.

QQ may omit any field, so every field is optional; times stay the official RFC 3339 strings.
"""
from typing import List, Optional

from botqraft.message.user import MemberRole
from botqraft.utils.serializer import QQSerializable


class UserInfo(QQSerializable):
    """Profile and active-message switch of a user."""
    # Cross-application user ID, only present for bots bound to third-party applications.
    union_openid: Optional[str] = None
    username: Optional[str] = None
    avatar: Optional[str] = None
    # Whether the user accepts active messages from this bot.
    allow_proactive_msg: Optional[bool] = None


class GroupInfo(QQSerializable):
    """Basic information of a group."""
    group_openid: Optional[str] = None
    group_name: Optional[str] = None
    group_finger_memo: Optional[str] = None
    group_class_text: Optional[str] = None
    group_tags: Optional[List[str]] = None
    group_member_num: Optional[int] = None
    # Cross-application group ID, only present for bots bound to third-party applications.
    union_group_openid: Optional[str] = None
    owner_openid: Optional[str] = None
    owner_union_openid: Optional[str] = None


class BotPermissionItem(QQSerializable):
    """One administrator permission of the bot and whether the group owner granted it."""
    # remove_member, recall_others_message or at_all_members.
    permission: Optional[str] = None
    group_authorized: Optional[bool] = None


class GroupBotState(QQSerializable):
    """Role, permissions and message settings of this bot in a group."""
    # The bot's own member OpenID in the group.
    member_openid: Optional[str] = None
    joined_at: Optional[str] = None
    # Whether the group accepts active messages from this bot.
    allow_proactive_msg: Optional[bool] = None
    # all, only_mention or mention_and_context.
    recv_msg_setting: Optional[str] = None
    member_role: Optional[str] = None
    admin_permissions: Optional[List[BotPermissionItem]] = None
    _enum_fields = {'member_role': MemberRole}


class GroupAnnouncement(QQSerializable):
    """A group announcement or the group's instruction for new members."""
    content: Optional[str] = None
    publish_time: Optional[str] = None
    # Always False for the instruction.
    pinned: Optional[bool] = None
    publisher_openid: Optional[str] = None
    publisher_name: Optional[str] = None
    # Always 0 for the instruction.
    read_count: Optional[int] = None
    images: Optional[List[str]] = None
    # announcement or instruction.
    type: Optional[str] = None


class GroupAnnouncementPage(QQSerializable):
    """One page of group announcements, newest first; the first page starts with the instruction, if any."""
    announces: Optional[List[GroupAnnouncement]] = None
    # Cursor of the next page; empty when there are no more announcements.
    next_cursor: Optional[str] = None
