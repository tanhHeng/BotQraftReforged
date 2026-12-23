# 交互数据

用户点击按钮等操作会产生 [`QQInteraction`](event.md#qqinteraction) 事件，具体内容在 `event.interaction_data` 里。字段的共同规则见[数据模型的共同规则](message.md#数据模型的共同规则)。

```python
from botqraft.api.types import InteractionData, InteractionResolved, InteractionType, QQInteractionData
```

读取步骤和响应方法见[响应按钮点击](../plugin-dev/interactions.md#响应按钮点击)。

## QQInteractionData

一次交互。每个字段的来源见 [QQ 官方文档](https://bot.q.qq.com/wiki/develop/api-v2/autogen/event/interaction_create.html)。

| 字段                  | 类型                  | 内容                                      |
| --------------------- | --------------------- | ----------------------------------------- |
| `id`                  | `str`                 | 交互 ID，与 `event.interaction_id` 相同。 |
| `type`                | `InteractionType`     | 交互类型。                                |
| `scene`               | `InteractionScene`    | 发生的场景。                              |
| `chat_type`           | `InteractionChatType` | 会话类型的数字代码。                      |
| `timestamp`           | `str`                 | 触发时间，RFC 3339 格式。                 |
| `guild_id`            | `str`                 | 频道 OpenID，仅频道场景有。               |
| `channel_id`          | `str`                 | 子频道 OpenID，仅频道场景有。             |
| `user_openid`         | `str`                 | 用户 OpenID，仅单聊场景有。               |
| `group_openid`        | `str`                 | 群 OpenID，仅群聊场景有。                 |
| `group_member_openid` | `str`                 | 点击者在群里的 OpenID，仅群聊场景有。     |
| `data`                | `InteractionData`     | 交互的具体内容。                          |
| `version`             | `int`                 | 数据版本号。                              |
| `application_id`      | `str`                 | 机器人的 AppID。                          |

## InteractionData

交互的具体内容。

| 字段       | 类型                  | 内容                                 |
| ---------- | --------------------- | ------------------------------------ |
| `type`     | `InteractionType`     | 交互类型，含义与外层的 `type` 一致。 |
| `resolved` | `InteractionResolved` | 按钮、反馈或授权的详细数据。         |

## InteractionResolved

不同类型的交互只会带上其中一部分字段。

| 字段             | 类型                      | 内容                                      |
| ---------------- | ------------------------- | ----------------------------------------- |
| `button_data`    | `str`                     | 按钮动作的 `data`；消息反馈时为回调数据。 |
| `button_id`      | `str`                     | 按钮的 `id`。                             |
| `user_id`        | `str`                     | 操作用户的 ID，仅频道场景有。             |
| `feature_id`     | `str`                     | 快捷菜单的功能 ID。                       |
| `message_id`     | `str`                     | 操作的消息 ID。                           |
| `feedback_opt`   | `FeedbackOption`          | 消息反馈的选项。                          |
| `checked`        | `int`                     | 消息反馈的选项是否选中。                  |
| `action`         | `InteractionAction`       | 故事集或切换模型的操作。                  |
| `message_scene`  | `InteractionMessageScene` | 消息反馈的附加信息。                      |
| `authorize_data` | `AuthorizeData`           | 用户授权和群授权的数据。                  |

## InteractionMessageScene

消息反馈的附加信息。

| 字段  | 类型        | 内容                         |
| ----- | ----------- | ---------------------------- |
| `ext` | `list[str]` | `key=value` 格式的扩展信息。 |

## AuthorizeData

授权操作的数据。

| 字段        | 类型             | 内容             |
| ----------- | ---------------- | ---------------- |
| `opt_scene` | `AuthorizeScene` | 在哪里操作授权。 |
| `scope`     | `AuthorizeScope` | 授权范围。       |

## InteractionType

交互类型，整数枚举。按官方说明，只有 `INLINE_KEYBOARD` 和 `CALLBACK_COMMAND` 需要用 [`respond_interaction`](server-interface.md#respond-interaction) 响应。

| 成员                     | 值   | 含义               |
| ------------------------ | ---- | ------------------ |
| `INLINE_KEYBOARD`        | `11` | 点击消息按钮。     |
| `CALLBACK_COMMAND`       | `12` | 点击单聊快捷菜单。 |
| `MESSAGE_FEEDBACK`       | `13` | 点赞或点踩消息。   |
| `CLEAR_SESSION`          | `14` | 清空会话。         |
| `IN_OUT_STORY`           | `15` | 进入或退出故事集。 |
| `SWITCH_MODEL`           | `16` | 切换模型。         |
| `USER_AUTHORIZE`         | `18` | 用户授权。         |
| `GROUP_AUTHORIZE`        | `19` | 群授权。           |
| `GROUP_AUTHORIZE_STATUS` | `20` | 群授权状态。       |

## InteractionScene

交互发生的场景，字符串枚举。

| 成员    | 值      | 含义   |
| ------- | ------- | ------ |
| `C2C`   | `c2c`   | 单聊。 |
| `GROUP` | `group` | 群聊。 |
| `GUILD` | `guild` | 频道。 |

## InteractionChatType

会话类型的数字代码，整数枚举。

| 成员    | 值  | 含义   |
| ------- | --- | ------ |
| `GUILD` | `0` | 频道。 |
| `GROUP` | `1` | 群聊。 |
| `C2C`   | `2` | 单聊。 |

## FeedbackOption

消息反馈的选项，字符串枚举。

| 成员     | 值       | 含义   |
| -------- | -------- | ------ |
| `LIKE`   | `LIKE`   | 点赞。 |
| `UNLIKE` | `UNLIKE` | 点踩。 |

## InteractionAction

故事集的操作，字符串枚举。

| 成员          | 值            | 含义   |
| ------------- | ------------- | ------ |
| `ENTER_STORY` | `ENTER_STORY` | 进入。 |
| `QUIT_STORY`  | `QUIT_STORY`  | 退出。 |

## AuthorizeScene

在哪里操作授权，字符串枚举。

| 成员      | 值        | 含义         |
| --------- | --------- | ------------ |
| `SETTING` | `setting` | 资料页设置。 |
| `DIALOG`  | `dialog`  | 授权弹窗。   |

## AuthorizeScope

授权范围，字符串枚举。

| 成员         | 值           | 含义               |
| ------------ | ------------ | ------------------ |
| `C2C_PUSH`   | `c2c_push`   | 私聊主动消息推送。 |
| `GROUP_PUSH` | `group_push` | 群主动消息推送。   |
