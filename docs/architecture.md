# 架构与数据流（现状速查）

2026-12-22，按 2.0.0 正式版（`cn-20261222.2`）核对。用户操作与数据边界见[新版指南](v2.md)，测试条件和复现入口见[验收记录](validation-v2.md)。

这一页回答「这个项目现在是怎么跑的」。
「为什么这样设计、踩过哪些坑」见 [development.md](development.md)（环境、打包与踩坑记录）；
「历史上改过什么」见 `git log` 与提交信息，那里写的是最终结论（过程记录不随仓库分发）。

---

## 1. 这个项目做什么

这个单用户 Windows 工具先检索本机的《异环》（Neverness to Everness，NTE）中文资料库。
`RagEngine.collect_evidence()` 在本次允许联网且需要补查时搜索，通过筛选的资料可供后续问题复用。国服官网同步单独读取公告列表，不会把问题发给官网。
桌面服务绑定 `127.0.0.1`。选用云端模型时，生成答案所需的问题、上下文和证据会发送给所选服务。

```mermaid
flowchart TD
    U[用户提问] --> R[检索本地事实和片段]
    K[(本地知识库)] --> R
    R --> V{核对版本、区服和所问内容}
    V -->|无需补查或关闭补查| E[组装证据]
    V -->|获准且需要补查| W[联网搜索和抓取]
    W -->|通过筛选| C[入库并按原问题重新检索和筛选]
    C --> E
    W -->|未取得新资料| E
    E -->|有依据| A[按问题选择直答、摘录或获准的模型整理]
    E -->|无依据| G[提示缺口，跳过生成模型]
    A --> U2[列出有效引用或候选资料]
    S[发行种子] -.首次运行或种子更新.-> K
    T[定时更新或主题队列] -.补充抓取.-> K
    O[国服官网公告] --> D[按稿件去重并在副本核对]
    D -->|自动同步或确认合并| K
    K --> P[首页和时间线]
```

---

## 2. 运行时拓扑

```
run.py                             ← 打包入口（先建立包上下文，再调 app.main.main）
  └─ app/main.py
       ├─ 选端口         bind(("127.0.0.1", preferred)) → 失败则 bind(("127.0.0.1", 0))
       ├─ uvicorn        承载 app/server/api.py 的 FastAPI 应用（log_config=None）
       ├─ pywebview      原生窗口（子进程探测 WebView2；不可用则降级为默认浏览器）
       └─ 生命周期       FastAPI 启动时检查并按需导入种子库，随后启动更新调度器
```

- **本机对话历史**由 `app/core/chat_history.py` 管理，原子写入 `data/chat_history.json`（上限 30 会话 / 60 消息 / 2 MiB，独立于 SQLite 知识库、导出包和快照），通过 `app/server/api.py` 注册鉴权接口 `/api/chat/sessions`。
- **数据批次与复核状态**由 `app/core/editions.py` 维护，`reviewed_facts` 与 `reviewed_documents` 按正文哈希绑定，来源正文变化后自动回到待复核。
- **会话鉴权**由 `app/server/api.py` 管理。启动时生成会话令牌，访问 `GET /` 时通过带有 `HttpOnly` 和 `SameSite=Strict` 属性的 Cookie 下发。
  首页、静态界面资源和 `GET /api/health` 无需令牌。健康检查只返回 `{"ok": true}`，供本机就绪轮询使用。
  默认情况下，`_check()` 用 `secrets.compare_digest` 核对请求头或 Cookie 中的令牌。版本和 FTS 状态由已鉴权的 `GET /api/state` 提供。
