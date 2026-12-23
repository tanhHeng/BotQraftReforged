---
outline: [2, 3]
---

# API 参考

这里列出插件能用的全部公开接口：有哪些方法、参数怎么填、返回什么、会抛出哪些异常。

第一次写插件，请从[插件开发](../plugin-dev/index.md)开始。这一部分适合在写代码时查阅。

## 按用途查找

- [服务接口](server-interface.md)：`server` 的全部方法。
- [命令](command.md)：命令来源 `source`、参数节点和构建器。
- [事件](event.md)：内置事件，以及收到的消息和交互事件。
- [消息、用户与会话](message.md)：消息字段、用户、发送目标和发送回执。
- [文本、媒体与翻译](qtext.md)：构造要发送的消息。
- [键盘与按钮](keyboard.md)：消息下面的按钮。
- [交互数据](interaction.md)：按钮点击带来的数据。
- [查询结果](query.md)：用户资料、群资料和群公告。
- [异常](exception.md)：失败时的异常和错误信息。
- [线程、序列化、权限与偏好](misc.md)：MCDR 提供的工具。

## 阅读说明

- 签名里 `*` 后面的参数只能用关键字传入。
- 返回 `Future` 的方法默认不等待结果。怎么取得结果，见[确认发送结果](../plugin-dev/reply.md#确认发送结果)。
- 一部分接口直接来自 MCDR，说明里会链接到 [MCDR 的代码参考](https://docs.mcdreforged.com/zh-cn/latest/code_references/index.html)。

## 按名称查找

接口都从 `botqraft.api` 的子模块导入，`botqraft.api` 本身不导出任何名字。`botqraft.api.all` 汇总了下面全部名字，方便一次导入。

### botqraft.api.command

命令来源、命令节点和构建器。

| 名称                                            | 用途                                 |
| ----------------------------------------------- | ------------------------------------ |
| [`QQCommandSource`](command.md#qqcommandsource) | 命令的来源，用来回复和读取用户信息。 |
| [`SimpleCommandBuilder`](command.md#命令构建器) | 用路径注册命令。                     |
| [`NodeDefinition`](command.md#命令构建器)       | 调整构建器里的节点。                 |
| [`Requirements`](command.md#命令构建器)         | 现成的执行条件。                     |
| [`Literal`](command.md#命令节点)                | 固定的词。                           |
| [`Text`](command.md#命令节点)                   | 不含空格的文字参数。                 |
| [`QuotableText`](command.md#命令节点)           | 可以加引号的文字参数。               |
| [`GreedyText`](command.md#命令节点)             | 剩下的全部文字。                     |
| [`Number`](command.md#命令节点)                 | 整数或小数参数。                     |
| [`Integer`](command.md#命令节点)                | 整数参数。                           |
| [`Float`](command.md#命令节点)                  | 小数参数。                           |
| [`Boolean`](command.md#命令节点)                | 布尔参数。                           |
| [`Enumeration`](command.md#命令节点)            | 枚举参数。                           |
| [`CountingLiteral`](command.md#命令节点)        | 记录出现次数的固定词。               |
| [`ArgumentNode`](command.md#命令节点)           | 参数节点的基类。                     |
| [`AbstractNode`](command.md#命令节点)           | 所有节点的基类。                     |
| [`CommandContext`](command.md#解析结果)         | 命令解析出的参数。                   |
| [`ParseResult`](command.md#解析结果)            | 参数节点的解析结果。                 |
| [`command_builder_utils`](command.md#解析结果)  | 编写参数节点的工具函数。             |
| [`CommandErrorBase`](command.md#命令异常)       | 所有命令异常的基类。                 |
| [`IllegalNodeOperation`](command.md#命令异常)   | 节点不支持这个操作。                 |
| [`CommandError`](command.md#命令异常)           | 执行命令时的异常基类。               |
| [`UnknownCommand`](command.md#命令异常)         | 命令不完整。                         |
| [`UnknownArgument`](command.md#命令异常)        | 有无法匹配的参数。                   |
| [`UnknownRootArgument`](command.md#命令异常)    | 命令根无法匹配。                     |
| [`RequirementNotMet`](command.md#命令异常)      | 不满足执行条件。                     |
| [`CommandSyntaxError`](command.md#命令异常)     | 输入格式错误的基类。                 |
| [`IllegalArgument`](command.md#命令异常)        | 参数解析错误的基类。                 |
| [`LiteralNotMatch`](command.md#命令异常)        | 固定的词不匹配。                     |
| [`AbstractOutOfRange`](command.md#命令异常)     | 超出范围的异常基类。                 |
| [`NumberOutOfRange`](command.md#命令异常)       | 数字超出范围。                       |
| [`TextLengthOutOfRange`](command.md#命令异常)   | 文字长度超出范围。                   |
| [`InvalidNumber`](command.md#命令异常)          | 不是数字。                           |
| [`InvalidInteger`](command.md#命令异常)         | 不是整数。                           |
| [`InvalidFloat`](command.md#命令异常)           | 不是小数。                           |
| [`InvalidBoolean`](command.md#命令异常)         | 不是布尔值。                         |
| [`InvalidEnumeration`](command.md#命令异常)     | 不是枚举的成员名。                   |
| [`EmptyText`](command.md#命令异常)              | 文字为空。                           |
| [`IllegalEscapesUsage`](command.md#命令异常)    | 转义写法不对。                       |
| [`UnclosedQuotedString`](command.md#命令异常)   | 引号没有成对。                       |

### botqraft.api.event

事件定义和从 QQ 收到的事件。

| 名称                                              | 用途               |
| ------------------------------------------------- | ------------------ |
| [`PluginEvents`](event.md#pluginevents)           | 全部内置事件。     |
| [`QQEvent`](event.md#qqevent)                     | 从 QQ 收到的事件。 |
| [`QQMessageReceived`](event.md#qqmessagereceived) | 收到的消息。       |
| [`QQInteraction`](event.md#qqinteraction)         | 按钮点击等交互。   |
| [`Event`](event.md#event)                         | 内置事件的类型。   |
| [`LiteralEvent`](event.md#自定义事件)             | 自定义事件。       |
| [`PluginEvent`](event.md#自定义事件)              | 所有事件的基类。   |
| [`EventListener`](event.md#自定义事件)            | 已注册的监听器。   |

### botqraft.api.decorator

装饰器。

| 名称                                              | 用途                         |
| ------------------------------------------------- | ---------------------------- |
| [`qq_event_listener`](event.md#qq-event-listener) | 注册事件监听器。             |
| [`event_listener`](event.md#event-listener)       | `qq_event_listener` 的别名。 |
| [`new_thread`](misc.md#线程装饰器)                | 在新线程里运行函数。         |
| [`FunctionThread`](misc.md#线程装饰器)            | `new_thread` 返回的线程。    |
| [`spam_proof`](misc.md#线程装饰器)                | 跳过同时进行的重复调用。     |

### botqraft.api.qtext

文本、媒体、翻译和键盘。

| 名称                                                             | 用途                     |
| ---------------------------------------------------------------- | ------------------------ |
| [`QText`](qtext.md#qtext)                                        | 普通文本。               |
| [`QMarkdown`](qtext.md#qmarkdown)                                | Markdown 文本。          |
| [`QTextAt`](qtext.md#qtextat)                                    | AT 群成员。              |
| [`QTextInput`](qtext.md#qtextinput)                              | 点击后填入输入框的文字。 |
| [`QTextBase`](qtext.md#qtextbase)                                | 文本消息的基类。         |
| [`QImage`](qtext.md#qimage)                                      | 图片。                   |
| [`QVideo`](qtext.md#qvideo)                                      | 视频。                   |
| [`QVoice`](qtext.md#qvoice)                                      | 语音。                   |
| [`QFile`](qtext.md#qfile)                                        | 文件。                   |
| [`QMediaBase`](qtext.md#qmediabase)                              | 媒体消息的基类。         |
| [`tr`](qtext.md#tr)                                              | 立即翻译。               |
| [`rtr`](qtext.md#rtr)                                            | 创建延迟翻译文本。       |
| [`QQTranslationText`](qtext.md#qqtranslationtext)                | 延迟翻译文本。           |
| [`QKeyboardCustom`](keyboard.md#qkeyboardcustom)                 | 自己排列按钮的键盘。     |
| [`QKeyboardTemplate`](keyboard.md#qkeyboardtemplate)             | 使用平台模板的键盘。     |
| [`QKeyboardBase`](keyboard.md#qkeyboardbase)                     | 键盘的基类。             |
| [`QKeyboardButton`](keyboard.md#qkeyboardbutton)                 | 按钮。                   |
| [`QKeyboardRenderData`](keyboard.md#qkeyboardrenderdata)         | 按钮的文字和样式。       |
| [`QKeyboardAction`](keyboard.md#qkeyboardaction)                 | 按钮动作。               |
| [`QKeyboardActionJump`](keyboard.md#qkeyboardactionjump)         | 跳转动作。               |
| [`QKeyboardActionCallback`](keyboard.md#qkeyboardactioncallback) | 回调动作。               |
| [`QKeyboardActionCommand`](keyboard.md#qkeyboardactioncommand)   | 命令动作。               |
| [`QKeyboardPermission`](keyboard.md#qkeyboardpermission)         | 谁能点击按钮。           |
| [`QKeyboardModal`](keyboard.md#qkeyboardmodal)                   | 点击后的确认弹窗。       |
| [`QKeyboardActionType`](keyboard.md#qkeyboardactiontype)         | 动作类型。               |
| [`QKeyboardPermissionType`](keyboard.md#qkeyboardpermissiontype) | 点击权限类型。           |

### botqraft.api.types

服务接口、消息数据、查询结果和交互数据。

| 名称                                                                     | 用途                     |
| ------------------------------------------------------------------------ | ------------------------ |
| [`QQPluginServerInterface`](server-interface.md#qqpluginserverinterface) | 绑定了插件的服务接口。   |
| [`QQServerInterface`](server-interface.md#qqserverinterface)             | 实例级的服务接口。       |
| [`User`](message.md#user)                                                | 用户。                   |
| [`MentionedUser`](message.md#mentioneduser)                              | 消息里 AT 到的用户。     |
| [`Group`](message.md#group)                                              | 群聊会话。               |
| [`C2C`](message.md#c2c)                                                  | 私聊会话。               |
| [`Scene`](message.md#scene)                                              | 会话场景。               |
| [`MemberRole`](message.md#memberrole)                                    | 群成员角色。             |
| [`QQMessageReceivedData`](message.md#qqmessagereceiveddata)              | 收到的消息内容。         |
| [`MessageScene`](message.md#messagescene)                                | 消息的来源和索引。       |
| [`MessageAttachment`](message.md#messageattachment)                      | 附件。                   |
| [`ARKData`](message.md#arkdata)                                          | 卡片内容。               |
| [`MsgElement`](message.md#msgelement)                                    | 消息元素。               |
| [`MessageType`](message.md#messagetype)                                  | 消息类型。               |
| [`MessageSceneSource`](message.md#messagescenesource)                    | 消息的场景来源。         |
| [`AttachmentContentType`](message.md#attachmentcontenttype)              | 附件类型。               |
| [`ARKType`](message.md#arktype)                                          | 卡片类型。               |
| [`QQMessageReceipt`](message.md#qqmessagereceipt)                        | 发送回执。               |
| [`QQMessageReceiptData`](message.md#qqmessagereceiptdata)                | 发送响应的内容。         |
| [`MessageExtInfo`](message.md#messageextinfo)                            | 发送响应的扩展信息。     |
| [`UserInfo`](query.md#userinfo)                                          | 用户资料。               |
| [`GroupInfo`](query.md#groupinfo)                                        | 群资料。                 |
| [`GroupBotState`](query.md#groupbotstate)                                | 机器人在群里的状态。     |
| [`BotPermissionItem`](query.md#botpermissionitem)                        | 机器人的一项管理员权限。 |
| [`GroupAnnouncementPage`](query.md#groupannouncementpage)                | 一页群公告。             |
| [`GroupAnnouncement`](query.md#groupannouncement)                        | 一条群公告。             |
| [`QQInteractionData`](interaction.md#qqinteractiondata)                  | 一次交互。               |
| [`InteractionData`](interaction.md#interactiondata)                      | 交互的具体内容。         |
| [`InteractionResolved`](interaction.md#interactionresolved)              | 按钮、反馈或授权的数据。 |
| [`InteractionMessageScene`](interaction.md#interactionmessagescene)      | 消息反馈的附加信息。     |
| [`AuthorizeData`](interaction.md#authorizedata)                          | 授权操作的数据。         |
| [`InteractionType`](interaction.md#interactiontype)                      | 交互类型。               |
| [`InteractionScene`](interaction.md#interactionscene)                    | 交互发生的场景。         |
| [`InteractionChatType`](interaction.md#interactionchattype)              | 会话类型的数字代码。     |
| [`FeedbackOption`](interaction.md#feedbackoption)                        | 消息反馈的选项。         |
| [`InteractionAction`](interaction.md#interactionaction)                  | 故事集的操作。           |
| [`AuthorizeScene`](interaction.md#authorizescene)                        | 在哪里操作授权。         |
| [`AuthorizeScope`](interaction.md#authorizescope)                        | 授权范围。               |
| [`PermissionLevel`](misc.md#权限等级)                                    | 全部权限等级。           |
| [`PermissionLevelItem`](misc.md#权限等级)                                | 一个权限等级。           |
| [`PreferenceItem`](misc.md#用户偏好)                                     | 用户偏好。               |

### botqraft.api.exception

异常和失败分类。

| 名称                                                                    | 用途                  |
| ----------------------------------------------------------------------- | --------------------- |
| [`NetworkError`](exception.md#networkerror)                             | 网络或平台失败。      |
| [`PlatformError`](exception.md#platformerror)                           | 平台明确拒绝。        |
| [`MessageAlreadyDeletedError`](exception.md#messagealreadydeletederror) | 消息已经撤回过。      |
| [`ResultUnknownError`](exception.md#resultunknownerror)                 | 结果未知。            |
| [`GatewayError`](exception.md#gatewayerror)                             | 网关连接失败。        |
| [`ErrorCategory`](exception.md#errorcategory)                           | 失败分类。            |
| [`RuntimeNotReadyError`](exception.md#runtimenotreadyerror)             | 实例状态不接受操作。  |
| [`NotReadyError`](exception.md#notreadyerror)                           | 机器人还没有连接好。  |
| [`PassiveReplyExpiredError`](exception.md#passivereplyexpirederror)     | 被动回复已经过期。    |
| [`UnsupportedOperationError`](exception.md#unsupportedoperationerror)   | QQ 上没有对应的操作。 |

### botqraft.api.utils

序列化工具。

| 名称                             | 用途                         |
| -------------------------------- | ---------------------------- |
| [`Serializable`](misc.md#序列化) | 可以与字典互相转换的数据类。 |
| [`serialize`](misc.md#序列化)    | 把对象转换成数据。           |
| [`deserialize`](misc.md#序列化)  | 把数据恢复成对象。           |
