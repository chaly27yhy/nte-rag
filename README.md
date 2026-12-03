# 异环 RAG 知识助手

在 Windows 上用中文查《异环》（Neverness to Everness，NTE）的角色资料、弧盘效果和国服公告。助手先检索本机的中文知识库，再由你选择的云端或本地模型根据资料整理答案。跳过模型配置也能直接查看资料和出处。

**[下载 Windows 便携版（ZIP）](https://github.com/chaly27yhy/nte-rag/releases/latest/download/NTE-RAG-onedir.zip)** · [发行说明与单文件版](https://github.com/chaly27yhy/nte-rag/releases/latest) · [项目主页](https://chaly27yhy.github.io/nte-rag/) · [English](README.en.md)

适用于 Windows 10 / 11，无需另装 Python。完整解压后得到 `NTE-RAG\` 文件夹，保留其中的 `_internal`，双击同一文件夹里的 `NTE-RAG.exe` 即可运行。

第一次打开时，可以在向导中选「以后再说」，关闭「本次允许联网补查」。问一句「薄荷的生日是哪天？」，第一条本地资料就会显示「6 月 1 日」。打开下方来源卡片里的网址，就能核对角色图鉴。

![v1.1.1 问答页。未配置模型、关闭联网补查时，第一条结果显示薄荷的生日为 6 月 1 日，并列出图鉴网址。](docs/screenshots/02-chat-dark.png)

<details>
<summary>查看更多界面截图</summary>

在「设置」可以切换深色、浅色或跟随系统的主题，也可以选用本机图片作为壁纸。

| 配置向导 | 浅色问答 |
| --- | --- |
| ![配置向导第一步，选择模型服务商](docs/screenshots/01-first-run.png) | ![浅色主题下的同一条生日查询](docs/screenshots/03-chat-light.png) |
| **知识库** | **自动更新** |
| ![知识库中的条目和原始资料](docs/screenshots/04-knowledge-base.png) | ![自动更新状态和主题列表](docs/screenshots/05-auto-update.png) |
| **设置** | **关于** |
| ![设置页的模型服务配置](docs/screenshots/06-settings.png) | ![关于页的项目与资料说明](docs/screenshots/07-about.png) |

</details>

## 使用说明

### 接入自己的模型

1. 在首次配置向导或「设置」中选择服务商。预设包括 DeepSeek、通义千问等云端服务，也支持本机的 Ollama、LM Studio、vLLM 和自定义端点。
2. 按所选服务填写 API Key。如用本机模型，先启动本机的模型服务并载入模型。
3. 点「拉取可用模型」，选好模型后点「测试连接」，然后保存。以后可以从「设置」重新打开向导。

回答中的 `[1]` 等有效编号对应下方的来源卡片，点开网址即可核对原文。模型没有给出有效引用编号时，界面会单独列出检索到的候选资料。跳过模型配置时，程序使用「本地资料直出」模式，直接列出知识条目或文本片段。

### 联网补查和更新资料

- **补查一个问题。** 聊天框的「本次允许联网补查」只影响下一条提问。开启后，本地证据不足时程序会自动搜索，抓取并保存通过筛选的页面。「设置」里的「默认允许联网补查」决定聊天框的默认选项。
- **跟踪一个主题。** 在「自动更新」添加关键词，点「立即更新」，或开启「启用定时更新」。也可以勾选具体站点后点「抓取选中数据源」。该页会显示新增资料和抓取失败的原因。
- **配置搜索服务。** 在「设置」选择博查等搜索服务，填写对应的 Key 后点「测试搜索」。启用免 Key 备用源时，程序可以尝试 DuckDuckGo 或必应，能否取回结果取决于网络和来源站点。

## 安全与隐私

知识库和检索都在本机，程序服务只监听 `127.0.0.1`。保存的 API Key 由 Windows DPAPI 按当前 Windows 账户加密。使用云端模型时，本次问题、用于回答的对话上下文和相关资料会发送给所选模型服务。触发联网补查时，搜索服务会收到查询词。

要完全离线使用，请选择本机模型或直接检索资料，关闭「默认允许联网补查」并确认本次提问的开关已关闭，同时在「自动更新」关闭「启用定时更新」。

## 数据来源

v1.1.1 Windows 发行包包含 **37 篇资料、266 条结构化事实**，首次运行会导入本地库。资料来自国服官网、公开角色图鉴、游戏社区及维护者复核记录。其中，2026 年 11 月 26 日国服维护公告以附有原文链接的 AI 摘要收录，时间以公告当时的安排为准。各版本的收录范围和逐站署名见[内置资料说明](DATA_LICENSE.md)。

BWIKI 异环专区已暂停采集和引用，相关历史记录保存在仓库审计档案中。游侠网用于生日、异能等字段的第三方抽查，不做全量来源。角色初始数值的口径、来源之间的分歧及人工核对依据见[数据源清单](docs/data_sources_cn.md)和[来源复核记录](docs/consistency_review.md)。

发现资料有误或链接失效时，请附上**提问、命中的条目和你核对的出处**，方便维护者复查。[提交反馈](https://github.com/chaly27yhy/nte-rag/issues) · [资料移除申请](https://github.com/chaly27yhy/nte-rag/issues/new?template=takedown.md)

## 常见问题

**便携 ZIP 和单文件版选哪个？** 推荐 ZIP 版，完整解压即可使用。单文件版适合只带一个 EXE，启动时需要解包到系统临时目录。单文件被安全软件或企业策略拦截时可以改用 ZIP。系统无法打开 WebView2 窗口时，程序会用默认浏览器打开本机界面。

**模型列表拉取失败怎么办？** 在「设置」核对服务商和模型服务地址。更换服务商或地址的主机后，重新填写该服务的 Key，再点「拉取可用模型」和「测试连接」。

**为什么查不到刚更新的内容？** 内置资料是发布时的快照。可以用更具体的角色名、版本或日期补查，在「知识库」中核对原始资料。网页需要执行 JavaScript、来源限流或证据不足时，可能查不到结果。活动和数值以适用版本的官方公告及游戏内显示为准。

**怎样备份或迁移？** 退出程序后复制整个便携文件夹，包括 `data\`。EXE 目录可写时数据默认保存在旁边，也可以在可写目录下放置 `portable.flag` 明确启用便携模式。目录不可写时，默认数据位置为 `%APPDATA%\NTE-RAG`。换电脑或 Windows 账户后请重新填写 Key。仅需导出资料时，可在「知识库」点「导出 JSON」。

遇到窗口打不开、抓取限流或更新报告里的页数对不上，可以按现象查看[使用排障](docs/troubleshooting.md)。

### 发布产物与哈希校验

在下载文件所在目录运行下列 PowerShell 命令，将结果与**同一次发布**的 `SHA256SUMS.txt` 中对应文件名的值比较。校验单文件版时，将文件名换为 `NTE-RAG.exe`。[发行版及校验文件](https://github.com/chaly27yhy/nte-rag/releases)

~~~powershell
Get-FileHash -Algorithm SHA256 .\NTE-RAG-onedir.zip
~~~

## 关于本项目

这是作者单人维护的第一个开源项目，也是一个非官方粉丝工具。最初想做的是让玩家自带大模型 API，结合有出处的中文资料回答《异环》问题。开发中使用过 AI 编程助手 DeepSeek Harness 配合 DeepSeek v4.1-Flash，数据取舍与发布决定由作者负责。代码采用 [MIT 许可](LICENSE)，游戏资料与依赖的权利归属见[内置资料说明](DATA_LICENSE.md)和[第三方声明](THIRD_PARTY_NOTICES.md)。

从源码运行、打包或参与开发，可以从[开发手册](docs/development.md)开始。检索和可信度计算见[架构说明](docs/architecture.md)，离线题集与模型评测见[评测说明](eval/README.md)。[贡献指南](CONTRIBUTING.md) · [更新日志](CHANGELOG.md) · [质量自检](https://github.com/chaly27yhy/nte-rag/actions/workflows/ci.yml)