- **Host 白名单**：拒绝非本机 Host 头，防 DNS rebinding。
- **数据目录**由 `app/core/paths.py` 的 `data_dir()` 决定。优先使用 `NTE_RAG_DATA_DIR` 指定的路径。
  `NTE_RAG_PORTABLE=1` 使用程序旁的 `data\`，设为 `0` 则使用账户目录。未指定时，有 `portable.flag` 或程序目录可写即使用便携模式，否则通常使用 `%APPDATA%\NTE-RAG`。
- **配置与备份**由 `app/config.py` 处理。保存时用 `_atomic_write()` 原子替换文件，正常情况下先备份可解析的旧配置。
  主文件损坏时优先读取有效备份。主文件缺失且备份有效时，保留备份并提示手动恢复。见[配置恢复步骤](troubleshooting.md#配置文件损坏或只剩备份)。
- **密钥**由 Windows DPAPI 加密后存入数据目录的 `config.json`。设置接口回显掩码，日志脱敏工具见 `app/core/secrets.py`。
- **拉取模型、测试连接与保存**共用 `app/server/api.py` 的 `_apply_config()` 校验。探测时 `_probe_config()` 在一次性副本上应用表单字段，不改变当前配置或磁盘文件。
  已保存密钥时，`_service_origin()` 比较协议、主机和端口。任一项改变都要重新提交完整密钥，掩码无效。仅路径变化可沿用原密钥。自定义模型服务必须填写完整的 HTTP 或 HTTPS 地址。
- **前端草稿**由 `app/web/settings.js` 管理，`app/web/app.js` 负责启动、切页与事件绑定。切换服务时清除未保存的密钥，切换主题或保存其他分区时不提交未保存的模型配置。首启向导与设置页都要覆盖这些交互。

---

## 3. 问答、入库与资料更新

### 3.1 问答链路（`app/core/rag.py`）

```
用户提问
  └─ RagEngine.retrieve()            store.search_facts() + store.search_chunks()
       │                             中文 bigram + SQLite FTS5，必要时回退到 LIKE
       │                             过滤低相关候选，再按问题限定版本范围
       ├─ 本地够用或关闭补查 ──► build_evidence() ──► 生成回答或列出资料
       └─ 获准补查，且低分、缺版本、查询当前版本、公告可能过期或组合题缺字段
            └─ RagEngine.web_fill()   search.py 搜索 → fetch.py 抓取 → store_page() 入库
                 └─ retrieve() 重新筛选 → build_evidence() 组装证据
