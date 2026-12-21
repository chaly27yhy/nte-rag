# 内置资料的授权与移除说明（DATA LICENSE）

本仓库的**程序代码**采用 MIT 协议，见 `LICENSE`。

下面这些内容不在 MIT 授权范围内，它们的著作权归第三方：

- `seed/seed_kb.json` 与 `seed/updates/*.json` 中的基础档案和版本增量
- `eval/*.json` 中引用的第三方内容摘要，题目本身是项目原创，见第 6 节；
- `docs/` 下文档里引用的第三方页面片段。

如果你只想用代码，第 1 节之后的内容可以跳过。删掉 `seed/seed_kb.json` 程序照常能跑，
首次运行会得到空库，可以手动添加资料，也可以按需开启联网抓取。

---

## 1. 内置资料的性质

> 内置种子库里只有**文本**，没有美术素材、没有官方配图、没有可执行内容。
> v1.2.4 Windows 构建包含 38 篇资料，共 100 个片段。它们包括 86 段原文摘录、4 篇公告复核摘要、2 篇 AI 公告摘要（10 段）。另有 266 条结构化事实。
> 这些文本的权利归原站点与原作者所有，本项目不主张任何权利。

### 2.0.0 本地预览 · cn-20261222.2

在 `cn-20261221.1` 与 `cn-20261222.1`（10 项人工复核确认 + 保底/礼遇规则）基础上，`cn-20261222.2` 补充 1 条带完整年份的核实事实（国服三次限号删档测试「奇点测试」「收容测试」「共存测试」时间表），消除百科跨切片年份歧义。国服官网的 4 篇增量摘要共 9 段、981 字符，另有 2 条历史卡池事实。原文为[9 月维护](https://yh.wanmei.com/m/news/gamebroad/20260902/263842.html)、[PC 预下载](https://yh.wanmei.com/m/news/gamebroad/20261215/265582.html)、[1.6 正式更新](https://yh.wanmei.com/m/news/gamebroad/20261216/265609.html)和[延期通知](https://yh.wanmei.com/m/news/gamebroad/20261217/265658.html)。素材权利仍属原权利方。15 条排期索引关联现有公告片段，不计作额外文章。

| 统计范围 | 资料 | 片段 | 事实 |
| --- | ---: | ---: | ---: |
| 下节的冻结档案 | 76 | 166 | 743 |
| 冻结档案加累计增量 | 80 | 175 | 746 |
| 过滤后随包资料和全新库 | 42 | 109 | 270 |

### 1.5 内置图标与角色同人封面（不适用 MIT）

自 2.0.0 起，已移除旧版 3 张城市风景图（`harbour.png`、`train.png`、`station.png`），改为随包内置以下 7 张非官方美术素材（**不包含**任何官方立绘、官方 LOGO 或游戏截图），来源分为两类，请留意区别：

1. **薄荷猫图标与读书薄荷猫**（`app/web/icon.png`、`assets/icon.ico`、`app/web/mintcat.png`）：基于作者本人使用 AI 绘制的薄荷猫参考造型，经 AI 绘图工具（ImageGen）为本项目重绘的非官方图标与封面。
2. **5 张角色封面**（`app/web/nitsa.png`、`yiluoyi.png`、`blackbird.png`、`nanally.png`、`akane.png`）：**并非作者本人手绘或自制生成**，而是在 2.0 开发过程中由 AI 助手调用 ImageGen 依据公开角色档案独立新构图生成的非官方同人插画。

| 文件 | 用途 | 性质 / 来源 |
| --- | --- | --- |
| `app/web/icon.png` / `assets/icon.ico` | 应用图标与桌面 Logo（薄荷猫） | 基于作者自制 AI 参考重绘（非官方） |
| `app/web/mintcat.png` | 读书薄荷猫（仅手动选择时显示） | 基于作者自制 AI 参考重绘（非官方） |
| `app/web/nitsa.png` | 妮夏封面 | 开发期由 ImageGen 独立生成（非作者自制，非官方） |
| `app/web/yiluoyi.png` | 伊洛伊封面 | 开发期由 ImageGen 独立生成（非作者自制，非官方） |
| `app/web/blackbird.png` | 黑羽封面 | 开发期由 ImageGen 独立生成（非作者自制，非官方） |
| `app/web/nanally.png` | 娜娜莉封面 | 开发期由 ImageGen 独立生成（非作者自制，非官方） |
| `app/web/akane.png` | 明音凛封面 | 开发期由 ImageGen 独立生成（非作者自制，非官方） |

> **授权边界**：上述图片**明确不适用本仓库的 MIT 代码协议**，不得依据 MIT 用于商业分发或二次商业授权。仅随本项目作**非盈利、非官方粉丝工具界面展示**。所涉及的角色形象、名称与商标权益仍归《异环》原权利方所有；如权利方提出异议或提交 `.github/ISSUE_TEMPLATE/takedown.md` 移除申请，相应图片将立即移除。

随包片段包括 86 段摘录、4 段人工复核摘要及 19 段 AI 摘要。数据文件、索引和可选本机导出与程序代码分别处理。用户可以导出勾选内容用于本机间迁移，导出功能本身不授予再分发许可。所选全文、个人笔记、私人数据库和快照不随项目发行。移除请求同样适用于增量、受影响的字段和相应的排期索引。

## 2. 仓库审计档案与发行包

基础快照由 `tools/seed_builder.py` 于 `2026-09-22T22:49:06` 生成。v1.1.0 在此基础上补录了 58 条复核记录和 4 篇官方公告摘要，新增公告覆盖至 2026 年 11 月 18 日。v1.1.1 增加了[国服 11 月 26 日维护公告](https://yh.wanmei.com/m/news/gamebroad/20261125/265225.html)的 AI 摘要。v1.2.4 新增[国服 1.6 前瞻回顾](https://yh.wanmei.com/m/news/gamebroad/20261209/265464.html)的 AI 摘要。来源与校对范围见[数据源清单](https://github.com/chaly27yhy/nte-rag/blob/v1.2.4/docs/data_sources_cn.md)。

以下各表按 v1.2.4 冻结的 `seed/seed_kb.json` 统计。构建 Windows 发行包时排除暂停的 BWIKI 异环专区（38 篇文档、66 段摘录和 472 条事实），以及 5 条从过时横幅或页脚抽取的事实。游民星空、3DM 的攻略保留正文，过滤过时横幅和站点页脚。便携版随包资料可在 `NTE-RAG/_internal/seed/seed_kb.json` 中核对。

| 组成部分 | 数量 | 体积/长度 | 性质 |
|---|---|---|---|
| 文档（`documents[]`） | 76 篇 | — | URL、标题、时间、内容哈希与元信息，以及供检索的文本 |
| 原文摘录（`documents[].chunks`） | 152 段 | 合计 77,294 字符；单段 120–700 字符（中位 636） | 正文的**连续摘录**，见下方说明 |
| 复核摘要（`documents[].chunks`） | 4 篇 | 合计 403 字符 | 人工概述，逐篇链接官方公告 |
| AI 公告摘要（`documents[].chunks`） | 2 篇、10 段 | 合计 1,419 字符 | 对照国服官网，标注出处和适用时间；未逐项人工复核 |
| 结构化事实（`facts[]`） | 743 条 | — | 摘要或复核记录，每条都带 `source_url` |

摘录是怎么切的：分块按约 700 字符切分。对短页面来说，比如一条公告、一段角色简介，
全部切片接起来可能接近该页全文。所以不能把它说成「只是索引」，
能保证的只有三件事：不含图片与美术素材、不含整页 HTML 存档、每一条都能回溯到原始 URL。

下表统计种子文件的事实和原文摘录，包含暂停使用后留档的记录。上表单列的 4 篇复核摘要和 2 篇 AI 摘要均来自 `yh.wanmei.com`，不计入下表。运行时可检索的资料以程序的「知识库」页为准。

| 域名 | 事实 | 摘录段 | 项目标注的来源类型 |
|---|---|---|---|
| `wiki.biligame.com/yh`（BWIKI，已暂停） | 472 | 66 | `wiki` |
| `m.wywyx.com`（玩一玩） | 105 | 0 | `wiki`、`manual` |
| `yh.wanmei.com`（官方网站） | 68 | 33 | `official`、`manual` |
| `shouyou.3dmgame.com`（3DM） | 31 | 11 | `community` |
| `www.gamersky.com`（游民星空） | 30 | 10 | `community` |
| `www.ntestation.com`（异环信息站） | 15 | 0 | `wiki`、`manual` |
| `zh.moegirl.org.cn`（萌娘百科） | 8 | 32 | `wiki` |
| `wiki.mysqil.com`（环世全鉴） | 3 | 0 | `wiki`、`manual` |
| `www.bilibili.com`（海天配音工作室） | 2 | 0 | `community` |
| `m.ali213.net`（游侠网） | 2 | 0 | `community` |
| `gamewith.net`（GameWith） | 2 | 0 | `wiki`、`manual` |
| `gamewith.ai`（GameWith） | 1 | 0 | `wiki` |
| `www.taptap.cn`（TapTap） | 1 | 0 | `community` |
| `kamigame.jp` | 1 | 0 | `manual`（人工录入） |
| `news.17173.com` | 1 | 0 | `manual`（人工录入） |
| `static.cninfo.com.cn`（巨潮资讯网） | 1 | 0 | `official`（完美世界年报） |

其中 60 条由人工录入，包含基础快照中的两条与 58 条后续复核记录。维护者提供的客户端实拍以文字记录入库，部分条目链接到游戏官站或公开图鉴作为查证入口。实拍依据及已知条件见[来源复查](https://github.com/chaly27yhy/nte-rag/blob/v1.2.4/docs/data_sources_cn.md#2026-11-19-来源复查)。

## 3. 使用方式

- 种子导入和检索在本机完成。配置远程模型后，生成答案所需的提问、上下文及证据会直接发送给所选模型服务。启用联网补查并触发时，提问会提交给搜索服务。
- 只用于**检索、引用与跨来源核对**（同一 (实体, 字段) 被哪几个独立域名写过、值是否一致）。
- 每条结论都标注 `source_url`；界面上的来源链接直接指向原站点。
- 本项目通过下载包提供筛掉停用来源后的离线资料库。运行时由用户电脑直接连接其所选服务，项目没有问答中转服务器。
- 不含任何官方美术资源：应用图标由 ImageGen 为本项目生成。源图为 `app/web/icon.png`，
  `tools/make_icon.py` 从同一源图导出 Windows 图标 `assets/icon.ico`。

## 4. 权利方如何要求移除

不需要法律文书，任选一种方式：

1. 使用[资料移除申请](https://github.com/chaly27yhy/nte-rag/issues/new?template=takedown.md)提交 Issue，写明站点和条目标题或 URL，便于定位。仓库模板见 [`.github/ISSUE_TEMPLATE/takedown.md`](https://github.com/chaly27yhy/nte-rag/blob/main/.github/ISSUE_TEMPLATE/takedown.md)。
2. 或直接联系[仓库主页](https://github.com/chaly27yhy/nte-rag)上的维护者。

承诺如下：

- 收到请求后**立即**从基础档案或对应增量中删除相关文档、事件与事实（含由它派生的条目），
  并把移除记录写进 `docs/consistency_review.md`；
- 在下一次发布中生效；已发布的历史版本无法追回，但会尽快用新版本替代；
- 对归属有争议的内容，**默认可先移除、后讨论**。

重建与删除的具体位置：`tools/data_audit.py`（体检）、`tools/manual_facts.py`（人工录入层）、
`tools/seed_builder.py`（重建种子）、`tools/dedupe_report.py`（合并重复）。

## 5. 各站点归属

《异环》（Neverness to Everness）的名称、角色与相关素材的权利归其开发商与发行商所有。
上表各站点的内容权利归各站点与原作者所有。本项目是**玩家自制的非官方工具**，
与官方团队及上述任何站点**没有隶属、合作或授权关系**。

各站点的逐条归属、评测集与上游依赖的许可清单另见 `THIRD_PARTY_NOTICES.md`。
代码本身采用 MIT 协议，正文见 `LICENSE`（那份文件里只有标准 MIT 条款，不再夹带说明）。

## 6. 不属于第三方内容的部分

- `app/`、`tools/` 下的全部程序代码：MIT。
- `eval/` 下的**题目、评分标准与脚本**：项目原创，MIT。
  其中的参考答案引用了上述站点的内容摘要，这部分按本文件处理。
- `docs/` 下的架构、审计与开发记录：项目原创（MIT），其中引用的第三方片段同理。
- `eval/report-*.json`：运行产物，不入库（`.gitignore` 已排除）。

## 7. 为什么明知有授权风险还是内置

离线可用是这个工具的核心体验：玩家在游戏崩溃、断网或官方站点改版时依然能查到资料，
联网抓取只作为补充。代价是必须把一部分第三方文本随包分发。所以这里要把
「收了多少、怎么用、怎么删」写清楚，而不是含糊地说一句「仅供学习交流」。

如果你是要 fork 这个项目的人：请自行判断你所在司法辖区的合规性，
`seed/seed_kb.json` 可以直接删掉，程序不会因此无法启动。
