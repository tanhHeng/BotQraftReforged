---
outline: [2, 3]
---

# 服务接口

插件通过 `server` 使用 BotQraft 的大部分功能：发消息、注册命令、查询信息、读写配置和管理插件。

```python
from botqraft.api.types import QQPluginServerInterface, QQServerInterface
```

## QQPluginServerInterface

绑定了某个插件的接口。生命周期回调和事件回调的第一个参数 `server` 就是它，本页的方法都能用。

## QQServerInterface

整个实例共用的接口，没有绑定插件。`source.get_server()` 和 `QQServerInterface.si()` 返回的是它。

它没有 [`load_config_simple`](#load-config-simple) 和 [`save_config_simple`](#save-config-simple)，调用 [`get_data_folder`](#get-data-folder) 会抛出 `RuntimeError`，调用 [`open_bundled_file`](#open-bundled-file) 会抛出 `FileNotFoundError`。

[登记类方法](#登记)需要知道登记到哪个插件。在插件的加载、事件和命令回调里，两种接口都能找到当前插件；在其他地方，请用绑定了插件的 `server`。

## 获取接口

回调已经传入 `server` 时，直接用它就好。下面的方法用在拿不到 `server` 的地方。

### get_instance

```python
QQServerInterface.get_instance()
```

返回当前实例的 `QQServerInterface`。BotQraft 没有运行时返回 `None`。

### si_opt

```python
QQServerInterface.si_opt()
```

与 [`get_instance`](#get-instance) 相同。

### si

```python
QQServerInterface.si()
```

返回当前实例的 `QQServerInterface`。BotQraft 没有运行时抛出 `RuntimeError`。

### psi_opt

```python
QQServerInterface.psi_opt()
```

返回当前插件的 `QQPluginServerInterface`。BotQraft 没有运行，或当前不在插件回调里时，返回 `None`。

### psi

```python
QQServerInterface.psi()
```

与 [`psi_opt`](#psi-opt) 相同，但拿不到时抛出 `RuntimeError`。

### as_basic_server_interface

```python
server.as_basic_server_interface()
```

返回所属实例的 `QQServerInterface`。

### as_plugin_server_interface

```python
server.as_plugin_server_interface()
```

已绑定插件时返回自己，否则返回当前插件的接口。两者都没有时返回 `None`。

## 发送与撤回

发送和撤回在提交时检查参数和连接状态，有问题会当场抛出：

| 异常                       | 原因                                                                                      |
| -------------------------- | ----------------------------------------------------------------------------------------- |
| `TypeError`                | 目标、来源、消息、引用对象或建议的类型不对。                                              |
| `ValueError`               | 缺少会话 OpenID 或消息 ID，引用了其他会话的消息，引用对象没有引用索引，或建议不符合要求。 |
| `PassiveReplyExpiredError` | 被动回复已过期，或原消息没有可用的平台时间。它是 `ValueError` 的子类。                    |
| `NotReadyError`            | 机器人还没有连接好，或正在停止。                                                          |

其余失败通过返回的 Future 报告，见[异常](exception.md#networkerror)。

消息可以是 `str`、[文本对象](qtext.md)或[媒体对象](qtext.md#qmediabase)。`return_future` 默认为 `False`，此时方法返回 `None`，结果只写进日志。

### send

```python
server.send(target, message, *, refer_msg=None, suggestions=None, return_future=False)
```

向群聊或 C2C 私聊主动发送消息。

- `target`：[`Group`](message.md#group) 或 [`C2C`](message.md#c2c)。当前会话可以用 `source.target`。
- `message`：要发送的消息。
- `refer_msg`：要引用的消息，传入同一会话的 [`QQMessageReceived`](event.md#qqmessagereceived) 或 [`QQMessageReceipt`](message.md#qqmessagereceipt)。
- `suggestions`：最多 3 条自动建议，每条是非空白字符串。只在 C2C 的文本和 Markdown 消息里显示；群聊会忽略，媒体消息不能附带。
- `return_future`：是否返回 Future。
- **返回**：`return_future=True` 时返回 `Future[QQMessageReceipt]`。

用法见[主动发送](../plugin-dev/sending.md#主动发送)。

### reply

```python
server.reply(source, message, *, refer_msg=None, suggestions=None, return_future=False)
```

被动回复一条收到的消息。`source.reply(...)` 是它的简写。

- `source`：本实例收到的真实消息的 [`QQCommandSource`](command.md#qqcommandsource)。延迟翻译按它的语言偏好翻译。
- `refer_msg`：`True` 引用原消息，`False` 或 `None` 不引用。也可以传入同一会话的其他消息或发送回执。
- 其余参数与 [`send`](#send) 相同。
- **返回**：`return_future=True` 时返回 `Future[QQMessageReceipt]`。
- **异常**：回复窗口过期时抛出 `PassiveReplyExpiredError`；原消息的平台时间比本机时间超前超过 15 秒时抛出 `ValueError`。

有效期和回复次数见[在有效期内回复](../plugin-dev/reply.md#在有效期内回复)。

### reply_private

```python
server.reply_private(source, message, *, suggestions=None, return_future=False)
```

把回复发到消息发送者的 C2C 私聊。`source.reply_private(...)` 是它的简写。

它与 [`reply`](#reply) 共用原消息的有效期和回复次数，不支持引用。对方必须是机器人的好友，否则 Future 会报告 `PlatformError`。

用法见[私聊回复](../plugin-dev/reply.md#私聊回复)。

### reply_event

```python
server.reply_event(event, message, *, refer_msg=None, return_future=False)
```

被动回复群关系事件。

- `event`：类型为 `GROUP_ADD_ROBOT` 或 `GROUP_BOT_RECV_SCOPE_CHANGE` 的 [`QQEvent`](event.md#qqevent)，其他事件会抛出 `TypeError`。
- `refer_msg`：与 [`send`](#send) 相同，没有 `True` 简写。
- **返回**：`return_future=True` 时返回 `Future[QQMessageReceipt]`。

QQ 目前会拒绝回复 `GROUP_BOT_RECV_SCOPE_CHANGE`，见[回复关系事件](../plugin-dev/reply.md#回复关系事件)。

### delete_message

```python
server.delete_message(message, *, return_future=False)
```

撤回一条消息。

- `message`：[`QQMessageReceived`](event.md#qqmessagereceived) 或 [`QQMessageReceipt`](message.md#qqmessagereceipt)。
- **返回**：`return_future=True` 时返回 `Future[None]`。

群消息已经撤回过时，Future 会报告 [`MessageAlreadyDeletedError`](exception.md#messagealreadydeletederror)。用法见[撤回消息](../plugin-dev/sending.md#撤回消息)。

### delete_message_with_id

```python
server.delete_message_with_id(target, id, *, return_future=False)
```

用会话和消息 ID 撤回消息。

- `target`：消息所在的 `Group` 或 `C2C`。
- `id`：官方消息 ID，例如 `source.msg_id` 或 `receipt.receipt_data.id`。
- **返回**：`return_future=True` 时返回 `Future[None]`。

### respond_interaction

```python
server.respond_interaction(event, code)
```

告诉平台一次按钮点击的处理结果。

- `event`：收到的 [`QQInteraction`](event.md#qqinteraction)。
- `code`：整数 0 到 5，或值在这个范围内的枚举。0 成功、1 操作失败、2 操作频繁、3 重复操作、4 没有权限、5 仅管理员操作。
- **返回**：总是返回 `Future[None]`。
- **异常**：对象类型不对时抛出 `TypeError`；响应码不对，或这次交互已经提交过响应时，抛出 `ValueError`。

用法见[响应按钮点击](../plugin-dev/interactions.md#响应按钮点击)。

## 查询用户和群

这组方法总是返回 Future，不缓存结果，失败后不重试。它们会当场抛出这些异常：

- `TypeError`：`target` 类型不对。
- `ValueError`：`target` 的 OpenID 为空。
- `NotReadyError`：机器人还没有连接好，或正在停止。

三个群查询方法只对白名单机器人开放，没有权限时 Future 会报告 `PlatformError`，`err_code` 为 `11253`。用法见[查询用户和群信息](../plugin-dev/queries.md)。

### get_user_info

```python
server.get_user_info(target)
```

查询用户资料，以及他是否接收主动消息。

- `target`：用户的 `C2C`。
- **返回**：`Future[UserInfo]`，字段见 [`UserInfo`](query.md#userinfo)。

对方不是机器人的好友时，Future 会报告 `PlatformError`，`err_code` 为 `40184001`。

### get_group_info

```python
server.get_group_info(target)
```

查询群资料。

- `target`：要查询的 `Group`。
- **返回**：`Future[GroupInfo]`，字段见 [`GroupInfo`](query.md#groupinfo)。

### get_group_bot_state

```python
server.get_group_bot_state(target)
```

查询机器人在群里的角色、权限和消息设置。

- `target`：要查询的 `Group`。
- **返回**：`Future[GroupBotState]`，字段见 [`GroupBotState`](query.md#groupbotstate)。

### get_group_announcements

```python
server.get_group_announcements(target, *, limit=10, cursor='')
```

查询一页群公告。

- `target`：要查询的 `Group`。
- `limit`：每页条数，1 到 50。
- `cursor`：上一页的 `next_cursor`，空字符串表示第一页。
- **返回**：`Future[GroupAnnouncementPage]`，字段见 [`GroupAnnouncementPage`](query.md#groupannouncementpage)。
- **异常**：`limit` 不是整数或 `cursor` 不是字符串时抛出 `TypeError`，`limit` 超出范围时抛出 `ValueError`。

## 登记

登记的内容会随插件卸载自动清除。没有绑定插件，也不在插件回调里时，登记会抛出 `RuntimeError`；实例正在停止时抛出 `RuntimeNotReadyError`。

### register_command

```python
server.register_command(root_node, *, allow_duplicates=False, scope=('group', 'c2c'))
```

注册一个命令根。

- `root_node`：[`Literal`](command.md#命令节点) 节点，其他类型会抛出 `TypeError`。
- `allow_duplicates`：是否允许与其他命令根同名。同名的命令根都会执行；如果其中有两个或更多没有设置这一项，框架会记录一条警告。
- `scope`：命令可用的场景，只能包含 `group` 和 `c2c`，否则抛出 `ValueError`。

用法见[注册命令](../plugin-dev/commands.md)和[命令树](../plugin-dev/command-tree.md)。

### register_event_listener

```python
server.register_event_listener(event, callback, priority=None)
```

注册一个事件监听器。

- `event`：事件对象或事件 ID，ID 不区分大小写。
- `callback`：回调函数，可以是协程函数。第一个参数是绑定本插件的 `server`，后面是事件参数。
- `priority`：数值越小越先调用，`None` 表示 1000。

用法见[显式注册监听](../plugin-dev/events.md#显式注册监听)。

### register_translation

```python
server.register_translation(language, mapping)
```

注册一种语言的翻译，立即生效。

- `language`：语言代码，例如 `zh_cn`。
- `mapping`：翻译键到文字的字典，可以嵌套。

用法见[注册动态翻译](../plugin-dev/translation.md#注册动态翻译)。

### register_help_message

```python
server.register_help_message(prefix, message, permission=0, *, scope=('group', 'c2c'), only_admin=False)
```

登记命令帮助和 QQ 指令面板项。

- `prefix`：命令前缀，例如 `/echo`。
- `message`：说明文字，可以是字符串、语言到文字的字典，或 `server.rtr(...)` 的结果。
- `permission`：在普通帮助列表里看到这一项所需的最低权限。
- `scope`：帮助适用的场景，只能包含 `group` 和 `c2c`。
- `only_admin`：是否只有管理员能操作这个面板项。

用法和文字长度限制见[帮助消息与指令面板](../plugin-dev/help.md)。

### get_panel_status

```python
server.get_panel_status(scope)
```

查询指令面板的同步状态。

- `scope`：`group` 或 `c2c`，其他值会抛出 `ValueError`。
- **返回**：一份只读的状态快照，字段如下。

| 字段                                        | 内容                                                                     |
| ------------------------------------------- | ------------------------------------------------------------------------ |
| `scope`                                     | 面板所属场景。                                                           |
| `state`                                     | `pending`、`syncing`、`active`、`deferred`、`failed` 或 `unknown`。      |
| `panel_id`                                  | 平台返回的面板 ID。                                                      |
| `desired_version`、`confirmed_version`      | 本地最新版本和平台已确认的版本。两者相同表示已同步。                     |
| `undisplayed_prefixes`                      | 超出数量上限、没有展示的命令前缀。                                       |
| `reason`                                    | 失败原因。                                                               |
| `err_code`、`code`、`http_code`、`trace_id` | 平台返回的错误信息，含义见 [`NetworkError`](exception.md#networkerror)。 |
| `next_sync_at`                              | 下次同步的 Unix 时间（秒），没有安排时为 `None`。                        |

## 命令与自定义事件

### execute_command

```python
server.execute_command(command, source)
```

用一个真实来源执行命令。

- `command`：完整的命令文本，例如 `/echo Hello`。
- `source`：本实例的 [`QQCommandSource`](command.md#qqcommandsource)，其他来源会抛出 `TypeError`。

命令解析错误会回复给用户，回调里的异常会写进日志。没有匹配的命令根时什么都不会发生。

### dispatch_event

```python
server.dispatch_event(event, args=(), *, on_executor_thread=True)
```

派发插件自定义事件。

- `event`：自定义事件对象或事件 ID。
- `args`：传给监听器的参数，排在 `server` 后面。
- `on_executor_thread`：`True` 时把监听器排进同步执行器；`False` 时在当前线程直接调用。
- **异常**：以 `botqraft.` 开头、全大写，或与内置事件同名的 ID 会抛出 `UnsupportedOperationError`。

用法见[使用本地事件](../plugin-dev/events.md#使用本地事件)。

## 任务与线程

### schedule_task

```python
server.schedule_task(callable_, *, block=False, timeout=None)
```

把工作交给执行器。

- `callable_`：无参函数交给同步执行器，协程对象交给异步执行器，其他类型会抛出 `TypeError`。
- `block`：是否等工作完成再返回。
- `timeout`：阻塞等待的秒数，`None` 表示一直等。
- **返回**：`Future`，结果是函数或协程的返回值。
- **异常**：实例正在停止时抛出 `RuntimeNotReadyError`。`block=True` 时，等待超时会抛出 `TimeoutError`，工作里的异常也会重新抛出。

用法见[调度工作](../plugin-dev/tasks.md#调度工作)。

### get_event_loop

```python
server.get_event_loop()
```

返回异步执行器的事件循环，还没有初始化时返回 `None`。

### is_on_executor_thread

```python
server.is_on_executor_thread()
```

当前代码是否运行在同步执行器的线程上。命令回调和同步事件回调都在这个线程上运行。

### is_on_async_executor_thread

```python
server.is_on_async_executor_thread()
```

当前代码是否运行在异步执行器的线程上。异步回调在这个线程上运行。

## 运行状态

### is_ready

```python
server.is_ready()
```

机器人是否已经连接好，可以收发消息。返回之后状态仍可能变化，所以发送失败的情况也要处理。

### get_connection_state

```python
server.get_connection_state()
```

返回网关的连接状态，可以直接与字符串比较：

| 值            | 含义                   |
| ------------- | ---------------------- |
| `created`     | 还没有开始连接。       |
| `connecting`  | 正在连接。             |
| `identifying` | 已连上，正在验证身份。 |
| `ready`       | 连接就绪。             |
| `offline`     | 连接断开。             |
| `stopping`    | 正在关闭。             |
| `stopped`     | 已关闭。               |
| `failed`      | 连接失败，不再重连。   |

### exit

```python
server.exit()
```

请求关闭整个实例，立即返回，不等待关闭完成。

- **返回**：请求已接受时返回 `True`；实例已经停止或启动失败时返回 `False`。

## 插件自己的信息和文件

### get_self_metadata

```python
server.get_self_metadata()
```

返回当前插件的元数据，字段与 MCDR 的 [`Metadata`](https://docs.mcdreforged.com/zh-cn/latest/code_references/plugin.html#mcdreforged.plugin.meta.metadata.Metadata) 相同。找不到当前插件时抛出 `RuntimeError`。

### logger

```python
server.logger
```

日志记录器，用法与标准库的 `logging.Logger` 相同。在插件里使用时，日志会带上插件 ID。

### get_data_folder

```python
server.get_data_folder()
```

返回插件的数据目录 `config/<plugin_id>`，不存在时自动创建。返回值是相对于实例工作目录的路径字符串。接口没有绑定插件时抛出 `RuntimeError`。

用法见[保存可写数据](../plugin-dev/data.md#保存可写数据)。

### open_bundled_file

```python
server.open_bundled_file(relative_file_path)
```

打开随插件打包的文件。

- `relative_file_path`：相对于插件根目录的路径。
- **返回**：二进制文件对象，用完需要关闭。
- **异常**：文件不存在、插件是单文件插件，或接口没有绑定插件时，抛出 `FileNotFoundError`。

用法见[读取打包资源](../plugin-dev/data.md#读取打包资源)。

### load_config_simple

读取插件数据目录里的配置文件，并用默认值补全缺少的项。这是 MCDR 的方法，参数和例子见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/PluginServerInterface.html#mcdreforged.plugin.si.plugin_server_interface.PluginServerInterface.load_config_simple)。

### save_config_simple

把字典或 [`Serializable`](misc.md#序列化) 对象保存成插件数据目录里的配置文件。这是 MCDR 的方法，参数见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/PluginServerInterface.html#mcdreforged.plugin.si.plugin_server_interface.PluginServerInterface.save_config_simple)。

## 权限

`obj` 可以是 [`User`](message.md#user) 或 [`QQCommandSource`](command.md#qqcommandsource)。类型不对会抛出 `TypeError`，缺少用户身份或所需的会话地址会抛出 `ValueError`。

权限等级见 [`PermissionLevel`](misc.md#权限等级)，授权规则见[权限系统](../plugin-dev/permissions.md)。

### get_permission_level

```python
server.get_permission_level(obj)
```

返回用户当前的权限等级，0 到 4 的整数。

### set_permission_level

```python
server.set_permission_level(obj, level, *, global_scope=False)
```

设置用户的权限并保存。

- `level`：等级数字、等级名称或 `PermissionLevelItem`。
- `global_scope`：`False` 只在 `obj` 所在的会话里生效，`True` 在所有会话里生效。

设置 C2C 私聊的权限时，框架必须收到过这个用户的私聊消息，否则抛出 `ValueError`。

### remove_permission

```python
server.remove_permission(obj, *, global_scope=False)
```

移除已保存的授权。移除后，用户的权限由剩下的授权和默认规则决定。

- `global_scope`：移除当前会话的授权，还是全局授权。

### is_super_admin

```python
server.is_super_admin(obj)
```

用户是否在配置的 `permission.super_admins` 里。

### reload_permission_file

```python
server.reload_permission_file()
```

重新读取权限文件。文件不存在或内容不合法时抛出异常，已加载的权限保持不变。

## 语言与偏好

### tr

```python
server.tr(key, *args, **kwargs)
```

立即翻译，返回翻译好的文字。

- `key`：翻译键。
- `args`、`kwargs`：填进翻译模板的参数。
- `language`：指定语言，不写时使用当前语言。
- `allow_failure`：默认为 `True`，找不到翻译键时返回键本身；`False` 时抛出 `KeyError`。
- `fallback_handler`：MCDR 的语言回退规则，一般不用填写。
- **返回**：`str`。参数里有 QQ 文本对象时，返回 `QText` 或 `QMarkdown`。
- **异常**：参数类型不支持时抛出 `TypeError`，格式化失败时抛出 `ValueError`。

用法见[获取即时文本](../plugin-dev/translation.md#获取即时文本)。

### rtr

```python
server.rtr(key, *args, markdown=False, **kwargs)
```

创建延迟翻译文本，发送或展示时才决定语言。

- `markdown`：翻译模板是否为 Markdown。
- 其余参数与 [`tr`](#tr) 相同，但 `language` 不起作用，语言总是在发送或展示时决定。
- **返回**：[`QQTranslationText`](qtext.md#qqtranslationtext)。

用法见[保留延迟文本](../plugin-dev/translation.md#保留延迟文本)。

### has_translation

```python
server.has_translation(translation_key, *, language=None, no_auto_fallback=False)
```

翻译键是否有对应的翻译。

- `language`：要检查的语言，不写时使用当前语言。
- `no_auto_fallback`：`True` 时只检查这一种语言，不使用其他语言的翻译代替。

### get_preference

```python
server.get_preference(obj, **kwargs)
```

返回用户的偏好副本。用户还没有保存过偏好时，返回默认偏好。

- `obj`：`User` 或命令来源。
- `auto_add`：默认为 `False`；`True` 时把默认偏好保存给这个用户。
- `strict_type_check`：默认为 `False`；`True` 时，没有用户身份的 `User` 会抛出异常，而不是返回默认偏好。
- **返回**：[`PreferenceItem`](misc.md#用户偏好)。

### set_preference

```python
server.set_preference(obj, preference)
```

保存用户的偏好。

- `preference`：`PreferenceItem`，其他类型会抛出 `TypeError`。
- **异常**：语言不是框架已加载的语言时抛出 `ValueError`。

用法见[保存用户语言](../plugin-dev/translation.md#保存用户语言)。

### get_default_preference

```python
server.get_default_preference()
```

返回一份新的默认偏好，语言是实例当前的语言。

### reload_preference_file

```python
server.reload_preference_file()
```

重新读取偏好文件。文件格式损坏时，框架会清空它并重新保存，所以手动编辑前请先备份。

### get_botqraft_language

```python
server.get_botqraft_language()
```

返回实例配置的语言，例如 `zh_cn`。

## 实例配置

配置项见[实例配置](../quick-start/configuration.md)。

### get_botqraft_config

```python
server.get_botqraft_config()
```

返回配置的字典副本，修改它不影响实例。结果包含 `secret`，写日志前请先去掉。

### modify_botqraft_config

```python
server.modify_botqraft_config(changes)
```

修改配置，保存到文件并立即生效。

- `changes`：配置路径到新值的映射，例如 `{'http.timeout': 20.0}`。
- **异常**：配置项不存在时抛出 `KeyError`；值不合法时抛出异常。`appid`、`secret`、`advanced_console` 和 `disable_console_thread` 需要重启才能改，修改它们会抛出 `ValueError`。

### reload_botqraft_config_file

```python
server.reload_botqraft_config_file(*, log=False)
```

重新读取配置文件并立即生效。

- `log`：是否在日志里记录应用的设置。
- **返回**：配置文件缺少某些配置项时返回 `True`，这些项使用默认值。
- **异常**：文件不存在时抛出 `FileNotFoundError`；内容不合法，或改动了需要重启的配置项时，抛出 `ValueError`。

## 管理插件

在这组方法里，加载、卸载、重载和刷新都在同步执行器上进行。从异步回调里调用会抛出 `RuntimeError`，实例正在停止时抛出 `RuntimeNotReadyError`。

插件在自己的加载或卸载过程中操作其他插件时，操作会排队等待。这时方法会先返回，返回值还不能说明结果。

### get_plugin_list

```python
server.get_plugin_list()
```

返回已加载插件的 ID 列表，不含内置插件。

### get_unloaded_plugin_list

```python
server.get_unloaded_plugin_list()
```

返回插件目录里还没有加载的插件路径列表。

### get_disabled_plugin_list

```python
server.get_disabled_plugin_list()
```

返回插件目录里已禁用的插件路径列表。

### get_plugin_metadata

```python
server.get_plugin_metadata(plugin_id)
```

返回指定插件的元数据，插件不存在时返回 `None`。

### get_all_metadata

返回所有已加载插件的元数据，格式是插件 ID 到元数据的字典，包含内置插件。这是 MCDR 的方法，见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/ServerInterface.html#mcdreforged.plugin.si.server_interface.ServerInterface.get_all_metadata)。

### get_plugin_instance

返回指定插件的入口模块，插件不存在时返回 `None`。想调用另一个插件提供的函数时用它。这是 MCDR 的方法，见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/ServerInterface.html#mcdreforged.plugin.si.server_interface.ServerInterface.get_plugin_instance)。

### get_plugin_file_path

返回指定插件的文件路径，插件不存在时返回 `None`。这是 MCDR 的方法，见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/ServerInterface.html#mcdreforged.plugin.si.server_interface.ServerInterface.get_plugin_file_path)。

### get_plugin_type

返回指定插件的格式类型，插件不存在时返回 `None`。这是 MCDR 的方法，见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/ServerInterface.html#mcdreforged.plugin.si.server_interface.ServerInterface.get_plugin_type)。

### is_plugin_file_changed

指定插件的文件在加载后是否改动过，插件不存在时返回 `None`。目录插件总是返回 `True`。这是 MCDR 的方法，见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/ServerInterface.html#mcdreforged.plugin.si.server_interface.ServerInterface.is_plugin_file_changed)。

### load_plugin

```python
server.load_plugin(file_path)
```

加载一个插件。

- `file_path`：插件文件或目录的路径。
- **返回**：加载成功返回 `True`；失败或还在排队时返回 `False`。

### unload_plugin

```python
server.unload_plugin(plugin_id)
```

卸载一个插件。成功返回 `True`，失败返回 `False`；插件不存在或还在排队时返回 `None`。

### reload_plugin

```python
server.reload_plugin(plugin_id)
```

重载一个插件。返回值与 [`unload_plugin`](#unload-plugin) 相同。

### enable_plugin

```python
server.enable_plugin(file_path)
```

启用一个已禁用的插件并加载它。

- `file_path`：已禁用插件的路径，可以从 [`get_disabled_plugin_list`](#get-disabled-plugin-list) 取得。
- **返回**：与 [`load_plugin`](#load-plugin) 相同。

### disable_plugin

```python
server.disable_plugin(plugin_id)
```

卸载并禁用一个插件。返回值与 [`unload_plugin`](#unload-plugin) 相同。

### refresh_all_plugins

```python
server.refresh_all_plugins()
```

加载新插件，重载所有已加载的插件，并卸载文件已删除的插件。

### refresh_changed_plugins

```python
server.refresh_changed_plugins()
```

与 [`refresh_all_plugins`](#refresh-all-plugins) 相同，但只重载文件有改动的插件。

### manipulate_plugins

在一次操作里同时加载、卸载、重载、启用和禁用多个插件。这是 MCDR 的方法，参数见 [MCDR 文档](https://docs.mcdreforged.com/zh-cn/latest/code_references/ServerInterface.html#mcdreforged.plugin.si.server_interface.ServerInterface.manipulate_plugins)。

## 不支持的 MCDR 方法

服务接口继承自 MCDR，所以编辑器会提示下面这些方法。它们在 QQ 上没有对应的操作，调用会抛出异常。

| 方法                                                                                                              | 可以改用                                                                           |
| ----------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `say`、`tell`、`broadcast`                                                                                        | [`send`](#send)                                                                    |
| `get_mcdr_config`、`modify_mcdr_config`、`reload_config_file`                                                     | [`get_botqraft_config`](#get-botqraft-config) 等[实例配置](#实例配置)方法          |
| `get_mcdr_language`                                                                                               | [`get_botqraft_language`](#get-botqraft-language)                                  |
| `get_plugin_command_source`、`get_player_command_source`、`get_console_command_source`                            | 命令回调的 `source`，或 [`event.get_command_source()`](event.md#qqmessagereceived) |
| `stop_exit`、`set_exit_after_stop_flag`                                                                           | [`exit`](#exit)                                                                    |
| `start`、`stop`、`kill`、`restart`、`wait_until_stop`、`wait_for_start`、`is_server_running`、`is_server_startup` | 没有对应操作，BotQraft 不管理 Minecraft 服务端                                     |
| `execute`、`execute_async`                                                                                        | 执行 QQ 命令用 [`execute_command`](#execute-command)                               |
| `get_pid`、`get_server_pid`、`get_server_pid_all`、`get_server_information`、`get_server_version`                 | 没有对应操作                                                                       |
| `rcon_query`、`connect_rcon`、`disconnect_rcon`、`is_rcon_running`、`is_server_rcon_ready`                        | 没有对应操作                                                                       |
| `register_server_handler`、`register_info_filter`                                                                 | 接收 QQ 消息用[事件监听](../plugin-dev/events.md)                                  |

`server.MCDR` 是 MCDR 的标识属性，值为 `True`。
