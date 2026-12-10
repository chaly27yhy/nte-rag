# 架构与数据流（现状速查）

> **文档类型**：现状说明。描述的是**当前代码**的行为，不是提案。
> 代码才是准的，这一页只做入口索引；发现不一致时以代码为准。
> 2026-12-10 按 v1.2.3 复核了配置、数据目录、模型连接和表格抽取。

这一页回答「这个项目现在是怎么跑的」。
「为什么这样设计、踩过哪些坑」见 [development.md](development.md)（环境、打包与踩坑记录）；
「历史上改过什么」见 `git log` 与提交信息，那里写的是最终结论（过程记录不随仓库分发）。

---

## 1. 这个项目做什么

这个单用户 Windows 工具先检索本机的《异环》（Neverness to Everness，NTE）中文资料库。
`RagEngine.collect_evidence()` 在本次允许联网且证据不足时尝试补查，通过筛选的资料可供后续问题复用。
桌面服务绑定 `127.0.0.1`。选用云端模型时，生成答案所需的问题、上下文和证据会发送给所选服务。

```mermaid
flowchart TD
    U[用户提问] --> R{本地检索<br/>SQLite FTS5 + bigram}
    R -->|本地证据够用或关闭补查| E[组装证据<br/>来源与时间]
    R -->|允许补查且缺少证据| W[联网搜索 + 抓取]
    W --> C[清洗 / 去重 / 可信度打分]
    C --> K[(本地知识库<br/>documents / chunks / facts)]
    K -->|检索本地库| R
    W -->|没有取得新资料| E
    E --> A[模型生成答案或直接展示本地资料]
    A --> U2[列出有效引用或候选资料]
    S[内置种子库<br/>seed/seed_kb.json] -.首次运行自动导入.-> K
    T[定时更新 / 主题队列] -.补充抓取.-> C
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
- **前端草稿**由 `app/web/app.js` 处理。切换服务时清除未保存的密钥，切换主题或保存其他分区时不提交未保存的模型配置。首启向导与设置页都要覆盖这些交互。

---

## 3. 三条主链路

### 3.1 问答链路（`app/core/rag.py`）

```
用户提问
  └─ RagEngine.retrieve()            store.search_facts() + store.search_chunks()
       │                             中文 bigram + SQLite FTS5；bm25 越负越相关
       │                             事实路径按 coverage*0.75 + confidence*0.25 排序
       ├─ 本地够用或关闭补查 ──► build_evidence() ──► 生成回答或列出资料
       └─ 允许本次补查，且检索分数不足或组合题有未覆盖的字段
            └─ RagEngine.web_fill()   search.py 搜索 → fetch.py 抓取 → store_page() 入库
                 └─ build_evidence() 用「本地 + 新抓」的证据一起作答
```

- `build_evidence()` 去重、限长（默认 12000 字符）并按可信度/覆盖度排序。
- `render_context()` 把证据编号成 `[1] [2] …`；模型被要求**只用这些编号**作答，
  资料没覆盖就明说「现有资料未提供…」，不得编造。
- `_citation(item)` 为每条引用补上 URL、来源类型（official/wiki/community/narrative）
  与更新时间；`_offline_answer()` 是未配置模型时的「本地证据直通」模式。
- `_cited_citations()` 保留回答中实际出现且能匹配证据的编号。开启引用时，若模型回答没有有效编号，
  `answer()` 和 `stream_answer()` 将检索结果放入 `candidate_sources`，界面单列为候选资料。
- 聊天页按已保存的 `answer.auto_web` 初始化。单次选择在发送后恢复默认值。
  本次与默认均允许补查时，低分提问才进入后续更新队列。默认关闭时暂停处理已排队的聊天缺口。

### 3.2 入库链路（`app/core/ingest.py`）

```
ingest_sources()
  └─ sources.iter_source_pages()     三种连接器：page / list / mw_allpages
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

### 3.3 更新链路（`app/core/autoupdate.py` + `ingest.update_topic()`）

```
触发源：开机自动 / 定时 / 界面手动 / 主题队列（topic_queue 表）
  └─ 取 topic_queue 中的关键词（dequeue_topics）
       └─ 走「搜索 → 抓取 → 入库」同一条链路（ingest.update_topic）
            └─ update_logs 表记录当次更新：抓取数、质量过滤数、失败跳过数、新增条目数
```

- 抓取失败**不静默**：被 WAF 拦（如 HTTP 567/429）会让**整个域名冷却 10 分钟**，
  时长是 `config.json` 里的 `fetch.cooldown_seconds`；每一页的失败原因都会写进更新报告。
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
  **运行时的 `load_seed`（`app/core/ingest.py:1257-1378`）没有这层保护**，它只按种子文件指纹
  决定要不要导入，外加新增的「逐条导入有失败就不写指纹、下次重试」，以及按撤回名单
  跳过已证伪页面（种子文件本身不改，理由见 §6）。