```

- `RagEngine.retrieve()` 对明确版本和当前版本类问题，把事实和片段两路候选的请求上限各提高到至少 64 条。通过 `_above_floor()` 后，[`VersionQuery.select()`](../app/core/version_query.py) 统一核对版本、区服、日期、期次和所问字段，优先给每个目标版本留一个位置，最后才按两路各自的上限截取。比较题缺少任一目标版本时，两路都清空，缺少的版本记入 `missing_versions`。
- `collect_evidence()` 只在获准后补查。补查取得新页面会按原题重新检索，只有新页面的片段入选才标记 `web.used`。缺少版本依据时，同步和流式回答都会直接说明缺口，跳过生成模型。[查看离线示例](../README.md#按版本查公告和卡池)
- [`chatContext()`](../app/web/chat.js) 只取最近 6 条消息。允许模型时，丢弃直至最后一条 `noModel` 消息为止的历史。追问补全后，界面将 `version_context` 随玩家原问题保存在当前会话中。原始版本号滑出窗口后，仍可从首条玩家追问恢复版本、区服和卡池期次。出现新专名时重新判断话题。版本题不把先前模型回答或引用带入新的模型上下文。
- 「当前版本」「下一版本」等相对时间问题只采用官方来源，命中后直接展示资料。最高已收录版本无法证明游戏当前运行状态。「已开服了吗」需要官方明确的开放或维护完毕记录。结构化排期见下文。旧库只有原文日期时，`VersionQuery` 要求当期卡池有唯一的起止日期，且满足 `开始日 < 今天 < 结束日`。指定历史版本、期次时仍可查过期公告。
- 「下一版本」先从已发布的官方排期中选择晚于北京时间今天且离今天最近的上线日，再核对该版是否涵盖所问字段。同日指向多个版本时保留缺口。在明确版本后追问「那下一版呢？」时，只考虑比上一问版本号更高的计划。
- 「上一版本」需要参照版本。先找参照版本的官方排期，再检查最近一次较早排期是否唯一且版本号相邻。跨大版本、排期冲突或缺一版时，请指定实际要查的版本。
- 「今天更新吗」等相对日期按北京时间换算。文章发布日期取自发布信息或公告网址，计划上线日从正文中的上线安排提取。查询维护时长时，正文须给出维护区间或时长。
- 聊天补查与自动更新共用网页标题核对规则。网页没有标题时，带版本号的搜索结果标题不能用于补全正文证据。题面指定年份时按完整日期判断。前瞻发布日期、活动时间和版本计划日期分别核对。
- `build_evidence()` 限长（默认 12000 字符），按版本、覆盖度、题面日期及保守重排（意图词、专有词覆盖、同槽位「图鉴复核」优先）调整证据顺序；前端 `app/web/chat.js` 的 `renderSources()` 在引用 ≥2 个独立域名时渲染 `.cite-list.is-multi` 双列网格并标注「多源对照」徽章。
- `render_context()` 把证据编号成 `[1] [2] …`；模型被要求**只用这些编号**作答，
  资料没覆盖就明说「现有资料未提供…」，不得编造。
- `_citation(item)` 为每条引用补上 URL、来源类型与时间。`_offline_answer()` 调用 `offline_previews()` 展示前 5 条资料，每条正文按 400 字截取。离线评测使用同一函数[检查可见摘要](../eval/README.md#离线检索验收记录)。
- `_cited_citations()` 保留回答中实际出现且能匹配证据的编号。开启引用时，若模型回答没有有效编号，
  `answer()` 和 `stream_answer()` 将检索结果放入 `candidate_sources`，界面单列为候选资料。

#### 本地直答和请求开关

同步接口 `POST /api/chat` 和流式接口 `POST /api/chat/stream` 共用 [`ChatRequest` 与 `chat_engine()`](../app/server/api.py)。前端的 `sendQuestion()` 在未接模型或当前页面取消勾选时显式发送 `allow_model=false`。接口为兼容旧调用默认允许使用已配置的模型，调用方要禁用模型须传布尔值 `false`。此时仅为本次请求创建禁用模型的 `RagEngine`，不会修改共享配置。

| 决策 | 代码与结果 |
| --- | --- |
| 字段直查与比较 | [`field_answers.parse()`、`select()` 与 `summary()`](../app/core/field_answers.py) 核对角色、字段、模板和有效事实。初始属性须为明确整数且版本、生效日一致才计算差值。未标版本时还要求同站、同抽取方式。 |
| 当前活动与棋盘 | [`notice_cards.answer()`](../app/core/notice_cards.py) 从 `player.timeline()` 里选出 `开始时刻 ≤ 现在 < 结束时刻` 的排期，以北京时间排序，优先列最早截止的 5 项。更新后开放的条件以及返场缺少单独时段的限制保留在回答里。 |
| 本次联网 | `chat_web_policy()` 优先读取 `allow_web`，省略时回退到 `answer.auto_web`。聊天页发出后恢复默认值。`allow_model=false` 仍可按本次授权搜索。单题搜索无法推进官网核对时间。 |
| 聊天缺口入队 | 仅当本次和默认均允许补查，且 `allow_model=true` 时才调用 `_remember_gap()`。有明确的 `gap_query`，或问题去空白后至少 4 个字符且 `best_score < 0.2`，才加入主题队列。手动添加主题走独立入口。 |
| 返回时效信息 | [`_retrieval_warnings()` 与 `_diagnostics()`](../app/core/rag.py) 为相关国服时效题提供 `warnings` 和 `retrieval.notice_freshness`。流式 `sources` 带有 `notice_freshness`，`done` 带有最终警告与检索信息。无证据也保留提示。前端用 `player.js` 的 `noticeMessage()` 展示，复制时保留。 |

### 3.2 入库链路（`app/core/ingest.py`）

```
ingest_sources()
  └─ sources.iter_source_pages()     连接器：page / list / mw_allpages / wywyx / ntestation（含 ntestation_arc）
       └─ fetch.Fetcher               robots 策略 → 间隔限速 → 退避重试 → 域名冷却
            └─ 正文抽取                Content-Type 优先；JSON 原样解码，HTML 交给
                                      BeautifulSoup + trafilatura；剥 script/style/nav…
                 └─ quality.py         模板噪声、信息密度、视频页、跨作品污染过滤
                      └─ ingest.store_page()     预置黑名单 + 主题相关性闸门 → documents + chunks（分块、SimHash）
                           ├─ store_table_facts()  表格数值 → 结构化条目（extraction=table）
                           ├─ store_api_facts()    MediaWiki 模板 → 原子条目（extraction=api）
                           └─ extract_facts()      规则/LLM 抽条目（extraction=llm）
                                └─ _decide() / _adjudicate()
                                   重复 → 合并；更新 → 新条目 + 旧的标 superseded；
                                   冲突 → 两条并存 + 存疑，绝不覆盖
