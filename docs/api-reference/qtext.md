# 文本、媒体与翻译

发送的消息由这一页的对象构造。键盘和按钮见[键盘与按钮](keyboard.md)。

```python
from botqraft.api.qtext import QFile, QImage, QMarkdown, QText, QTextAt, QTextInput, QVideo, QVoice, rtr, tr
```

## QTextBase

所有文本消息的基类，不能直接创建，请用它的子类。

```python
QTextBase(text='', *, keyboard=None)
```

- `text`：消息文字，也可以通过 `text` 属性读取。
- `keyboard`：消息下方的[键盘](keyboard.md)。

文本之间、文本与字符串之间可以用 `+` 相加，得到一个新消息，原来的消息不变。`QText` 与 `QMarkdown` 相加，结果是 `QMarkdown`。

```python
message.append(*parts)
```

在末尾追加内容，返回消息自己。类型不支持时抛出 `TypeError`，出现第二个键盘时抛出 `ValueError`，两种情况下消息都不变。

```python
message.copy()
```

返回独立的副本，键盘也会复制。

```python
message.get_keyboard()
message.set_keyboard(keyboard)
```

读取或替换键盘。`set_keyboard(None)` 移除键盘。`set_keyboard` 返回消息自己。

```python
message.to_plain_text()
```

返回消息文字，不含键盘。Markdown 消息会保留 Markdown 标记。

```python
message.to_payload()
```

返回发给平台的消息数据，用来在本地检查内容。发送时框架会自己调用它。

## QText

普通文本消息。

```python
QText(text='', *, keyboard=None)
```

`append` 只接受字符串和 `QText`。想加入 Markdown，请用 `+`，或从 `QMarkdown` 开始。

## QMarkdown

Markdown 消息。

```python
QMarkdown(text='', *, keyboard=None)
```

- `text`：Markdown 内容，原样发送，不转义。

`append` 接受字符串、`QText` 和 `QMarkdown`。字符串和 `QText` 会转义成普通文字，`QMarkdown` 保留标记。

```python
message.format(*args, **kwargs)
```

把消息文字当作模板，像 `str.format` 一样填入 `{}` 字段，返回一个新的 `QMarkdown`。

- 字符串、数字等普通值会转义。
- `QText` 和 `QMarkdown` 保留各自的标记。
- [`QImage`](#qimage) 变成消息里的图片，可以用 `{image:208x320}` 指定宽高。本地图片必须是 PNG、JPEG、GIF 或 WebP，不超过 10 MiB，在发送时上传。
- **异常**：传入其他媒体或延迟翻译文本时抛出 `TypeError`；图片不符合要求、图片尺寸写法不对、给消息或图片字段写了不支持的格式，或出现第二个键盘时抛出 `ValueError`。

消息里有本地图片时，`to_payload()` 会抛出 `ValueError`，请直接发送。用法见[在 Markdown 里放图片](../plugin-dev/markdown.md#在-markdown-里放图片)。

## QTextAt

AT 一位群成员，继承 [`QText`](#qtext)。

```python
QTextAt(target, *, keyboard=None)
```

- `target`：[`User`](message.md#user)，或成员的 `member_openid` 字符串。
- **异常**：没有 `member_openid`，或类型不对时抛出 `TypeError`；ID 为空，或包含 `<`、`>`、`"`、`&` 和换行时抛出 `ValueError`。

QQ 目前只在 Markdown 消息里把它显示成 @，所以请放进 `QMarkdown`。用法见[提及用户](../plugin-dev/markdown.md#提及用户)。

## QTextInput

用户点击后，把文字填进输入框。继承 [`QMarkdown`](#qmarkdown)，只能用在 Markdown 消息里。

```python
QTextInput(text, *, show=None, reference=False, keyboard=None)
```

- `text`：填进输入框的文字，最多 100 个字符。
- `show`：消息里显示的文字，最多 100 个字符。`None` 时客户端显示 `text`。
- `reference`：填入时是否带上对这条消息的引用。
- **异常**：类型不对时抛出 `TypeError`，超过 100 个字符时抛出 `ValueError`。

用法见[填入输入框](../plugin-dev/markdown.md#填入输入框)。

## QMediaBase

所有媒体消息的基类，不能直接创建，请用它的子类。一条媒体消息只有媒体本身，不能与文字或键盘组合。

```python
QMediaBase(source, *, name=None)
```

- `source`：媒体来源，可以是：
  - `http://` 或 `https://` 开头的地址字符串；
  - 本地文件的 `pathlib.Path`；
  - `bytes`、`bytearray` 或 `memoryview`；
  - 可读、可 seek 的二进制流。发送完成前请保持打开。
- `name`：对方看到的文件名。内存数据和流必须填写，本地文件默认用自己的文件名。
- **异常**：来源类型不支持时抛出 `TypeError`；文件不存在、内容为空、超过 200 MiB、缺少文件名，或文件名里有路径分隔符时抛出 `ValueError`。

```python
media.url
```

来源是地址时返回这个地址，否则返回 `None`。

用法见[发送图片、视频和文件](../plugin-dev/media.md)。

## QImage

图片消息，也可以用 [`QMarkdown.format`](#qmarkdown) 放进 Markdown。

```python
QImage(source, *, name=None)
```

参数见 [`QMediaBase`](#qmediabase)。

## QVideo

视频消息。

```python
QVideo(source, *, name=None)
```

参数见 [`QMediaBase`](#qmediabase)。

## QVoice

语音消息。框架不转换音频格式，请准备好平台支持的 silk 格式。

```python
QVoice(source, *, name=None)
```

参数见 [`QMediaBase`](#qmediabase)。

## QFile

文件消息，在聊天里显示成可下载的文件。

```python
QFile(source, *, name=None)
```

参数见 [`QMediaBase`](#qmediabase)。

## tr

立即翻译，返回翻译好的文字。

```python
tr(key, *args, **kwargs)
```

与 [`server.tr`](server-interface.md#tr) 相同，但不需要 `server`。BotQraft 没有运行时抛出 `RuntimeError`。

## rtr

创建延迟翻译文本。

```python
rtr(key, *args, markdown=False, **kwargs)
```

与 [`server.rtr`](server-interface.md#rtr) 相同，但不需要 `server`。BotQraft 没有运行时抛出 `RuntimeError`。

## QQTranslationText

延迟翻译文本，由 [`rtr`](#rtr) 创建，可以像其他文本一样发送、相加、追加和附加键盘。

发送或展示时，框架才会选择语言并翻译。`str(...)`、`to_plain_text()`、`to_payload()` 和 `get_keyboard()` 会立即按当前语言翻译一次，所以请把对象原样交给发送接口。

| 属性              | 内容                      |
| ----------------- | ------------------------- |
| `translation_key` | 翻译键。                  |
| `args`、`kwargs`  | 填进翻译模板的参数。      |
| `markdown`        | 翻译模板是否为 Markdown。 |

用法见[多语言与用户偏好](../plugin-dev/translation.md)。
