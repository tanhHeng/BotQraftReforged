# 查询结果

[查询用户和群](server-interface.md#查询用户和群)的方法返回这一页的类型。字段的共同规则见[数据模型的共同规则](message.md#数据模型的共同规则)。时间都是平台给出的 RFC 3339 字符串，例如 `2025-06-15T14:30:00+08:00`。

```python
from botqraft.api.types import GroupAnnouncementPage, GroupBotState, GroupInfo, UserInfo
```

完整例子和查询限制见[查询用户和群信息](../plugin-dev/queries.md)。

## UserInfo

用户资料。

| 字段                  | 类型   | 内容                                                     |
| --------------------- | ------ | -------------------------------------------------------- |
| `union_openid`        | `str`  | 跨应用的用户统一标识，仅在机器人绑定了第三方应用时有效。 |
| `username`            | `str`  | 用户名。                                                 |
| `avatar`              | `str`  | 头像地址。                                               |
| `allow_proactive_msg` | `bool` | 用户是否接收本机器人的主动消息。                         |

## GroupInfo

群资料。

| 字段                 | 类型        | 内容                                                   |
| -------------------- | ----------- | ------------------------------------------------------ |
| `group_openid`       | `str`       | 群 OpenID。                                            |
| `group_name`         | `str`       | 群名称。                                               |
| `group_finger_memo`  | `str`       | 群简介。                                               |
| `group_class_text`   | `str`       | 群分类。                                               |
| `group_tags`         | `list[str]` | 群标签。                                               |
| `group_member_num`   | `int`       | 群成员人数。                                           |
| `union_group_openid` | `str`       | 跨应用的群统一标识，仅在机器人绑定了第三方应用时有效。 |
| `owner_openid`       | `str`       | 群主的 OpenID。                                        |
| `owner_union_openid` | `str`       | 群主的跨应用统一标识。                                 |

## GroupBotState

本机器人在群里的状态。

| 字段                  | 类型                      | 内容                                                             |
| --------------------- | ------------------------- | ---------------------------------------------------------------- |
| `member_openid`       | `str`                     | 机器人自己在群里的 OpenID。                                      |
| `joined_at`           | `str`                     | 入群时间。                                                       |
| `allow_proactive_msg` | `bool`                    | 群是否接收本机器人的主动消息。                                   |
| `recv_msg_setting`    | `str`                     | 接收哪些群消息：`all`、`only_mention` 或 `mention_and_context`。 |
| `member_role`         | `MemberRole`              | 机器人的群角色，见 [`MemberRole`](message.md#memberrole)。       |
| `admin_permissions`   | `list[BotPermissionItem]` | 机器人的管理员权限。                                             |

## BotPermissionItem

机器人的一项管理员权限。

| 字段               | 类型   | 内容                                                                                                    |
| ------------------ | ------ | ------------------------------------------------------------------------------------------------------- |
| `permission`       | `str`  | `remove_member`（移除成员）、`recall_others_message`（撤回他人消息）或 `at_all_members`（@ 全体成员）。 |
| `group_authorized` | `bool` | 群主是否授权了这一项。                                                                                  |

## GroupAnnouncementPage

一页群公告。

| 字段          | 类型                      | 内容                                                   |
| ------------- | ------------------------- | ------------------------------------------------------ |
| `announces`   | `list[GroupAnnouncement]` | 公告，新的在前。群有入群须知时，它排在第一页的最前面。 |
| `next_cursor` | `str`                     | 下一页的游标，空字符串表示没有下一页。                 |

## GroupAnnouncement

一条群公告或入群须知。

| 字段               | 类型        | 内容                                                 |
| ------------------ | ----------- | ---------------------------------------------------- |
| `content`          | `str`       | 正文。                                               |
| `publish_time`     | `str`       | 发布时间。                                           |
| `pinned`           | `bool`      | 是否置顶，入群须知总是 `False`。                     |
| `publisher_openid` | `str`       | 发布人的 OpenID。                                    |
| `publisher_name`   | `str`       | 发布人昵称。                                         |
| `read_count`       | `int`       | 已读人数，入群须知总是 `0`。                         |
| `images`           | `list[str]` | 图片地址。                                           |
| `type`             | `str`       | `announcement`（公告）或 `instruction`（入群须知）。 |