```

三条设计约束：

1. **不渲染 JavaScript**：只吃 SSR 页面与公开 JSON API（官方衍生作品指引禁止搬运美术资源，
   发行包使用项目自制的界面图标，壁纸由用户自备）。
2. **结构化字段优先于表格**。来自启用来源的字段按行入库。BWIKI 异环专区已暂停，相关接口与模板记录见[历史调研](data_sources_cn.md#2026-年-9-月的历史调研)。
3. **改数据不等于改结论**：新资料与旧结论冲突时不覆盖，并存 + 标注生效时间。

**表格如何进入知识库**　`app/core/fetch.py` 的 `_restore_flat_tables()` 只还原正文中能唯一匹配、有表头且各行等宽的简单表格。遇到嵌套、合并单元格、空单元格或边界不清时保留原文。
`app/core/tables.py` 用 `find_table_at()` 识别表格边界，再由 `split_table()` 分块。每次调用 `extract_table_facts()` 默认最多处理 8 张表，每表 60 行。

### 3.3 主题搜索（`app/core/autoupdate.py` + `ingest.update_topic()`）

```
触发源  程序启动时检查 / 定时 / 界面手动 / 主题队列（topic_queue 表）
  └─ 取 topic_queue 中的关键词（dequeue_topics）
       └─ 走「搜索 → 抓取 → 入库」同一条链路（ingest.update_topic）
            └─ update_logs 表记录当次更新：抓取数、质量过滤数、失败跳过数、新增条目数
