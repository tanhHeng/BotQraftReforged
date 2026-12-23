# 线程、序列化、权限与偏好

这一页的工具都来自 MCDR，从 `botqraft.api` 的子模块导入。

## 线程装饰器

```python
from botqraft.api.decorator import FunctionThread, new_thread, spam_proof
```

| 名称                                                                                                                                              | 用途                                                                                                    |
| ------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| [`new_thread`](https://docs.mcdreforged.com/zh-cn/latest/code_references/decorators.html#mcdreforged.api.decorator.new_thread.new_thread)         | 让函数每次都在新的守护线程里运行。`@new_thread('线程名')` 可以指定线程名。调用后返回 `FunctionThread`。 |
| [`FunctionThread`](https://docs.mcdreforged.com/zh-cn/latest/code_references/decorators.html#mcdreforged.api.decorator.new_thread.FunctionThread) | 运行函数的线程，可以用 `join()` 等待，用 `get_return_value()` 取得函数的返回值。                        |
| [`spam_proof`](https://docs.mcdreforged.com/zh-cn/latest/code_references/decorators.html#mcdreforged.api.decorator.spam_proof.spam_proof)         | 函数正在运行时，跳过其他线程的调用。调用后返回 `bool`，表示这次有没有执行。                             |

线程需要在插件卸载时停下来，做法见[让同步工作自己停下来](../plugin-dev/tasks.md#让同步工作自己停下来)。

## 序列化

```python
from botqraft.api.utils import Serializable, deserialize, serialize
```

| 名称                                                                                                                             | 用途                                                |
| -------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------- |
| [`Serializable`](https://docs.mcdreforged.com/zh-cn/latest/code_references/utils.html#mcdreforged.utils.serializer.Serializable) | 用类型注解声明字段的数据类，可以与字典互相转换。    |
| [`serialize`](https://docs.mcdreforged.com/zh-cn/latest/code_references/utils.html#mcdreforged.utils.serializer.serialize)       | `serialize(obj)` 把对象转换成可以写进 JSON 的数据。 |
| [`deserialize`](https://docs.mcdreforged.com/zh-cn/latest/code_references/utils.html#mcdreforged.utils.serializer.deserialize)   | `deserialize(data, cls)` 按类型把数据恢复成对象。   |

例子见[使用公开序列化工具](../plugin-dev/data.md#使用公开序列化工具)。

## 权限等级

```python
from botqraft.api.types import PermissionLevel, PermissionLevelItem
```

`PermissionLevel` 列出全部等级，成员的值就是等级数字：

| 成员     | 数字 | 名称     |
| -------- | ---- | -------- |
| `GUEST`  | 0    | `guest`  |
| `USER`   | 1    | `user`   |
| `HELPER` | 2    | `helper` |
| `ADMIN`  | 3    | `admin`  |
| `OWNER`  | 4    | `owner`  |

`PermissionLevel.from_value(value)` 把数字或名称转换成 `PermissionLevelItem`，不合法时抛出异常；`PermissionLevel.get_level(value)` 不合法时返回 `None`。

`PermissionLevelItem` 表示一个等级，有 `name` 和 `level` 两个属性。

QQ 群成员默认对应哪个等级，见[了解权限优先级](../plugin-dev/permissions.md#了解权限优先级)。

## 用户偏好

```python
from botqraft.api.types import PreferenceItem
```

`PreferenceItem` 是用户的偏好，目前只有 `language` 一个字段，例如 `zh_cn`。

用 [`get_preference`](server-interface.md#get-preference) 取得副本，修改后用 [`set_preference`](server-interface.md#set-preference) 保存。
