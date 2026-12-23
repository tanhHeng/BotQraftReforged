# 事件

监听方法和回调顺序见[监听消息与事件](../plugin-dev/events.md)。

```python
from botqraft.api.decorator import event_listener, qq_event_listener
from botqraft.api.event import PluginEvents, QQEvent, QQInteraction, QQMessageReceived
```

## PluginEvents

BotQraft 的内置事件。在入口模块里定义同名回调，框架会自动注册。

| 成员              | 事件 ID                    | 自动回调            | 回调参数              |
| ----------------- | -------------------------- | ------------------- | --------------------- |
| `PLUGIN_LOADED`   | `botqraft.plugin_loaded`   | `on_load`           | `server, prev_module` |
| `PLUGIN_UNLOADED` | `botqraft.plugin_unloaded` | `on_unload`         | `server`              |
| `BOTQRAFT_START`  | `botqraft.start`           | `on_botqraft_start` | `server`              |
| `BOTQRAFT_STOP`   | `botqraft.stop`            | `on_botqraft_stop`  | `server`              |
| `QQ_EVENT`        | `botqraft.qq_event`        | `on_qq_event`       | `server, event`       |
| `MESSAGE`         | `botqraft.message`         | `on_message`        | `server, event`       |
| `GROUP_MESSAGE`   | `botqraft.group_message`   | `on_group_message`  | `server, event`       |
| `C2C_MESSAGE`     | `c2c_message_create`       | `on_c2c_message`    | `server, event`       |
| `INTERACTION`     | `interaction_create`       | `on_interaction`    | `server, event`       |

```python
PluginEvents.get_event_list()
```

返回上表全部事件的列表。

```python
PluginEvents.get_event(event_id)
```

返回 ID 对应的内置事件；没有对应的内置事件时，返回一个 [`LiteralEvent`](#自定义事件)。

```python
PluginEvents.is_known_event(event_id)
```

ID 是否属于内置事件。两种群消息的官方事件 ID 也算。

## qq_event_listener

把函数注册为当前插件的事件监听器。

```python
qq_event_listener(event, *, priority=1000)
```

- `event`：事件对象，或事件 ID，例如 `'GROUP_ADD_ROBOT'`。
- `priority`：数值越小越先调用。
- **异常**：参数类型不对时抛出 `TypeError`；不在插件加载或回调中使用时抛出 `RuntimeError`。

用法见[精确监听官方事件](../plugin-dev/events.md#精确监听官方事件)。

## event_listener

[`qq_event_listener`](#qq-event-listener) 的别名。

```python
event_listener(event, *, priority=1000)
```

## QQEvent

从 QQ 收到的一个事件，由框架创建。`on_qq_event` 会收到所有事件。

| 属性                 | 类型          | 内容                                    |
| -------------------- | ------------- | --------------------------------------- |
| `event_type`         | `str`         | 官方事件名，例如 `GROUP_ADD_ROBOT`。    |
| `event_id`           | `str`         | 事件 ID。                               |
| `sequence`           | `int`         | 平台的推送序号。                        |
| `data`               | `dict`        | 事件数据，修改它不影响 `raw_payload`。  |
| `raw_payload`        | `dict`        | 平台推送的完整内容，事件数据在 `d` 里。 |
| `model_parse_failed` | `bool`        | 消息或交互是否解析失败。                |
| `parse_error`        | 异常或 `None` | 解析失败的原因。                        |

除消息和交互外，其他事件没有专门的类型，请从 `data` 里读取字段。

## QQMessageReceived

收到的一条群消息或私聊消息，继承 [`QQEvent`](#qqevent)。

| 属性            | 类型                                                        | 内容                                                     |
| --------------- | ----------------------------------------------------------- | -------------------------------------------------------- |
| `message_data`  | [`QQMessageReceivedData`](message.md#qqmessagereceiveddata) | 消息内容。                                               |
| `original_user` | [`User`](message.md#user) 或 `None`                         | 发送者，由原始数据创建。                                 |
| `received_at`   | `float`                                                     | 收到消息时的 `time.monotonic()` 值，用来计算经过了多久。 |

```python
event.get_command_source()
```

返回这条消息的 [`QQCommandSource`](command.md#qqcommandsource)，用于回复。同一条消息多次调用，返回同一个对象。缺少发送者、会话地址或消息 ID 时抛出 `ValueError`。

## QQInteraction

用户点击按钮等交互，继承 [`QQEvent`](#qqevent)。

| 属性               | 类型                                                    | 内容                                |
| ------------------ | ------------------------------------------------------- | ----------------------------------- |
| `interaction_data` | [`QQInteractionData`](interaction.md#qqinteractiondata) | 交互的内容。                        |
| `interaction_id`   | `str`                                                   | 交互 ID，它与 `event_id` 是两个值。 |

用 [`server.respond_interaction`](server-interface.md#respond-interaction) 响应它。

## Event

[`PluginEvents`](#pluginevents) 里内置事件的类型。它的 `id` 是事件 ID，`default_method_name` 是自动回调的名字。插件自己的事件请用 [`LiteralEvent`](#自定义事件)。

## 自定义事件

这几个类型来自 MCDR：

| 类型                                                                                                                                 | 用途                                                               |
| ------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------ |
| [`LiteralEvent`](https://docs.mcdreforged.com/zh-cn/latest/code_references/plugin.html#mcdreforged.plugin.plugin_event.LiteralEvent) | 用 ID 表示一个自定义事件，例如 `LiteralEvent('my_plugin.event')`。 |
| [`PluginEvent`](https://docs.mcdreforged.com/zh-cn/latest/code_references/plugin.html#mcdreforged.plugin.plugin_event.PluginEvent)   | 所有事件的基类，编写自己的事件类型时继承它。                       |
| `EventListener`                                                                                                                      | 一个已注册的监听器，包含 `plugin`、`callback` 和 `priority`。      |

派发方法见 [`server.dispatch_event`](server-interface.md#dispatch-event)。