```

- `Fetcher._enter_cooldown()` 在 HTTP 403、429、567 响应后按域名冷却。`fetch.cooldown_seconds` 默认 600 秒，站点要求的 `Retry-After` 更长时取更长值。HTTP 503 只有带有效的等待时间才触发域名冷却。
- **robots 与限速取保守取向**：读不到 `robots.txt`（网络错误/403/超时/5xx）时跳过该站；
  明确 404 或 200 空文件都等于「没有声明规则」，按允许抓取处理（RFC 9309）。
  站点声明的 `Crawl-delay` 睡满，超过 30 秒就跳过该页。
  冷却与同域间隔是**模块级共享状态**，更新器挣来的冷却对聊天里的联网补充同样生效。
- **入库有四道默认闸门**（`app/core/quality.py` 与 `app/core/curation.py`，用户无需配置即生效）：
  撤回名单（复核判定为伪造或不可信的**具体页面**，写入前直接拒收，不分来源类型）、
  预置黑名单（字词/字典站与视频页，抓之前就跳过）、主题相关性（社区来源的页面，
  标题或正文里连一个主题词都没有就丢弃；主题词取各更新主题的共有词，交集为空时闸门失效）、
  用户黑名单（搜索、抓取、入库三处都跳过）。手动添加的来源只受撤回名单与主题闸门约束，
  官方站与 wiki 站不受主题闸门约束。
- **撤回名单在启动时补跑一次迁移**：名单指纹存在库的 meta 里，与当前名单不一致时，
  命中页面对应的 documents/chunks/facts 会被置为 `revoked`（`KnowledgeBase.revoke_source()`，
  软撤回，记录留在库里供复核），检索层只读 `active`/`conflict`，所以老版本留下的内容
  在升级后同样会从答案里消失（`app/core/curation.py`、`AppContext.ensure_curation()`）。
- **抽取进度跟随正文**。正文和切片一起提交。页面元数据分开记录表格和模型抽取的成功版本，
  正文没变时保留记录。正文变化后重新抽取，规则版本升级或抽取失败时在下次抓到该页补做对应阶段。
  刷新同一 URL 时，旧正文派生的条目与新切片一起切换，旧条目归入「已被取代」。手写条目和独立采集的
  API 模板字段沿用各自的依据。截断的响应不替换已保存的正文。
  旧版页面的抽取版本字段是在抽取前写入的，因此旧库中的页面会在首次重抓时补做抽取。
- 每个请求都有**整体时限**（不是分阶段超时）：慢速滴流的响应体读到预算耗尽即放弃；
  模型调用按 `Retry-After` 退避、带抖动、只重试可重试的传输错误与状态码。
- 更新报告的六个计数各有含义：**取到正文**＝该轮取回正文的页数（含随后被清洗层丢弃的），
  **新页面**＝实际写进库里或内容有更新的页数，**内容未变**＝同一页重复抓到且内容没变，
  **按 robots/黑名单规则跳过**＝主动不抓（不是失败），**过滤**＝抓到了但判为垃圾或与主题无关，
  **抓取失败**＝根本没抓到。`取到正文 = 新页面 + 过滤 + 内容未变`。
  排查数据缺口先看「抓取失败」。
- **构建期**由 `tools/seed_builder.py` 对比同一输出路径中已有种子的事实数。若事实变少，默认另存为 `*.partial.json`。使用新路径时请[单独对照审核](development.md#重建种子知识库)。
  打包时 `tools/release_seed.py` 从审核种子生成发行种子，过滤暂停来源的记录。
- **升级导入**时，[`load_seed()`](../app/core/ingest.py) 跳过暂停来源和撤回记录。`KnowledgeBase.upsert_document()` 在同一 URL 已有有效正文和切片时，保护用户重新抓取的页面，也防止随包摘要替换完整正文。若保留的正文与种子哈希不同，跳过旧快照自动抽取的事实，手写与 API 条目仍按自己的依据处理。逐条导入有失败时不写入新指纹，便于下次重试。

---

### 3.4 离线资料、手动检查与快照

1. `AppContext.ensure_seed()` 分别检查撤回清单与内置资料指纹。源码运行时 `editions.read()` 依次读取基础档案、`seed/updates`，打包时 `write_release_seed()` 将过滤后的合并结果写成单文件。程序版本、数据批次与最新公告日互相独立。
2. `Library.bootstrap()` 和 `Library.prepare()` 使用 SQLite 备份接口克隆当前库。内置升级在副本成功后才替换。用户手动预览使用一次性令牌，提交时核对当前连接总改动数和外部提交版本，过期预览不能覆盖新的写入。
3. `transfer.py` 只接收有界的纯数据包，勾选导出时校验内容摘要。外部导入统一按待核社区记录处理。旧库停用与替代由 `decisions.py` 和 `editions.py` 按内容匹配，避免将本地行号写成通用规则。
4. `snapshots.py` 建立独立的数据库和 JSON 描述文件。恢复需校验文件摘要、数据结构、表计数、完整性和外键。恢复保留现有收藏及已读状态，旧批次的 `hold_seed` 在下次启动时阻止同一内置版本再次覆盖。
5. `player.py` 在可用资料上计算对比、事件排期与收藏变化。事件用来源链接、正文摘要和段落号核对证据。`app/server/library_api.py` 提供受本机会话校验的玩家与资料接口。`app/web/common.js` 统一请求和公共展示，`chat.js`、`player.js`、`knowledge.js`、`maintenance.js` 分别处理对话、对比与时间线、资料浏览和变更。

### 3.5 国服官网同步与时效

1. [`_probe_official()`](../app/core/autoupdate.py) 调用 [`Library.periodic()`](../app/core/library.py)。`official_sync` 开启时按 `official_hours` 判断到期，默认 6 小时，失败或部分成功后约 30 分钟重试。仅预览用 `official_watch` 和 `interval_hours`，默认 24 小时。两者独立于主题搜索的 `enabled`。退出程序后调度停止。
2. [`POST /api/library/official-sync`](../app/server/library_api.py) 通过 `Library.start_official()` 在后台启动一次同步。已有待确认的预览时阻止写入。仅预览通过 `/api/library/preview` 的 `official` 模式生成副本，随后通过 `/api/library/commit` 或 `/api/library/cancel` 处理。
3. [`official_sync.scan()`](../app/core/official_sync.py) 读取 `official_broad` 前两页与 `official_news` 首页，合并同稿，每轮读取最多 8 篇详情，其中最多 3 篇为复查。`merge()` 在副本中处理新增、修订和已有摘要的补充。变更写回前保存快照。没有调用搜索或模型的步骤。
4. [`freshness.record_preview()`](../app/core/freshness.py) 区分工作副本与主库。核对完整、没有变更时可直接记录成功。有变更时，主库先记 `pending`，确认合并才取得副本的成功时间。`last_official_probe` 只用于调度。取消预览、部分失败和单题补查都不能把缺漏标为已补全。

`GET /api/state` 由 [`AppContext.state()`](../app/server/api.py) 返回。`official_sync` 表示运行和配置状态，`notice_date` 是本机最新有效国服公告的发布日期。展示核对提示应读取 `notice_freshness`。

| 字段 | 含义 |
| --- | --- |
| `last_success` | `freshness.status()` 合并 `official_sync_result` 和 `notice_review_result` 中的最近成功时间，转为北京时间 `YYYY-MM-DD HH:MM`。没有有效记录时为空字符串。 |
| `stale`、`reason` | 取最近一次检查结果。未核对、失败、部分完成、未合并、距上次成功已满 24 小时都要提醒。缺少日期、公告在未来或超过 30 天、检查记录超前本机时钟逾 60 秒也触发提醒。 |
| `label`、`message`、`hours`、`last_preview` | 页面标签为「已核对」或「可能过期」。完整文案与时限来自同一计算。最新检查来自预览时另带其状态。 |

要调整检查范围、来源判定或提示，先对照[来源维护说明](data_sources_cn.md#内置资料与日常同步)，再跑[同步与时效专项](validation-v2.md#复现步骤)。

## 4. 可信度与一致性

### 4.1 可信度是推导出来的，不是模型自报的（`app/core/trust.py`）

```
trust = 0.45 × 来源等级      official 1.0 / manual 0.95 / wiki 0.75 / seed 0.6 / community 0.5
      + 0.25 × 提取方式      api 1.0 / manual 0.95 / table 0.85 / llm 0.6
      + 0.20 × 跨源一致      multi 1.0 / single 0.6 / conflict 0.2
      + 0.10 × 时效          6 个月内 1.0 / 一年内 0.7 / 更早 0.4 / 无日期 0.7
                             （版本、活动、价格、保底等时效性字段额外 ×0.7）
