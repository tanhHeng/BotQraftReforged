# 消息、用户与会话

收到的消息、发送目标和发送回执都用这一页的类型表示。

```python
from botqraft.api.types import C2C, Group, MentionedUser, QQMessageReceipt, QQMessageReceivedData, User
```

## 数据模型的共同规则

本页的数据模型，以及[交互数据](interaction.md)和[查询结果](query.md)，都遵守同样的规则：

- 所有字段都是可选的，平台没有给出时值为 `None`。
- 有对应枚举的字段，已知的值会转换成枚举成员，平台新增的未知值保持原样。字符串枚举可以直接与字符串比较，整数枚举可以直接与整数比较。
- 它们都继承自 [`Serializable`](misc.md#序列化)，可以用 `serialize()` 转换成字典，用 `deserialize(data)` 恢复。

模型的副本用 `copy` 取得：

```python
model.copy(*, deep=True)
```

`deep=True` 时，嵌套的对象和列表也会复制。

## User

用户的身份和会话信息。收到的消息用它表示发送者。

| 字段                 | 类型         | 内容                                                     |
| -------------------- | ------------ | -------------------------------------------------------- |
| `id`                 | `str`        | 用户的真实身份，用于权限和偏好。                         |
| `username`           | `str`        | 用户昵称。                                               |
| `avatar`             | `str`        | 头像地址，只有消息发送者有。                             |
| `bot`                | `bool`       | 是否为机器人。                                           |
| `union_openid`       | `str`        | 跨应用的用户统一标识，仅在机器人绑定了第三方应用时有效。 |
| `union_user_account` | `str`        | 官方用户资料中的字段，消息事件里没有。                   |
| `user_openid`        | `str`        | C2C 会话地址，群消息里没有。                             |
| `member_openid`      | `str`        | 用户在群里的 OpenID，用于 AT，私聊里没有。               |
| `member_role`        | `MemberRole` | 用户在群里的角色。                                       |
| `member_nickname`    | `str`        | 用户在群里的昵称，私聊里没有。                           |
| `scene`              | `Scene`      | 会话场景，由框架填写。                                   |
| `group_openid`       | `str`        | 所在群的 OpenID，由框架填写。                            |

```python
user.require_identity()
```

返回 `id`。没有 `id` 时抛出 `ValueError`。

```python
user.route()
```

返回会话地址，结果有 `scene` 和 `conversation` 两个字段。缺少会话 OpenID 时抛出 `ValueError`。

各个标识的用途见[区分用户身份和会话地址](../plugin-dev/message-format.md#区分用户身份和会话地址)。

## MentionedUser

消息里 AT 到的用户。它继承 [`User`](#user)，并多一个字段：

| 字段     | 类型   | 内容                                             |
| -------- | ------ | ------------------------------------------------ |
| `is_you` | `bool` | AT 的是不是本机器人，判断时写 `is_you is True`。 |

## Group

群聊会话，可以作为 [`server.send`](server-interface.md#send) 的目标。

```python
Group(group_openid=None)
```

| 字段           | 类型  | 内容        |
| -------------- | ----- | ----------- |
| `group_openid` | `str` | 群 OpenID。 |

```python
group.route()
```

返回会话地址。`group_openid` 为空时抛出 `ValueError`。

## C2C

机器人与用户的私聊会话，可以作为 [`server.send`](server-interface.md#send) 的目标。

```python
C2C(user_openid=None)
```

| 字段          | 类型  | 内容                     |
| ------------- | ----- | ------------------------ |
| `user_openid` | `str` | 用户的 C2C 会话 OpenID。 |

```python
c2c.route()
```

返回会话地址。`user_openid` 为空时抛出 `ValueError`。

## Scene

会话场景，字符串枚举。

| 成员    | 值      | 含义       |
| ------- | ------- | ---------- |
| `GROUP` | `group` | 群聊。     |
| `C2C`   | `c2c`   | C2C 私聊。 |

## MemberRole

用户在群里的角色，字符串枚举。

| 成员     | 值       | 含义       |
| -------- | -------- | ---------- |
| `MEMBER` | `member` | 普通成员。 |
| `ADMIN`  | `admin`  | 管理员。   |
| `OWNER`  | `owner`  | 群主。     |

## QQMessageReceivedData

收到的消息内容，通过 `event.message_data` 或 `source.message_data` 读取。

| 字段                 | 类型                      | 内容                                                                                             |
| -------------------- | ------------------------- | ------------------------------------------------------------------------------------------------ |
| `id`                 | `str`                     | 官方消息 ID，用于回复和撤回。                                                                    |
| `author`             | `User`                    | 发送者。                                                                                         |
| `content`            | `str`                     | 消息正文。群消息开头的部分内容会经过[前缀处理](../plugin-dev/message-format.md#提及与前缀处理)。 |
| `group_openid`       | `str`                     | 群 OpenID，私聊里没有。                                                                          |
| `union_group_openid` | `str`                     | 跨应用的群统一标识，仅在机器人绑定了第三方应用时有效。                                           |
| `timestamp`          | `str`                     | 平台给出的发送时间，RFC 3339 格式。                                                              |
| `message_type`       | `MessageType`             | 消息类型。                                                                                       |
| `message_scene`      | `MessageScene`            | 消息的来源和索引。                                                                               |
| `attachments`        | `list[MessageAttachment]` | 附件。                                                                                           |
| `mentions`           | `list[MentionedUser]`     | 群消息里 AT 到的用户。                                                                           |
| `ark_data`           | `ARKData`                 | 卡片内容。                                                                                       |
| `msg_elements`       | `list[MsgElement]`        | 消息元素，例如引用的消息。                                                                       |

## MessageScene

消息的来源和扩展信息。

| 字段     | 类型                 | 内容                                                                                               |
| -------- | -------------------- | -------------------------------------------------------------------------------------------------- |
| `source` | `MessageSceneSource` | 场景来源。                                                                                         |
| `ext`    | `list[str]`          | `key=value` 格式的扩展信息，例如 `msg_idx`（本消息的引用索引）和 `ref_msg_idx`（引用的消息索引）。 |

`ext` 里还可能有 `auth_token` 鉴权令牌，写日志前请先去掉。

## MessageAttachment

一个附件。

| 字段             | 类型                    | 内容                                 |
| ---------------- | ----------------------- | ------------------------------------ |
| `url`            | `str`                   | 下载地址。                           |
| `filename`       | `str`                   | 文件名。                             |
| `width`          | `int`                   | 图片宽度（像素），其他附件没有。     |
| `height`         | `int`                   | 图片高度（像素），其他附件没有。     |
| `size`           | `int`                   | 文件大小（字节）。                   |
| `content_type`   | `AttachmentContentType` | 附件类型。                           |
| `voice_wav_url`  | `str`                   | 语音转换成 WAV 后的地址。            |
| `asr_refer_text` | `str`                   | 平台对语音的文字识别结果，仅供参考。 |

## ARKData

卡片消息的内容。

| 字段       | 类型             | 内容                                                                  |
| ---------- | ---------------- | --------------------------------------------------------------------- |
| `prompt`   | `str`            | 卡片的提示文字。                                                      |
| `ark_type` | `ARKType`        | 卡片类型。                                                            |
| `ark_name` | `str`            | 卡片类型的中文名称。                                                  |
| `fields`   | `dict[str, Any]` | 卡片的具体内容，常见的键有 `title`、`desc`、`jump_url` 和 `preview`。 |

## MsgElement

一个消息元素。元素里还可以嵌套元素。

| 字段           | 类型                      | 内容                 |
| -------------- | ------------------------- | -------------------- |
| `msg_idx`      | `str`                     | 这个元素的引用索引。 |
| `author`       | `User`                    | 元素的作者。         |
| `message_type` | `MessageType`             | 消息类型。           |
| `content`      | `str`                     | 正文。               |
| `attachments`  | `list[MessageAttachment]` | 附件。               |
| `ark_data`     | `ARKData`                 | 卡片内容。           |
| `msg_elements` | `list[MsgElement]`        | 嵌套的消息元素。     |

## MessageType

消息类型，整数枚举。

| 成员           | 值    | 含义         |
| -------------- | ----- | ------------ |
| `TEXT`         | `0`   | 普通文本。   |
| `ARK`          | `3`   | 结构化卡片。 |
| `PARALLEL`     | `101` | 并行消息。   |
| `CHAT_HISTORY` | `102` | 聊天记录。   |
| `REFERENCE`    | `103` | 引用消息。   |

## MessageSceneSource

消息的场景来源，字符串枚举。

| 成员      | 值        | 含义           |
| --------- | --------- | -------------- |
| `DEFAULT` | `default` | 默认聊天窗口。 |

## AttachmentContentType

附件类型，字符串枚举。

| 成员    | 值           | 含义        |
| ------- | ------------ | ----------- |
| `VOICE` | `voice`      | 语音。      |
| `JPEG`  | `image/jpeg` | JPEG 图片。 |
| `PNG`   | `image/png`  | PNG 图片。  |
| `GIF`   | `image/gif`  | GIF 图片。  |
| `VIDEO` | `video/mp4`  | MP4 视频。  |
| `FILE`  | `file`       | 群文件。    |

## ARKType

卡片类型，字符串枚举。

| 成员             | 值               | 含义                       |
| ---------------- | ---------------- | -------------------------- |
| `TUWEN`          | `tuwen`          | 图文 H5。                  |
| `FEED`           | `feed`           | 图文卡片，例如群相册分享。 |
| `MINIAPP`        | `miniapp`        | 小程序。                   |
| `MAP`            | `map`            | 位置卡片。                 |
| `CONTACT_CARD`   | `contact_card`   | 好友名片。                 |
| `VIDEO_SHARE`    | `video_share`    | 视频分享。                 |
| `MUSIC_TOGETHER` | `music_together` | 一起听歌。                 |
| `PICTURE`        | `picture`        | 图片。                     |

## QQMessageReceipt

发送回执。发送、回复成功后，Future 的结果就是它。之后可以用它引用或撤回这条消息。

| 属性           | 类型                   | 内容                         |
| -------------- | ---------------------- | ---------------------------- |
| `receipt_data` | `QQMessageReceiptData` | 解析后的响应。               |
| `raw_response` | `dict`                 | 平台响应的原始数据。         |
| `scene`        | `str`                  | 会话场景，`group` 或 `c2c`。 |
| `conversation` | `str`                  | 会话 OpenID。                |

## QQMessageReceiptData

发送成功后平台返回的内容。

| 字段        | 类型             | 内容                 |
| ----------- | ---------------- | -------------------- |
| `id`        | `str`            | 官方消息 ID。        |
| `timestamp` | `str`            | 平台给出的发送时间。 |
| `ext_info`  | `MessageExtInfo` | 扩展信息。           |

## MessageExtInfo

发送响应里的扩展信息。

| 字段      | 类型  | 内容                                                  |
| --------- | ----- | ----------------------------------------------------- |
| `ref_idx` | `str` | 这条消息的引用索引，传给 `refer_msg` 时框架会读取它。 |
