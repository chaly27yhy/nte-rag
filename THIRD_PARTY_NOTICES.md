# 第三方内容与数据来源说明（THIRD_PARTY_NOTICES）

本文件说明 `nte-rag` 仓库里哪些内容不是本项目原创，以及它们的权利归属与使用方式。

- 本仓库的**程序代码**采用 MIT 协议，见 `LICENSE`。
- 本文件涉及的第三方内容不在 MIT 授权范围内，其著作权归各自原始站点与作者所有。
- 2.0.0 本地预览的国服资料批次 `cn-20261221.1` 增补 4 篇官网 AI 摘要和 2 条历史卡池记录；`cn-20261222.1` 写入 10 项人工复核结论并补充保底/礼遇计数规则；`cn-20261222.2` 补充三次限号删档测试完整年份时间表。全文来源、署名和移除方式见随包的 `DATA_LICENSE.md`。本机快照、用户增量与本机对话历史（`chat_history.json`）均不随发行构建提供。
- 经典蓝配色的城市、星环、列车和收藏、对比图案由项目内 SVG 和 CSS 绘制。旧版三张城市风景图（`harbour.png`、`train.png`、`station.png`）已移除；当前随包内置的薄荷猫图标（`app/web/icon.png`、`assets/icon.ico`）与读书薄荷猫（`mintcat.png`）系基于作者本人使用 AI 绘制的薄荷猫参考造型经 ImageGen 重绘；5 张角色封面（`nitsa.png`、`yiluoyi.png`、`blackbird.png`、`nanally.png`、`akane.png`）并非作者本人生成，而是在开发过程中由 AI 助手调用 ImageGen 依据公开角色档案独立新构图生成的非官方同人插画。以上 7 张图片均**不适用 MIT 协议**，仅限非盈利粉丝工具界面展示；游戏名称、角色名称、形象与商标归原权利方所有，权利人联系即移除（见 [`DATA_LICENSE.md`](DATA_LICENSE.md#15-内置图标与角色同人封面不适用-mit)）。
- 设置页中的本机图片（如额外导入的自选头像、封面或壁纸）由使用者自行导入，保存在数据目录，不随程序分发或导出。官方壁纸和表情包入口只链接原发布页，使用前请核对页面说明与[同人创作指引](https://www.taptap.cn/moment/877138634124297815)。
- v1.2.4 Windows 包含结构化事实、原文摘录、复核摘要和标注为 AI 整理的公告摘要。每条资料保留来源网址。仓库审计档案另含暂停或撤回的历史记录。
- 内置资料不含整页 HTML 存档和游戏官方美术素材。
- 收录清单、实测数字与移除流程见 [`DATA_LICENSE.md`](DATA_LICENSE.md)。
- 如果任何权利方认为收录内容不妥，请在本仓库提出 Issue（模板
  `.github/ISSUE_TEMPLATE/takedown.md`），相应条目会被**立即移除**，无需任何法律文书。

---

## 1. 内置种子库 `seed/seed_kb.json`

内置资料包括 2026 年 9 月基础快照、后续复核条目、国服 1.5 公告摘要和[国服 1.6 前瞻摘要](https://yh.wanmei.com/m/news/gamebroad/20261209/265464.html)。仓库档案、Windows 发行包的资料范围与数量见 [DATA_LICENSE.md](DATA_LICENSE.md)。

国服公测平台引用完美世界股份有限公司在巨潮资讯网披露的 [2025 年年度报告摘要](https://static.cninfo.com.cn/finalpage/2026-04-28/1225207317.PDF)。
种子库中的每条事实都带有 `source_url`，可逐条回溯到原文。

| 站点 | 域名 | 收录内容 | 本项目标注的来源类型 |
|---|---|---|---|
| 《异环》官方网站 | `yh.wanmei.com` | 世界观、角色设定、新闻公告与实拍记录的查证入口 | `official`、`manual` |
| BWIKI（bilibili 游戏 wiki） | `wiki.biligame.com/yh` | 历史图鉴与 MediaWiki 模板字段，留在仓库审计档案 | `wiki` |
| 萌娘百科 | `zh.moegirl.org.cn` | 《异环》条目与名词词典 | `wiki` |
| 玩一玩游戏网 | `m.wywyx.com` | 角色图鉴与客户端面板的交叉核对 | `wiki`、`manual` |
| 游民星空 | `www.gamersky.com` | 攻略手册 | `community`（社区） |
| 3DM | `shouyou.3dmgame.com` | 攻略合集 | `community` |
| 异环信息站 | `www.ntestation.com` | 角色与弧盘字段 | `wiki`、`manual` |
| 环世全鉴 | `wiki.mysqil.com` | 角色与弧盘资料 | `wiki`、`manual` |
| 海天配音工作室 | `www.bilibili.com` | 工作室发布的参配名单 | `community` |
| 游侠网 | `m.ali213.net` | 弧盘图鉴 | `community` |
| GameWith | `gamewith.net`、`gamewith.ai` | 弧盘与道具资料 | `wiki`、`manual` |
| TapTap | `www.taptap.cn` | 弧盘资料 | `community` |
| 17173 | `news.17173.com` | 单条**人工录入**事实的来源页（经 `tools/manual_facts.py` 录入，非自动抓取） | `manual`（人工录入） |
| kamigame（日文攻略站） | `kamigame.jp` | 单条**人工录入**事实的来源页（作为对照来源，非自动抓取） | `manual`（人工录入） |

补充几点：

- **游侠网攻略站（`gl.ali213.net`）** 用于人工核对角色字段，相关结论见 `docs/consistency_review.md` 与 `docs/data_sources_cn.md`。
- **新浪（`sina.cn`）** 只作为官方微博内容的**镜像记录**出现在
  `docs/data_sources_cn.md` 的来源梳理里，不是种子库的自动来源。
- 官方域名有两种写法都对：国服官网 `yh.wanmei.com`（`app/core/sources.py` 里的自动来源），
  以及海外中文版 `nte.perfectworld.com`（仅见于早期开发记录，**不是**自动来源）。
- 已被**移除**的来源与原因（如 `9game.cn` 疑为 AI 生成内容、混淆了《异环》与其它游戏的角色）
  记录在 `app/core/sources.py` 的注释与 `docs/` 的数据来源文档中。
- `app/core/trust.py` 根据来源等级、提取方式、跨源一致性和时效计算可信度。计算方法见[架构说明](https://github.com/chaly27yhy/nte-rag/blob/v1.2.4/docs/architecture.md)。

## 2. 评测集与审计记录

- `eval/` 下的题目集（`eval_set.json` / `eval_api.json` / `eval_tables.json`）与评分脚本
  由本项目编写，**题目与脚本**版权归本项目（MIT）。其中的参考答案引用了上述站点的内容摘要。
- `eval/report-*.json` 是运行产物，**不入库**（已在 `.gitignore` 中排除）。
- `docs/` 下的审计与验证报告是项目自己的工作记录，其中引用的第三方页面片段同样归原站点所有。

## 3. 上游开源依赖与其许可证

运行时依赖（`requirements.txt`，版本以 `requirements.lock.txt` 为准）：

| 依赖 | 许可证 | 说明 |
|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) | MIT | 本机 HTTP 服务；依赖 [OpenTelemetry API](https://github.com/open-telemetry/opentelemetry-python)（Apache-2.0，仅 API，不含 SDK 或导出器） |
| [uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause | ASGI 服务器 |
| [httpx](https://github.com/encode/httpx) | BSD-3-Clause | HTTP 客户端 |
| [certifi](https://github.com/certifi/python-certifi) | MPL-2.0 | HTTPS 连接使用的 CA 根证书包 |
| [BeautifulSoup4](https://www.crummy.com/software/BeautifulSoup/) | MIT | HTML 解析（依赖 soupsieve，MIT） |
| [lxml](https://lxml.de/) | BSD-3-Clause | 解析后端 |
| [trafilatura](https://github.com/adbar/trafilatura) | Apache-2.0 | 正文抽取（随包 `charset-normalizer` MIT、`courlan` Apache-2.0、`htmldate` Apache-2.0、`dateparser` BSD-3-Clause） |
| [ddgs](https://github.com/deedy5/ddgs) | MIT | 联网检索 |
| [pydantic](https://docs.pydantic.dev/) | MIT | 接口请求体校验（`app/server/api.py` 直接 import） |
| [starlette](https://www.starlette.io/) | BSD-3-Clause | FastAPI 的底层 ASGI 框架（`app/server/api.py` 直接 import） |
| [regex](https://github.com/mrabarnett/mrab-regex) | Apache-2.0 AND CNRI-Python | 文本抽取及安全版本约束；发行包内附上游 `LICENSE.txt` |
| [pywebview](https://pywebview.flowrl.com/) | BSD-3-Clause | 原生窗口（Windows 上依赖 `pythonnet`/`clr_loader`，均 MIT，以及 `proxy_tools`，见下） |

开发/打包期依赖（`requirements-dev.txt`，**不进入 exe 运行时**）：

| 依赖 | 许可证 | 说明 |
|---|---|---|
| [PyInstaller](https://pyinstaller.org/) | GPL-2.0-or-later，**附打包例外条款** | 仅用于生成 exe；其例外条款允许以任何许可证分发打包产物，故 MIT 应用可正常分发 |
| [Pillow](https://python-pillow.org/) | MIT-CMU | 仅 `tools/make_icon.py` / 截图脚本使用 |
| [pythonnet](https://github.com/pythonnet/pythonnet) + [clr_loader](https://github.com/pythonnet/clr-loader) | MIT | pywebview 的 Windows 后端 |

其它组件：

- **`proxy_tools`**（`0.1.0`，MIT）是 pywebview 的传递依赖，随 exe 一起打包。PyPI 只提供源码包；
  pip 正常安装会保留版本元数据，旧的仅解包安装没有（详见 `requirements.lock.txt` 文末说明）。
- **Microsoft Edge WebView2 Runtime** 是 pywebview 在 Windows 上渲染窗口所依赖的
  **系统组件**，由微软按 [WebView2 再分发条款](https://developer.microsoft.com/microsoft-edge/webview2/)
  提供。本仓库**不分发**该运行时；程序启动时只做一次能力探测，
  探测失败会明确提示用户在系统里安装，而不是静默失败
  （见 `app/main.py` 的 `probe_webview_supported()`）。
- 以上依赖**均未做修改**，各自遵循其自身许可证。若你需要严格的自证清单与哈希，
  `requirements.lock.txt` 记录了本项目实测通过的精确版本，但**不含**各包的许可正文。
  需要许可全文时请从上游发行版获取。

## 4. 商标与同人声明

《异环》（Neverness to Everness / NTE）的名称、角色与相关素材的权利归其开发商与发行商所有。
本项目是**玩家自制的非官方工具**，与官方团队没有隶属或合作关系，也不包含任何官方美术资源。
程序中展示的结论均标注来源，不代表官方说法。
