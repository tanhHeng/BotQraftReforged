# 查询用户和群信息

> **场景**：我想给用户推送每日提醒，但有些人关掉了主动消息。发送之前，能不能先查一下他还愿不愿意收？

读完这一页，你能查询用户是否接收主动消息，以及群资料、机器人在群里的状态和群公告。

## 查询一次用户信息

把下面的代码保存为单文件插件，加载后在 C2C 私聊里发送 `/push-status`：

```python
import asyncio

from botqraft.api.event import QQMessageReceived
from botqraft.api.exception import NetworkError
from botqraft.api.types import QQPluginServerInterface

PLUGIN_METADATA = {'id': 'push_status', 'version': '1.0.0'}

async def on_c2c_message(server: QQPluginServerInterface, event: QQMessageReceived):
    if event.message_data.content != '/push-status':
        return
    source = event.get_command_source()
    try:
        # In a C2C chat, source.target is the C2C target of the sender.
        info = await asyncio.wrap_future(server.get_user_info(source.target))
    except NetworkError as error:
        # 40184001: the user is not a friend of the bot, so a reply would be rejected too.
        if error.err_code == 40184001:
            server.logger.info('The user is not a friend of the bot')
        else:
            source.reply('查询失败，请稍后再试')
        return
    if info.allow_proactive_msg is None:
        source.reply('QQ 没有返回这项设置')
    elif info.allow_proactive_msg:
        source.reply('你开启了主动消息，可以收到提醒')
    else:
        source.reply('你还没有开启主动消息')
```

查询方法总是返回 `concurrent.futures.Future`，不需要传 `return_future`。在异步回调或协程里，用 `await asyncio.wrap_future(future)` 等待结果。

