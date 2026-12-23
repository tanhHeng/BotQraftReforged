# 命令

命令来源是 BotQraft 自己的类型，命令节点和构建器直接使用 MCDR 的实现。

```python
from botqraft.api.command import CommandContext, GreedyText, Integer, Literal, QQCommandSource, SimpleCommandBuilder
```

入门用法见[注册命令](../plugin-dev/commands.md)和[命令树](../plugin-dev/command-tree.md)。

## QQCommandSource

命令的来源，对应一条真实收到的 QQ 消息。命令回调的第一个参数就是它；在事件回调里，用 [`event.get_command_source()`](event.md#qqmessagereceived) 取得。

| 属性               | 类型                                                        | 内容                                                           |
| ------------------ | ----------------------------------------------------------- | -------------------------------------------------------------- |
| `user`             | [`User`](message.md#user)                                   | 发送消息的用户。                                               |
| `scene`            | `str`                                                       | 会话场景，`group` 或 `c2c`。                                   |
| `conversation`     | `str`                                                       | 会话 OpenID。                                                  |
| `target`           | [`Group`](message.md#group) 或 [`C2C`](message.md#c2c)      | 当前会话，可以传给 [`server.send`](server-interface.md#send)。 |
| `msg_id`           | `str`                                                       | 官方消息 ID。                                                  |
| `message_data`     | [`QQMessageReceivedData`](message.md#qqmessagereceiveddata) | 消息内容。                                                     |
| `message_received` | [`QQMessageReceived`](event.md#qqmessagereceived)           | 收到的消息事件。                                               |

```python
source.target
```

每次读取都返回一个新的目标对象，可以保存下来，以后再发送。

```python
source.reply(message, *, refer_msg=None, suggestions=None, return_future=False)
```

回复这条消息，参数与 [`server.reply`](server-interface.md#reply) 相同。

```python
source.reply_private(message, *, suggestions=None, return_future=False)
```

私聊回复发送者，参数与 [`server.reply_private`](server-interface.md#reply-private) 相同。

```python
source.get_permission_level()
source.has_permission(level)
source.has_permission_higher_than(level)
```

返回当前权限等级，或判断等级是否达到、高于 `level`。每次调用都会重新计算。

```python
source.get_preference()
```

返回用户的[偏好](misc.md#用户偏好)副本。

```python
source.preferred_language_context()
```

返回一个上下文管理器，在 `with` 里使用用户偏好的语言翻译。请在 `await` 之前退出，否则会抛出 `RuntimeError`。

```python
source.get_server()
```

返回所属实例的 [`QQServerInterface`](server-interface.md#qqserverinterface)。

`is_player` 和 `is_console` 继承自 MCDR，对 `QQCommandSource` 都是 `False`。

## 命令节点

节点组成命令树。参数节点解析成功后，用节点名从 [`CommandContext`](#解析结果) 里取值。

| 节点                                                                                                                                                  | 接收的输入                                                 |
| ----------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| [`Literal`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.basic.Literal)                   | 固定的词，可以有多个写法。                                 |
| [`Text`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.Text)                     | 一段不含空格的文字。                                       |
| [`QuotableText`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.QuotableText)     | 一段文字，用引号包起来时可以有空格。                       |
| [`GreedyText`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.GreedyText)         | 剩下的全部文字，放在命令末尾。                             |
| [`Number`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.Number)                 | 整数或小数。                                               |
| [`Integer`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.Integer)               | 整数。                                                     |
| [`Float`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.Float)                   | 小数。                                                     |
| [`Boolean`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.Boolean)               | `true` 或 `false`，不区分大小写。                          |
| [`Enumeration`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.arguments.Enumeration)       | 枚举类的成员名。                                           |
| [`CountingLiteral`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.special.CountingLiteral) | 固定的词，并记录它出现的次数。                             |
| [`ArgumentNode`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.basic.ArgumentNode)         | 参数节点的基类，编写自己的参数类型时继承它。               |
| [`AbstractNode`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.nodes.basic.AbstractNode)         | 所有节点的基类，提供 `then`、`runs` 和 `requires` 等方法。 |

## 命令构建器

| 名称                                                                                                                                                    | 用途                                                        |
| ------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| [`SimpleCommandBuilder`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.tools.SimpleCommandBuilder) | 用 `/echo <text>` 这样的路径注册命令。                      |
| [`NodeDefinition`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.tools.NodeDefinition)             | `builder.arg` 和 `builder.literal` 的返回值，用来调整节点。 |
| [`Requirements`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.tools.Requirements)                 | 现成的 `requires` 条件，例如检查权限或参数是否存在。        |

`Requirements.is_player()` 和 `Requirements.is_console()` 在 QQ 上总是不满足。限制命令场景请用 [`register_command`](server-interface.md#register-command) 的 `scope`。

## 解析结果

[`CommandContext`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.common.CommandContext) 是命令回调的第二个参数，用法与字典相同，例如 `context['text']`。它还记录了来源和完整的命令文本。

`ParseResult` 和 `command_builder_utils` 用于编写自己的参数节点。`ParseResult(value, char_read)` 表示解析出的值和读取的字符数；`command_builder_utils` 提供 `get_element`、`get_int` 和 `get_float` 等读取函数。

## 命令异常

用户输入有误时，框架会捕获这些异常，并把错误提示回复给用户。通常只有编写自己的参数节点，或用节点的 `on_error` 自定义提示时，才会用到它们。

| 异常                                                                                                                                                        | 含义                                   |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| `CommandErrorBase`                                                                                                                                          | 所有命令异常的基类。                   |
| `IllegalNodeOperation`                                                                                                                                      | 节点不支持这个操作。                   |
| [`CommandError`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.CommandError)                 | 执行命令时的异常基类。                 |
| [`UnknownCommand`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.UnknownCommand)             | 命令不完整，停在了没有回调的节点。     |
| [`UnknownArgument`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.UnknownArgument)           | 有无法匹配的参数。                     |
| `UnknownRootArgument`                                                                                                                                       | 命令根无法匹配。                       |
| [`RequirementNotMet`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.RequirementNotMet)       | 不满足 `requires` 条件，或场景不允许。 |
| [`CommandSyntaxError`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.CommandSyntaxError)     | 输入格式错误的基类。                   |
| [`IllegalArgument`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.IllegalArgument)           | 参数解析错误的基类。                   |
| `LiteralNotMatch`                                                                                                                                           | 固定的词不匹配。                       |
| [`AbstractOutOfRange`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.AbstractOutOfRange)     | 超出范围的异常基类。                   |
| [`NumberOutOfRange`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.NumberOutOfRange)         | 数字超出范围。                         |
| [`TextLengthOutOfRange`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.TextLengthOutOfRange) | 文字长度超出范围。                     |
| [`InvalidNumber`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.InvalidNumber)               | 不是数字。                             |
| [`InvalidInteger`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.InvalidInteger)             | 不是整数。                             |
| [`InvalidFloat`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.InvalidFloat)                 | 不是小数。                             |
| [`InvalidBoolean`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.InvalidBoolean)             | 不是布尔值。                           |
| [`InvalidEnumeration`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.InvalidEnumeration)     | 不是枚举的成员名。                     |
| [`EmptyText`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.EmptyText)                       | 文字为空。                             |
| [`IllegalEscapesUsage`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.IllegalEscapesUsage)   | 引号文字里的转义写法不对。             |
| [`UnclosedQuotedString`](https://docs.mcdreforged.com/zh-cn/latest/code_references/command.html#mcdreforged.command.builder.exception.UnclosedQuotedString) | 引号没有成对。                         |
