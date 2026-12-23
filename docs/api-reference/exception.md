# 异常

```python
from botqraft.api.exception import NetworkError, NotReadyError, PassiveReplyExpiredError, PlatformError, ResultUnknownError
```

异常分两类：提交操作时当场抛出的，以及操作开始后通过 Future 报告的。处理方法见[处理提交与网络错误](../plugin-dev/reply.md#处理提交与网络错误)。

它们的继承关系如下，捕获父类也会捕获子类：

```text
RuntimeError
├── NetworkError
│   ├── PlatformError
│   │   └── MessageAlreadyDeletedError
│   ├── ResultUnknownError
│   └── GatewayError
├── RuntimeNotReadyError
│   └── NotReadyError
└── UnsupportedOperationError
ValueError
└── PassiveReplyExpiredError
```

## NetworkError

网络或平台失败，通过 Future 报告。它是下面几个异常的父类。直接抛出 `NetworkError` 时，表示操作没有完成，例如连接失败。

| 属性          | 类型            | 内容                                          |
| ------------- | --------------- | --------------------------------------------- |
| `category`    | `ErrorCategory` | 失败分类。                                    |
| `reason`      | `str`           | 英文的失败原因，用于阅读。                    |
| `http_code`   | `int`           | HTTP 状态码。                                 |
| `err_code`    | `int`           | QQ 接口的错误码，判断具体原因时用它。         |
| `code`        | `int`           | 获取访问令牌时的错误码。                      |
| `message`     | `str`           | 平台返回的错误信息。                          |
| `trace_id`    | `str`           | 平台的请求跟踪 ID，向 QQ 官方反馈问题时要用。 |
| `retry_after` | `float`         | 平台要求等待多少秒再重试。                    |

除 `category` 和 `reason` 外，其他属性没有数据时为 `None`。

```python
error.retryable
```

失败是否属于网络、临时故障或频率限制，可以考虑重试。

## PlatformError

平台明确拒绝了操作，例如没有权限或参数不对。它继承 [`NetworkError`](#networkerror)，具体原因看 `err_code`。

## MessageAlreadyDeletedError

要撤回的群消息已经撤回过。它继承 [`PlatformError`](#platformerror)，并多一个属性：

| 属性     | 类型   | 内容                                                    |
| -------- | ------ | ------------------------------------------------------- |
| `by_bot` | `bool` | `True` 表示本机器人已撤回，`False` 表示其他成员已撤回。 |

## ResultUnknownError

请求已经发出，但没有收到明确的结果，平台可能已经执行。它继承 [`NetworkError`](#networkerror)，`category` 总是 `ErrorCategory.UNKNOWN`。

```python
error.retryable
```

总是 `False`。重新提交前请先核实结果，避免重复发送。

## GatewayError

网关连接失败，继承 [`NetworkError`](#networkerror)。

| 属性          | 类型            | 内容                       |
| ------------- | --------------- | -------------------------- |
| `close_code`  | `int` 或 `None` | WebSocket 关闭码。         |
| `recoverable` | `bool`          | 是否可以建立新会话来恢复。 |

## ErrorCategory

失败分类，字符串枚举。

| 成员              | 值                | 含义                                                         |
| ----------------- | ----------------- | ------------------------------------------------------------ |
| `AUTHENTICATION`  | `authentication`  | 身份验证失败。                                               |
| `PERMISSION`      | `permission`      | 没有权限。                                                   |
| `RATE_LIMIT`      | `rate_limit`      | 请求太频繁。                                                 |
| `INVALID_REQUEST` | `invalid_request` | 请求内容不符合平台要求。                                     |
| `TRANSIENT`       | `transient`       | 平台临时故障。                                               |
| `PLATFORM`        | `platform`        | 平台拒绝，但不属于上面的分类。                               |
| `NETWORK`         | `network`         | 网络失败。                                                   |
| `UNKNOWN`         | `result_unknown`  | 结果未知，对应 [`ResultUnknownError`](#resultunknownerror)。 |

## RuntimeNotReadyError

实例当前的状态不接受这个操作，例如停止时登记命令或调度任务。当场抛出。

## NotReadyError

机器人还没有连接好，或正在停止，无法发送和查询。当场抛出，继承 [`RuntimeNotReadyError`](#runtimenotreadyerror)。

## PassiveReplyExpiredError

被动回复已经过期。群聊和 C2C 的有效期都是 60 分钟，见[在有效期内回复](../plugin-dev/reply.md#在有效期内回复)。

通常当场抛出。回复里有媒体时，如果上传完才过期，就通过 Future 报告。它继承 `ValueError`。

## UnsupportedOperationError

调用的 MCDR 方法在 QQ 上没有对应的操作，见[不支持的 MCDR 方法](server-interface.md#不支持的-mcdr-方法)。手动派发内置事件也会抛出它。
