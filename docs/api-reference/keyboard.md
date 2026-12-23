# 键盘与按钮

键盘挂在文本消息下面，由一行行按钮组成。完整例子见[按钮：键盘与点击响应](../plugin-dev/interactions.md)。

```python
from botqraft.api.qtext import (
    QKeyboardActionCallback, QKeyboardActionCommand, QKeyboardActionJump, QKeyboardButton,
    QKeyboardCustom, QKeyboardModal, QKeyboardPermission, QKeyboardPermissionType, QKeyboardRenderData,
)
```

## 共同规则

- 每个构造参数都是同名的属性，可以直接读取。
- 每个 `set_*` 方法替换对应的属性，返回对象自己，可以连着调用。可选参数传 `None` 表示不设置。
- 类型不对时抛出 `TypeError`，值不符合要求时抛出 `ValueError`，对象保持不变。

键盘、按钮和它们的组成部分都有这两个方法：

```python
item.copy()
item.to_payload()
```

`copy` 返回独立的副本。`to_payload` 返回发给平台的数据，用来在本地检查内容。

## QKeyboardBase

[`QKeyboardCustom`](#qkeyboardcustom) 和 [`QKeyboardTemplate`](#qkeyboardtemplate) 的基类，不能直接创建。它只有[共同规则](#共同规则)里的两个方法：

```python
keyboard.copy()
keyboard.to_payload()
```

## QKeyboardCustom

自己排列按钮的键盘。

```python
QKeyboardCustom(rows=None)
```

- `rows`：按钮行的列表，每一行是 [`QKeyboardButton`](#qkeyboardbutton) 的列表。整个键盘里，按钮的 `id` 不能重复。

```python
keyboard.set_rows(value)
```

## QKeyboardTemplate

使用平台上的键盘模板。

```python
QKeyboardTemplate(id)
```

- `id`：模板 ID，非空字符串。

```python
keyboard.set_id(value)
```

## QKeyboardButton

一个按钮。

```python
QKeyboardButton(id=None, render_data=None, action=None, group_id=None)
```

- `id`：按钮 ID。用户点击回调按钮后，从交互数据的 `button_id` 读取。
- `render_data`：按钮的文字和样式，[`QKeyboardRenderData`](#qkeyboardrenderdata)。
- `action`：点击后的动作，[`QKeyboardAction`](#qkeyboardaction) 或它的子类。
- `group_id`：平台的按钮分组 ID。

```python
button.set_id(value)
button.set_render_data(value)
button.set_action(value)
button.set_group_id(value)
```

## QKeyboardRenderData

按钮的文字和样式。

```python
QKeyboardRenderData(label=None, visited_label=None, style=None)
```

- `label`：按钮文字，最多 10 个字符。
- `visited_label`：点击后的按钮文字。
- `style`：样式，可以填 0、1、3 或 4。0 是灰色线框，1 是蓝色线框。

```python
render_data.set_label(value)
render_data.set_visited_label(value)
render_data.set_style(value)
```

## QKeyboardAction

点击按钮后的动作。通常直接用三个子类：[`QKeyboardActionJump`](#qkeyboardactionjump)、[`QKeyboardActionCallback`](#qkeyboardactioncallback) 和 [`QKeyboardActionCommand`](#qkeyboardactioncommand)。

```python
QKeyboardAction(type=QKeyboardActionType.JUMP, permission=None, data=None, unsupport_tips=None, enter=None, reply=None, anchor=None, modal=None)
```

- `type`：[`QKeyboardActionType`](#qkeyboardactiontype)。子类的类型是固定的。
- `permission`：谁能点击，[`QKeyboardPermission`](#qkeyboardpermission)。`None` 表示所有人。
- `data`：动作的内容，含义由动作类型决定。回调和命令动作必填。
- `unsupport_tips`：客户端不支持这个动作时显示的提示。
- `enter`：命令按钮专用，点击后是否直接发送。平台说明只在单聊里可用。
- `reply`：命令按钮专用，发出的命令是否引用键盘所在的消息。
- `anchor`：命令按钮专用。`1` 表示打开手机 QQ 的选图器，设置后平台会忽略 `enter`。仅限手机端单聊。
- `modal`：点击后的确认弹窗，[`QKeyboardModal`](#qkeyboardmodal)。

```python
action.set_type(value)
action.set_permission(value)
action.set_data(value)
action.set_unsupport_tips(value)
action.set_enter(value)
action.set_reply(value)
action.set_anchor(value)
action.set_modal(value)
```

## QKeyboardActionJump

跳转按钮，点击后打开 `data` 里的地址或小程序。

```python
QKeyboardActionJump(data=None, **kwargs)
```

`kwargs` 是 [`QKeyboardAction`](#qkeyboardaction) 除 `type` 以外的参数。

## QKeyboardActionCallback

回调按钮，点击后平台推送一个 [`QQInteraction`](event.md#qqinteraction) 事件。

```python
QKeyboardActionCallback(data, **kwargs)
```

- `data`：从交互数据的 `button_data` 读取。
- `kwargs`：[`QKeyboardAction`](#qkeyboardaction) 除 `type` 以外的参数。

## QKeyboardActionCommand

命令按钮，点击后在输入框填入 `@机器人` 和 `data`。

```python
QKeyboardActionCommand(data, **kwargs)
```

- `data`：命令文本，例如 `/echo Hello`。
- `kwargs`：[`QKeyboardAction`](#qkeyboardaction) 除 `type` 以外的参数。

## QKeyboardPermission

谁能点击按钮。它只控制点击，命令的执行权限要在[命令节点](../plugin-dev/permissions.md#检查执行权限)上检查。

```python
QKeyboardPermission(type=QKeyboardPermissionType.ALL, specify_user_ids=None)
```

- `type`：[`QKeyboardPermissionType`](#qkeyboardpermissiontype)。创建后不能换成其他类型，需要时请新建一个对象。
- `specify_user_ids`：用户 ID 的非空列表，只在 `SPECIFY` 时填写。

```python
permission.set_type(value)
permission.set_specify_user_ids(value)
```

## QKeyboardModal

点击按钮后的确认弹窗。

```python
QKeyboardModal(content=None, confirm_text=None, cancel_text=None)
```

- `content`：弹窗文字，最多 40 个字符，不能包含网址。
- `confirm_text`：确认按钮的文字，最多 4 个字符。
- `cancel_text`：取消按钮的文字，最多 4 个字符。

```python
modal.set_content(value)
modal.set_confirm_text(value)
modal.set_cancel_text(value)
```

## QKeyboardActionType

按钮动作类型，整数枚举。

| 成员       | 值  | 含义                     |
| ---------- | --- | ------------------------ |
| `JUMP`     | `0` | 跳转。                   |
| `CALLBACK` | `1` | 回调，推送交互事件。     |
| `COMMAND`  | `2` | 命令，把文字填进输入框。 |

## QKeyboardPermissionType

按钮的点击权限，整数枚举。

| 成员      | 值  | 含义           |
| --------- | --- | -------------- |
| `SPECIFY` | `0` | 仅指定的用户。 |
| `ADMIN`   | `1` | 仅管理员。     |
| `ALL`     | `2` | 所有人。       |