```

推理过程写进条目的 tags，例如
`提取:table 可信度:0.74(来源0.75/提取0.85/一致0.60/时效0.70)`；
符合独立证据要求的第二个来源确认后，采集流程可再加 `+0.08` 并标 `多源确认`。
`KnowledgeBase._score_fact()` 先计算 `relevance = 0.75 × coverage + 0.25 × confidence`，再计算 `rank_raw = relevance + 0.35 × title_coverage + 0.5 × entity_hit`。`search_facts()` 优先考虑问题点名的实体，再比较未封顶的 `rank_raw`，同分时才看 BM25。随后在同一实体和字段内优先选择较新的记录，并为比较题中的不同实体预留位置。

### 4.2 跨源比对与冲突

- `provenance.py` 记录可回查的文章地址和发布主体。只有原字段仍有效、出处可用、条件齐全且一致时才认可独立依据。内容或关键适用条件改变后，旧链接因指纹不匹配而失效。
- `consistency.py` 按实体、字段、地区、平台、等级、版本与适用时间比对。类型化值保留月份与日期的顺序、百分数和计量单位。同站、同稿、相同正文无法重复计票。历史的域名标签仅供审计回放使用。
- `dedupe.py` 在合并前检查语义范围。人工记录与异版本条目各自保留。存在分歧时，资料维护显示对应原记录供复核。暂停来源和未核对的外部增量不能提供独立票数。
- 官网人物介绍仅用于叙事和背景。字段裁决和历史统计见 [consistency_review.md](consistency_review.md)。

### 4.3 时效与版本（`app/core/versioning.py`）

- `KnowledgeBase.latest_notice_date()` 统计已收录且有效的国服官网资讯的最晚发布日期。`latest_official_version()` 从官方资料标题、首段和有效事实的版本字段中取最高版本号。两者都不能证明当前的开服状态。
- 同时问「某天是哪一版」和指定后续版本的上线计划时，`VersionQuery._snapshot_pair()` 用题中唯一的完整日期限定当时可见的公告。需要同区服、截至当天已发布的官方更新公告和后续排期，版本号末段连续且前缀相同，两个上线日严格分列在快照日前后。缺少中间版本、日期冲突或正好处在切换日时保留缺口。单独问某版的上线日仍按题中日期核对。
- 未指定版本号的多日期活动题，`dated_event_previews()` 会检查每个日期和引号里的活动名能否在同一句可见的官方原文中找到。全部匹配后才把这些片段按提问顺序提前，原有版本筛选优先。
- 优先使用正文中的完整日期。明确的短日期可用公告链接中的 `/YYYYMMDD/` 补年份，跨年区间按起点推算。单独出现的截止日不能作为生效日期。前瞻展示计划提示。
- 区分**生效日**（`生效于 2026-08-13`）与**发布日**（`发布于 2026-08-08`）；
  两者混为一谈会输出假信息。
- 未指定版本时，同一 `(实体, 字段)` 多行优先展示较新的资料。指定版本时，标题、正文与结构化版本不能互相矛盾。带人工复核标记的弧盘记录允许附带同名、同阶的网页原始数值。
- 回答按问题指定的日期和版本选择适用规则。现行值和未来变更分别给出，每项数值跟随其生效时间，
  便于核对当时适用的规则。
- 问答期对题目里的单一完整日期和原文明写的起始日做日历比较。只有发布日期、多日期或起始日不明时留给原文判断。
  标注相等时仍需核对具体时刻或维护完成条件，晚于起始日也只表示日期先后，是否仍适用依原文。

---

## 5. 数据存储（`app/core/store.py`，SQLite，`SCHEMA_VERSION = 4`）

| 表 | 作用 |
|---|---|
| `meta` | 键值元信息，包括结构版本、资料批次、事件、来源检查结果、最近 12 批变更和本机收藏 |
| `documents` | 抓取到的页面：URL、标题、来源类型、状态、时间 |
| `chunks` | 分块正文 + SimHash ± 可选向量；`chunks_fts` 是 FTS5 索引 |
| `facts` | 原子知识条目：主题/标签/可信度/extraction/version/effective_from/date_kind/sim_bucket；`facts_fts` 是 FTS5 索引 |
| `fact_links` | 条目、出处、发布主体和原内容指纹，随字段或证据改变而失效 |
| `update_logs` | 每轮更新的计数与结果（界面「更新报告」的数据源） |
| `topic_queue` | 待更新主题队列，含连续重试次数及下次可执行时间 |

索引：`idx_documents_source`、`idx_documents_updated`、`idx_chunks_doc`、
`idx_facts_topic`、`idx_facts_status`、`idx_facts_title`、`idx_facts_bucket`。

- 老库自动补列（`_migrate()`）+ 回填 `sim_bucket`；`ALTER TABLE` 之前不能建依赖新列的索引。
- `status` 有四种：`active`、`conflict`、`superseded`、`revoked`。检索只读前两种，
  所以撤回名单把已证伪页面标成 `revoked` 就能让它同时退出切片与条目检索，记录仍留在库里可复核。
- 暂停来源通过 SQLite 连接上的临时视图退出活动查询。对老库，暂停会保留原表中的记录和原有状态。
  BWIKI 暂停以异环专区路径为范围。旧条目若合并过该站内容，也会从活动证据中排除，等待按独立原文复核。
- 问答使用词法检索。`app/core/chunk.py` 把中文切成相邻双字词，保留英文和数字词，再构造 FTS5 查询。英文提问无法自动翻译成对应的中文检索词。
- `app/config.py` 保留了 `kb.use_embeddings` 配置，存储层也有 `semantic_chunks()`。当前 `RagEngine.retrieve()` 没有调用向量检索，单独打开这个配置不会改变问答结果。

### 自动更新调度（`app/core/autoupdate.py`）

- 配置主题按顺序轮转，并与可执行的待补主题交替。轮转位置保存在 SQLite，应用重启后继续。
- 临时搜索或抓取故障会保留主题，依次在 5、10、20、40、60 分钟后开放重试。连续失败时退避维持在 60 分钟，抓取器的站点冷却时间更长时取较长时间。后台每 5 分钟检查一次，重试独立于正常更新周期。
- 聊天再次识别出同一资料缺口时，已处理主题可以重新入队。仍在等待的主题保留现有退避时间。
- 模型抽取暂时失败会保留正文及其哈希。停用模型时暂停补抽并保留队列，普通主题更新仍可进行。恢复后优先复用哈希匹配的正文。删除主题会清除对应的补抽记录。队列任务写回时，`KnowledgeBase.save_topic_retry()` 用一条 SQL 同时核对原任务 ID 和主题并写入，避免迟到的结果覆盖同名新任务。
- 同一轮的候选页共享 `max_pages_per_run`，抓取失败和按规则跳过也计入。更新报告显示本轮用量及等待重试的主题数。

---

## 6. 代码导航

| 想改什么 | 看哪个文件 |
|---|---|
| 加/删数据源、改抓取入口 | `app/core/sources.py`（`DEFAULT_SOURCES` + 三种连接器） |
| MediaWiki 模板 → 结构化条目 | `app/core/wiki_api.py` |
| 抓取策略（robots、限速、退避、冷却） | `app/core/fetch.py` |
| 垃圾过滤、预置黑名单、主题相关性闸门 | `app/core/quality.py` |
| 已证伪页面的撤回名单与迁移 | `app/core/curation.py` |
| 分块/分词/SimHash | `app/core/chunk.py` |
| 入库决策（新增/更新/冲突） | `app/core/ingest.py`（`_decide` / `_adjudicate`） |
| 重复判定 | `app/core/dedupe.py` |
| 可信度公式 | `app/core/trust.py` |
| 跨源投票 | `app/core/consistency.py` |
| 日期与版本元数据、版本题筛选 | `app/core/versioning.py`、`app/core/version_query.py` |
| 国服官网同步、核对时间与排期 | `app/core/official_sync.py`、`app/core/library.py`、`app/core/freshness.py`、`app/core/notice_cards.py` |
| 无模型字段、聊天开关与复制 | `app/core/field_answers.py`、`app/server/api.py`、`app/web/chat.js`、`app/web/player.js` |
| 检索与排序 | `app/core/store.py`（`search_facts` / `search_chunks`） |
| 问答链路与提示词 | `app/core/rag.py` |
| 本机对话历史 | `app/core/chat_history.py` |
| 内置封面与本机插画 | `app/server/artwork.py` |
| HTTP 接口 | `app/server/api.py`、`app/server/library_api.py` |
| 界面、外观和资料维护 | `app/web/index.html`、`style.css`、`desk.css`、`appearance.css`、`app.js`、`appearance.js`、`maintenance.js` |
| 数据质量机制回归 | `tools/quality_check.py` |
| 版本资源与发布件 | `tools/make_version_info.py` / `tools/build_exe.ps1` |

---

## 7. 移植到其它游戏/主题

这套流程本身与题材无关，需要改的是：

1. `app/core/sources.py` 的 `DEFAULT_SOURCES`（站点目录与连接器）；
2. `app/config.py` 的默认主题词/推荐问题；
3. `seed/seed_kb.json`（可用 `tools/seed_builder.py` 重建）；
4. 若新题材有第四种页面结构，可能需要在 `app/core/` 加一个连接器或解析器。

检索层（bigram + FTS5）、可信度推导、一致性投票、问答链路**无需改动**。
数据源的 robots、限速与版权政策逐站不同，换源时要重做一次可爬性验证
（逐站的 robots 原文与实测结论记在 [data_sources_cn.md](data_sources_cn.md)）。

---

## 8. 相关文档

| 文档 | 何时看 |
|---|---|
| [README.md](../README.md) | 安装、使用、FAQ、已知限制 |
| [development.md](development.md) | 环境搭建与依赖、运行调试、打包与发布、平台适配、踩坑记录 |
| [consistency_review.md](consistency_review.md) | 跨源一致性判例档案（含唯一分歧的裁定过程） |
| [data_sources_cn.md](data_sources_cn.md) | 各站点可爬性、抓取参数与结论 |
| [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) | 第三方数据来源与版权归属 |
| [../eval/README.md](../eval/README.md) | 评测集结构与打分方式 |