---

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
第二个独立来源确认再加 `+0.08` 并标 `多源确认`。
可信度参与检索排序（bm25 接近时 `coverage*0.75 + trust*0.25`）。

### 4.2 跨源比对与冲突（`app/core/consistency.py`，报告 `tools/consistency_report.py`）

- 按 `(实体, 字段)` 归槽，比较**数值签名**；按**域名**分组投票。
- `len(by_domain) >= 2` 且签名不同 → `conflict`（一致度 1.0 → 0.2），两条都保留。
- **不跨定义比对**：`生命/攻击` 这类字段一旦冲突即标存疑、退出投票池，
  不再参与比对（施工期数据不可比，全局给 BWIKI 降权会误伤已经稳定的字段）。
- 纯叙事文本（官方「角色介绍」）单独成类**叙事/世界观来源**，不参与任何字段投票。
- 审计档案的字段统计和薄荷生日等裁决依据见 [consistency_review.md](consistency_review.md)。

### 4.3 时效与版本（`app/core/versioning.py`）

- 只接受「正文里带年份的完整日期」或链接中的 `/YYYYMMDD/`；
  链接年份 + 正文「8月13日」可重建出确切日期；跨年、含糊一律留空，不猜。
- 区分**生效日**（`生效于 2026-08-13`）与**发布日**（`发布于 2026-08-08`）；
  两者混为一谈会输出假信息。
- 同一 `(实体, 字段)` 多行时，生效时间/版本更新的排在证据前面，旧版本仍留在证据里。
- 回答按问题指定的日期和版本选择适用规则。现行值和未来变更分别给出，每项数值跟随其生效时间，
  便于核对当时适用的规则。
- 问答期对题目里的单一完整日期和原文明写的起始日做日历比较。只有发布日期、多日期或起始日不明时留给原文判断。
  标注相等时仍需核对具体时刻或维护完成条件，晚于起始日也只表示日期先后，是否仍适用依原文。

---

## 5. 数据存储（`app/core/store.py`，SQLite，`SCHEMA_VERSION = 4`）

| 表 | 作用 |
|---|---|
| `meta` | 键值元信息（含 `schema_version`） |
| `documents` | 抓取到的页面：URL、标题、来源类型、状态、时间 |
| `chunks` | 分块正文 + SimHash ± 可选向量；`chunks_fts` 是 FTS5 索引 |
| `facts` | 原子知识条目：主题/标签/可信度/extraction/version/effective_from/date_kind/sim_bucket；`facts_fts` 是 FTS5 索引 |
| `update_logs` | 每轮更新的计数与结果（界面「更新报告」的数据源） |
| `topic_queue` | 待更新主题队列，含连续重试次数及下次可执行时间 |

索引：`idx_documents_source`、`idx_documents_updated`、`idx_chunks_doc`、
`idx_facts_topic`、`idx_facts_status`、`idx_facts_title`、`idx_facts_bucket`。

- 老库自动补列（`_migrate()`）+ 回填 `sim_bucket`；`ALTER TABLE` 之前不能建依赖新列的索引。
- `status` 有四种：`active`、`conflict`、`superseded`、`revoked`。检索只读前两种，
  所以撤回名单把已证伪页面标成 `revoked` 就能让它同时退出切片与条目检索，记录仍留在库里可复核。
- 暂停来源通过 SQLite 连接上的临时视图退出活动查询。对老库，暂停会保留原表中的记录和原有状态。
  BWIKI 暂停以异环专区路径为范围。旧条目若合并过该站内容，也会从活动证据中排除，等待按独立原文复核。
- 检索是**纯词法**匹配：`app/core/chunk.py` 把中文切成 bigram、英文/数字整词保留，
  再拼成 FTS5 `MATCH` 串。因此**中英跨语言检索不通**，
  详见 README 首屏的 Chinese-first 说明。
- 可选向量检索（embeddings API）默认关闭，仅作为增强。

### 自动更新调度（`app/core/autoupdate.py`）

- 配置主题按顺序轮转，并与可执行的待补主题交替。轮转位置保存在 SQLite，应用重启后继续。
- 临时搜索或抓取故障会保留主题，依次在 5、10、20、40、60 分钟后开放重试。连续失败时退避维持在 60 分钟，抓取器的站点冷却时间更长时取较长时间。后台每 5 分钟检查一次，重试独立于正常更新周期。
- 聊天再次识别出同一资料缺口时，已处理主题可以重新入队。仍在等待的主题保留现有退避时间。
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
| 日期/版本抽取 | `app/core/versioning.py` |
| 检索与排序 | `app/core/store.py`（`search_facts` / `search_chunks`） |
| 问答链路与提示词 | `app/core/rag.py` |
| HTTP 接口 | `app/server/api.py` |
| 界面 | `app/web/index.html` / `style.css` / `app.js` |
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
