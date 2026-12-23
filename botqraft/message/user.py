from typing_extensions import Self
from typing import NamedTuple, Optional
from urllib.parse import quote

from botqraft.utils.serializer import QQSerializable, QQStrEnum


class Scene(QQStrEnum):
    """Supported QQ message conversation scenes."""
    GROUP = 'group'
    C2C = 'c2c'


class Route(NamedTuple):
    """A validated QQ conversation; compares equal to the plain ``(scene, conversation)`` tuple."""
    scene: str
    conversation: str

    @classmethod
    def of(cls, scene: Scene | str | None, conversation: str | None, field: str) -> Self:
        """Validate a conversation route; every send, delete and passive check uses this form.
        
        :param scene: Group or c2c scene.
        :param conversation: Conversation OpenID; whitespace-only values are rejected.
        :param field: Name of the OpenID field, used in the error message.
        :return: The canonical route with a plain string scene.
        :raises ValueError: The scene is unsupported or the OpenID is empty.
        """
        if scene not in (Scene.GROUP, Scene.C2C):
            raise ValueError('Only group and c2c are supported')
        if not isinstance(conversation, str) or not conversation.strip():
            raise ValueError(f'{field} must be a non-empty string')
        return cls(Scene(scene).value, conversation)

    @property
    def path(self: Self) -> str:
        """Open API path of this conversation, with the OpenID URL-encoded."""
        kind = 'groups' if self.scene == Scene.GROUP else 'users'
        return f'/v2/{kind}/{quote(self.conversation, safe="")}'


class MemberRole(QQStrEnum):
    """Official member role codes."""
    MEMBER = 'member'
    ADMIN = 'admin'
    OWNER = 'owner'


class User(QQSerializable):
    """Serializable user facts and routing identifiers for a QQ conversation."""
    id: Optional[str] = None
    username: Optional[str] = None
    # Avatar URL supplied by message events; absent on mentioned users.
    avatar: Optional[str] = None
    bot: Optional[bool] = None
    union_openid: Optional[str] = None
    union_user_account: Optional[str] = None
    user_openid: Optional[str] = None
    member_openid: Optional[str] = None
    member_role: Optional[str] = None
    # Nickname inside the group, absent in C2C conversations.
    member_nickname: Optional[str] = None
    scene: Optional[str] = None
    group_openid: Optional[str] = None
    _enum_fields = {'member_role': MemberRole, 'scene': Scene}

    def require_identity(self: Self) -> str:
        """Require a real, non-empty official user identity.
        
        :return: The official user ID; an invalid or absent ID raises ValueError.
        """
        if not isinstance(self.id, str) or not self.id:
            raise ValueError('User requires a real, non-empty official id')
        return self.id

    def route(self: Self) -> Route:
        """Resolve the supported conversation route from the stored scene and OpenIDs.
        
        :return: The group or c2c route; incomplete routing facts raise ValueError.
        """
        scene = self.scene
        if scene is None and isinstance(self.user_openid, str) and self.user_openid:
            scene = Scene.C2C
        if scene == Scene.GROUP:
            conversation = self.group_openid
        elif scene == Scene.C2C:
            conversation = self.user_openid
        else:
            raise ValueError('User has no supported QQ conversation scene')
        # Stored and received users have always accepted any non-empty ID; send targets also reject whitespace via Route.of.
        if not isinstance(conversation, str) or not conversation:
            raise ValueError('User is missing its conversation OpenID')
        return Route(Scene(scene).value, conversation)


class MentionedUser(User):
    """Mentioned user facts, including whether the mention targets this bot."""
    is_you: Optional[bool] = None


class Group(QQSerializable):
    """A group target identified by its official conversation OpenID."""
    group_openid: Optional[str] = None

    def __init__(self: Self, group_openid: str | None = None) -> None:
        """Create a group target using its conversation OpenID.
        
        :param group_openid: The optional official group OpenID; route requires it to be non-empty.
        """
        super().__init__(group_openid=group_openid)

    def route(self: Self) -> Route:
        """Require a usable official group conversation route.
        
        :return: The group route.
        """
        return Route.of(Scene.GROUP, self.group_openid, 'group_openid')


class C2C(QQSerializable):
    """A C2C (private chat) target identified by its official conversation OpenID."""
    user_openid: Optional[str] = None

    def __init__(self: Self, user_openid: str | None = None) -> None:
        """Create a C2C target using its conversation OpenID.
        
        :param user_openid: The optional official C2C user OpenID; route requires it to be non-empty.
        """
        super().__init__(user_openid=user_openid)

    def route(self: Self) -> Route:
        """Require a usable official C2C conversation route.
        
        :return: The c2c route.
        """
        return Route.of(Scene.C2C, self.user_openid, 'user_openid')
