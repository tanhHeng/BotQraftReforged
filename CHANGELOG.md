# v0.1.0

> [!NOTE]
> 这是 BotQraft 的首个正式版本。在 1.0 之前，小版本更新可能包含不兼容的改动，升级前请先阅读升级须知。有任何问题请提交 [issue](https://github.com/tanhHeng/BotQraftReforged/issues)。

## 概览

- 直接连接官方 QQ 机器人，支持群聊和 C2C 私聊
- 沿用 MCDReforged 的插件和命令系统，**不需要 Minecraft 服务端**
- 需要 Python 3.11 或以上，使用 `python -m pip install botqraft` 安装
- 完整文档：<https://botqraft.tanh.moe/>

## News

### 消息

- 回复收到的消息，或主动发送到指定的群和私聊；支持引用和撤回消息
- 发送文本、Markdown、图片、视频、语音和文件；Markdown 中可以嵌入图片，发送时自动上传
- 为消息添加按钮并处理点击，或附带建议的提问
- 查询用户和群的信息

### 插件

- 支持单文件、目录和压缩插件，运行时可以加载、卸载和重载
- `botqraft pack` 将目录插件打包为 `.botqraft` 文件，也支持 `.pyz`
- 使用命令树或 `SimpleCommandBuilder` 注册命令，并登记到 QQ 的指令面板
- 支持权限等级、多语言翻译和用户语言偏好
- 提供 Echo 和今日人品两个示例插件，见源码仓库的 [`example_plugins/`](https://github.com/tanhHeng/BotQraftReforged/tree/main/example_plugins)

### 命令行

- `botqraft init` 创建实例，`botqraft start` 启动机器人
- `botqraft fetch-official-docs` 将 QQ 官方文档导出为 Markdown，需要先安装 `botqraft[docs]`

## 升级须知

> [!IMPORTANT]
> 请务必仔细阅读升级须知，以避免潜在风险

### 注意

- BotQraft 依赖 MCDReforged 2.16.x（`>=2.16.0,<2.17`）。同一个 Python 环境中装有其他系列的 MCDR 时，安装会替换它，请使用虚拟环境隔开
- Markdown、主动消息等功能取决于机器人账号的平台权限
- 此前从源码安装并打包过插件的，请将 `.mcdr` 后缀**手动修改**为 `.botqraft`；框架会忽略 `.mcdr` 文件