同步回调里不要用 `.result()` 等待查询，否则会拖住处理事件和命令的线程。请把查询放进异步回调，或者用 `server.schedule_task(...)` 调度一个协程，见[后台任务与卸载](tasks.md#调度工作)。

## 四个查询方法

| 方法                                                          | 结果                    | 用途                             |
| ------------------------------------------------------------- | ----------------------- | -------------------------------- |
| `server.get_user_info(target)`                                | `UserInfo`              | 用户资料，以及是否接收主动消息。 |
| `server.get_group_info(target)`                               | `GroupInfo`             | 群资料。                         |
| `server.get_group_bot_state(target)`                          | `GroupBotState`         | 机器人在群里的角色、权限和设置。 |
| `server.get_group_announcements(target, limit=10, cursor='')` | `GroupAnnouncementPage` | 一页群公告。                     |

`get_user_info` 的 `target` 是 `C2C(user_openid)`，另外三个方法的 `target` 是 `Group(group_openid)`。`limit` 和 `cursor` 只能按关键字传入。目标和结果类型都从 `botqraft.api.types` 导入。

每次调用都会向 QQ 发一次请求。框架不缓存结果，不自动翻页，失败后也不自动重试。

## 使用限制

| 方法               | 谁能查                                       | 不满足时的 `err_code` | 平台频率限制 |
| ------------------ | -------------------------------------------- | --------------------- | ------------ |
| `get_user_info`    | 用户必须是机器人的好友。                     | `40184001`            | 每秒 10 次   |
| 其余三个群查询方法 | 仅限白名单机器人，需要联系 QQ 平台运营申请。 | `11253`               | 每秒各 30 次 |

`get_user_info` 主要用来在[主动发送](sending.md#主动发送)之前检查 `allow_proactive_msg`。不过，**开关打开并不保证消息一定能送达**：主动消息还受发送频率等平台规则限制，发送失败的情况仍然要处理。群的 `allow_proactive_msg` 也一样。

## 结果字段

所有字段都是可选的，平台没给的字段值就是 `None`。时间保留平台给出的 RFC 3339 字符串，例如 `2025-06-15T14:30:00+08:00`。

### UserInfo

| 字段                  | 类型   | 内容                                                     |
| --------------------- | ------ | -------------------------------------------------------- |
| `username`            | `str`  | 用户名。                                                 |
| `avatar`              | `str`  | 用户头像原图地址。                                       |
| `allow_proactive_msg` | `bool` | 用户是否接收机器人的主动消息。                           |
| `union_openid`        | `str`  | 跨应用的用户统一标识，仅在机器人绑定了第三方应用时有效。 |

### GroupInfo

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
| `owner_union_openid` | `str`       | 群主的跨应用统一标识，不一定有。                       |

### GroupBotState

| 字段                  | 类型                      | 内容                                                                                                              |
| --------------------- | ------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `member_openid`       | `str`                     | 机器人自己在群里的 OpenID。                                                                                       |
| `joined_at`           | `str`                     | 机器人入群时间。                                                                                                  |
| `allow_proactive_msg` | `bool`                    | 群是否接收机器人的主动消息。                                                                                      |
| `recv_msg_setting`    | `str`                     | 机器人在群里接收哪些消息：`all`、`only_mention` 或 `mention_and_context`。                                        |
| `member_role`         | `MemberRole`              | 机器人的群角色：`MemberRole.MEMBER`、`MemberRole.ADMIN` 或 `MemberRole.OWNER`。平台新增的未知角色会保留原字符串。 |
| `admin_permissions`   | `list[BotPermissionItem]` | 机器人的管理员权限项，以及群主是否授权。                                                                          |

`BotPermissionItem` 有两个字段：

| 字段               | 类型   | 内容                                                                                                            |
| ------------------ | ------ | --------------------------------------------------------------------------------------------------------------- |
| `permission`       | `str`  | 权限项：`remove_member`（移除成员）、`recall_others_message`（撤回他人消息）或 `at_all_members`（@ 全体成员）。 |
| `group_authorized` | `bool` | 群主是否授权机器人使用这一项。                                                                                  |

### GroupAnnouncementPage

| 字段          | 类型                      | 内容                                                                     |
| ------------- | ------------------------- | ------------------------------------------------------------------------ |
| `announces`   | `list[GroupAnnouncement]` | 公告和入群须知，按时间倒序排列。入群须知只出现在第一页，并且排在最前面。 |
| `next_cursor` | `str`                     | 下一页的游标，空字符串表示没有更多公告。                                 |

`GroupAnnouncement` 是其中的一条：

| 字段               | 类型        | 内容                                                 |
| ------------------ | ----------- | ---------------------------------------------------- |
| `type`             | `str`       | `announcement`（公告）或 `instruction`（入群须知）。 |
| `content`          | `str`       | 正文。                                               |
| `publish_time`     | `str`       | 发布时间。                                           |
| `pinned`           | `bool`      | 是否置顶，入群须知总是 `False`。                     |
| `publisher_openid` | `str`       | 发布人的 OpenID。                                    |
| `publisher_name`   | `str`       | 发布人昵称。                                         |
| `read_count`       | `int`       | 已读人数，入群须知总是 `0`。                         |
| `images`           | `list[str]` | 图片地址。                                           |

`limit` 是每页条数，范围是 1 到 50。想看下一页，就把这一页的 `next_cursor` 传给 `cursor`：

```python
import asyncio

from botqraft.api.types import Group, QQPluginServerInterface

async def first_two_pages(server: QQPluginServerInterface, group: Group):
    page = await asyncio.wrap_future(server.get_group_announcements(group, limit=20))
    items = list(page.announces or [])
    if page.next_cursor:
        page = await asyncio.wrap_future(server.get_group_announcements(group, limit=20, cursor=page.next_cursor))
        items.extend(page.announces or [])
    return items
```

## 处理查询失败

参数和连接状态在调用时就会检查，有问题会当场抛出：

- 目标类型不对，`limit` 不是整数，或 `cursor` 不是字符串，抛出 `TypeError`。
- OpenID 为空，或 `limit` 超出 1 到 50，抛出 `ValueError`。
- 机器人还没连接好，抛出 `NotReadyError`。

其余失败通过 Future 报告。没有查询权限、对方不是好友，或平台返回的字段类型不对，都是 `PlatformError`；网络失败是它的父类 `NetworkError`。具体原因看 `err_code` 等字段，见[处理提交与网络错误](reply.md#处理提交与网络错误)。

这四个接口的官方说明：[用户信息](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_users_user_openid_info.get.html)、[群信息](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_info.get.html)、[机器人群内状态](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_bot_state.get.html)、[群公告](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_announces.get.html)。

接下来，读一读[发送图片、视频和文件](media.md)，让消息里不只有文字。
