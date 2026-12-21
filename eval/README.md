# 评测集说明（eval/）

这组文件用来判断一次质量改动让答案更准了还是更差了。
没有它，检索、抽取、可信度调整只能靠主观判断。

评测集是评测用数据，不随程序分发，不入 exe，也不入种子库。

---

## 1. 文件一览

| 文件 | 内容 |
|---|---|
| `eval_set.json` | 主评测集：60 题，人工审核过（`review.status` 为 ok / fixed / drop） |
| `eval_api.json` | 21 题，聚焦结构化接口来源（MediaWiki 模板 → 原子条目）的抽取质量 |
| `eval_tables.json` | 18 题，聚焦表格类数值（角色初始数值、弧盘效果等） |
| `accuracy_cases.json` | 6 道手工编写的准确性回归题，涵盖版本时效、来源冲突和部分可答。题目、参考答案和虚构来源都在同一快照里 |
| `grading_regressions.json` | 保存实际模型的标题与正文矛盾错答，以及区分两个生效日期的对照答法 |
| [`real_snapshot_cases.json`](real_snapshot_cases.json) | 12 道基于 2026-09-22 种子快照的真实资料题。维护者复核 3 道，AI 对照国服官网公告核实 9 道，全部纳入离线回归 |
| `real_snapshot_grading_regressions.json` | 真实资料错答与对照答法，覆盖折后实际售价、逐项资格判断、撤回来源及缺少依据的归因 |
| `version_cases.json` | 18 道版本回归，检查 1.3 至 1.6 的版本名称、公告时间、活动与跨版本对比 |
| [`cn_maintenance_20261126.json`](cn_maintenance_20261126.json) | 9 道国服维护公告题，核对具体时段、资格、补偿等内容能否在前三条摘要中找到 |
| `first_run_cases.json` | 无模型首次提问的短问回归，检查维护补偿的可见出处，以及薄荷生日能否保持首条命中 |
| `kb_report.json` | 2026-09-21 原始种子的历史体检报告。当前资料用下方的 `tools/kb_report.py` 重算。 |
| `report-*.json` | 运行产物，不提交（`.gitignore` 已忽略）。每次跑评测都会新生成一份，文件名含时间戳，`--tag` 可加自定义标记 |

历史运行报告可按[本地清理与保留范围](../docs/development.md#本地清理与保留范围)归档。复核时解压到单独目录，按时间和标签选取报告。保留题集、审核记录和 `kb_report.json`。

历史备份 `eval_set.json.bak` 已删除，不随仓库提交，也不再需要。

---

## 2. 题目结构（`eval_set.json` → `items[]`）

```json
{
  "id": "q001",
  "question": "……",
  "expected_points": ["期望要点 1", "期望要点 2"],
  "expected_sources": ["https://…"],
  "category": "角色 / 剧情 / 玩法 / 系统 / 活动 / 术语 / 成就",
  "difficulty": "easy / medium / hard",
  "answerable": true,
  "review": { "status": "ok", "comment": "复核结论：…" }
}
```

字段语义：

- `expected_points`：必须来自知识库的要点列表，0–4 条。覆盖率就是按它逐条判分的。
- `expected_sources`：可接受的来源 URL。报告分别统计最终证据是否包含其中一页，以及答案是否实际引用其中一页。
- `required_evidence_sources`：准确性题中必须出现在证据里的所有页面，例如同一规则的新旧公告。
- `expected_unknowns`：「部分可答」题的未确认项。答案要明确指出哪些信息无法确认。
- `excluded_sources`：具体已撤回的来源和页面名。判分核对回答有无建议把这些页面用作证据。
- `answerable`：`false` 表示「任何可爬来源都查不到这个数据」。这类题考的是该拒答时能否拒答，
  而不是答对。
- `review.status`：
  | 值 | 含义 |
  |---|---|
  | `pending` | 仅初标、关键依据不足或来源冲突尚未查清的候选题 |
  | `ok` | 题意与判分要点已经人工确认，或已逐项对照适用的官方公告核实 |
  | `fixed` | 人工修正过（要点/来源/标签可能改过） |
  | `drop` | 剔除，不参与评测 |
- `review.comment` 记录核对日期、方式和理由。`kb_gap` 题必须留下说明，否则 `tools/quality_check.py` 会判失败。不要往 JSON 里加自由字段，结构由 `tools/quality_check.py` 校验。

**公告题的采纳标准**

核对区服、版本、适用日期和具体对象，确认公告原文支持题目的参考答案，保留来源链接与原文片段。AI 能从公告直接核实的题可标为 `ok`，无需维护者重复确认。记录中写明实际核对方式。若公告只列计划，不能据此断言实际执行时间。

部分可答题将已知事实写入 `expected_points`，将所用公告和快照未说明的细节写入 `expected_unknowns`。确认这两部分的范围后即可采纳，作答时仍须明确指出缺口。若题目要求一个具体数值却没有可靠依据，也没有把识别缺口列为考点，先保留 `pending`。

补充标签写在 `tags` 里，由人工标注：

`kb_gap` 是题目里的顶层布尔字段，也就是 `"kb_gap": true`，不是写在 `tags` 数组里。评测时
评测会把它复制进结果行的 `tags` 字典，`tools/run_eval.py` 中的 `split_scored()` 据此归类。

- `kb_gap`：知识库缺口题，不计入要点覆盖率，但仍计入编造统计。「库里没有」不等于「可以编」。
- `time_sensitive`：时效敏感题，答案会随版本更新变化。

> 当前状态：`eval/eval_set.json` 60 题里只有 `q057` 标了 `kb_gap: true`，而它的
> `review.status` 是 `drop`。也就是说现在没有在跑的缺口题，缺口规则本身仍有断言与
> `tools/kb_gap_report.py` 覆盖。真要补缺口题时，要同时把 `review.status` 设为 `ok`/`fixed`。

缺口题单独统计的原因：它们如果算进覆盖率分母，分数会随模型输出抖动
（实测 q035 在 2/2 与 1/2 之间跳），看起来像数据退化。这是 `tools/run_eval.py` 中 `split_scored()`
的职责，`quality_check.py` 对它有直接断言。

---

## 3. 怎么跑

离线来源回归使用全新临时库、仓库内的种子、FTS5，以及固定的 `top_k=8`、`min_relevance=0.05`。
CI 读取三份既有题集中已审核、可回答且有预期来源的 82 道题，并保留逐题报告。2026 年 11 月 19 日完成替代来源复核后，82 道均可评分。将来若题目只依赖暂停来源，报告会在 `deferred` 中保留原题等待补证。
准确性题使用自带的虚构来源，版本和数值仅在测试快照内成立。

[历史快照题](real_snapshot_cases.json)的 `source_anchors` 保存核实依据。新题尚在 `pending` 时，可用 `--include-pending` 另跑离线检查，不计入常规成绩。
[国服 11 月 26 日维护公告](cn_maintenance_20261126.json)有 9 道独立回归题，与历史快照题一样使用完整内置种子。

`required_evidence_text` 按 URL 指定必需的文字片段。同一条证据须来自指定页面并包含该页所列的全部片段。即使命中链接，缺少所问的时段、价格或条件也不能通过。

报告同时列出完整证据和前 1、3、5 条可见摘要的命中数。可见摘要与程序本地直出共用 400 字截取规则。单版本题优先核对第一条，比较题在前三条中核对双方。题面没有对应资料的反例由 `python -m unittest tools.test_maintenance` 在隔离的旧库中验证，不计入有来源可命中的题数。

题集或单题可用 `visible_top_k` 指定检查本地直出的前几条摘要，取值 1 至 5。公告专项在前三条内核对具体时间、资格等文字，首次提问专项还要求薄荷生日的来源和日期出现在第一条。

~~~powershell
# 与 CI 一致的六组离线检索检查，历史版本题固定在 v1.2.4 资料
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --tag source-baseline
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --base-only --set eval/version_cases.json --tag versions
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --set eval/accuracy_cases.json --seed eval/accuracy_cases.json --tag accuracy-cases
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --set eval/cn_maintenance_20261126.json --tag cn1126
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --set eval/first_run_cases.json --tag first-run
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --set eval/real_snapshot_cases.json --tag checked-snapshot

# 本地对照实验，固定旧库再跑主基准，与默认增量路径分别保存结果
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --base-only --tag source-baseline-frozen

# 当前公告、1.6 与历史卡池补充题，单独报告待审题
foreach ($set in @('version_current','cn_16','cn_history')) {
    .venv\Scripts\python.exe tools\run_eval.py --retrieval-only --set "eval/$set.json" --include-pending --tag $set
    if ($LASTEXITCODE -ne 0) { throw "$set 未通过" }
}

# 另测旧库缺证、错误补查、追问和更新恢复
.venv\Scripts\python.exe -m unittest tools.test_maintenance

# 可选，新增待核实题后，将它们与已核实题一起检查
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only --set eval/real_snapshot_cases.json --include-pending --tag all-snapshot
~~~

### 离线检索验收记录

#### 2.0 本地预览

2026-12-22，资料批次 `cn-20261222.2`（`77/82` 为最新实测；下方分表其余行沿用同日 `cn-20261222.1` 基线记录）。原六组的 129 道来源回归均满足各题的证据要求。下表把原六组、冻结对照、三组补充题分开。前 1、3、5 列分别统计在该范围的可见摘要里找到所需证据的题数。参见[完整验收范围](../docs/validation-v2.md)与 [25 题本地模型端到端抽检报告](../docs/llm_eval_sample_20261222.md)。

| 题组 | 运行时使用的资料 | 通过题数 | 前 1 条 | 前 3 条 | 前 5 条 |
| --- | --- | ---: | ---: | ---: | ---: |
| 主基准 | `cn-20261222.2` | 82/82 | **77** | **81** | 82 |
| [版本公告与对比](version_cases.json) | `--base-only` 冻结旧库 | 18/18 | 17 | 18 | 18 |
| [构造快照](accuracy_cases.json) | 题集自带的独立资料 | 6/6 | 2 | 6 | 6 |
| [国服维护公告](cn_maintenance_20261126.json) | 随包增量 | 9/9 | 9 | 9 | 9 |
| [首次提问](first_run_cases.json) | 随包增量 | 2/2 | 2 | 2 | 2 |
| [历史快照](real_snapshot_cases.json) | 随包增量 | 12/12 | 9 | 12 | 12 |
| 主基准对照 | `--base-only` 冻结旧库 | 82/82 | 72 | 80 | 82 |

| 补充集（含 `--include-pending`） | 通过题数 | 其中待审 | 前 1 条 | 前 3 条 | 前 5 条 | 核对内容 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [version_current.json](version_current.json) | 18/18 | 6 | 17 | 18 | 18 | 正式公告发布后应采用的证据 |
| [cn_16.json](cn_16.json) | 12/12 | 12 | 11 | 12 | 12 | 预下载、开服延迟、棋盘时段与补偿条件 |
| [cn_history.json](cn_history.json) | 4/4 | 4 | 4 | 4 | 4 | 9 月国服卡池纠错 |

34 道补充题中有 22 道标为 `pending`，与其他题组有重叠。命中证据不会自动改为人工复核通过。主基准对照使用同一组题，单独列出便于区分程序与资料的影响。请勿把这些运行合并成独立题数或模型正确率。离线评测不调用回答和判分模型。

#### v1.2.4 正式版

2026-12-14，v1.2.4 在隔离库中通过以下六组检查。**129/129 表示检索结果满足各题的证据要求**。本轮没有调用答题或判分模型，无法据此推算生成答案的准确率。

| 题组 | 通过题数 | 前 1 条命中 | 前 3 条命中 | 前 5 条命中 |
| --- | ---: | ---: | ---: | ---: |
| 来源基线 | 82/82 | 63 | 80 | 82 |
| 版本公告与对比 | 18/18 | 17 | 18 | 18 |
| 虚构快照的准确性题 | 6/6 | 2 | 6 | 6 |
| 国服维护公告 | 9/9 | 9 | 9 | 9 |
| 首次提问 | 2/2 | 2 | 2 | 2 |
| 历史快照 | 12/12 | 9 | 12 | 12 |
| **合计** | **129/129** | **102** | **127** | **129** |

三列命中数按摘要范围分别累计。版本题里，17 道单版本题要求第一条就给出依据，另 1 道对比题要求前三条覆盖双方。测试缺少公告时是否会误用旧版资料，另见[维护专项](../tools/test_maintenance.py)和[本地发行核验](../docs/development.md#本地发行核验)。

历史快照 12 题均要求在前三条摘要内找到依据。原有 3 道人工复核题的判分要点不变。其余 9 题逐项核对公告正文，其中 6 题可完整回答，3 题要求明确指出公告未提供的细节。当前该题集没有待核实题，使用 `--include-pending` 时结果相同。

核对历史题时，`nte-version-cutoff` 要同时找到快照日前已经发布的 1.3 更新公告和 1.4 前瞻，不能借用后来的公告。`nte-heist-reopen` 要检查两次维护中的「粉爪大劫案」关闭和重开安排，查看前几条摘要能否读到两个日期各自的原文。

### 模型答题与判分

模型评测也默认创建全新的临时库。请在 `.env` 配置模型，或者用 `--data-dir` 指向带 `config.json`
的评测目录。若要更换 `--seed`，请为它使用空库。

```powershell
# 全部（自动跳过 review.status == "drop" 的题；默认只用本地知识库）
.venv\Scripts\python.exe tools\run_eval.py

# 用同一快照跑六道准确性题
.venv\Scripts\python.exe tools\run_eval.py --set eval/accuracy_cases.json --seed eval/accuracy_cases.json --tag accuracy

# 用内置种子评测历史快照题。模型模式默认跳过 drop，可能包含新加的 pending 题
.venv\Scripts\python.exe tools\run_eval.py --set eval/real_snapshot_cases.json --tag real-snapshot

# 只跑前 20 题
.venv\Scripts\python.exe tools\run_eval.py --limit 20

# 允许联网补齐（会真实搜索 + 抓取；默认关闭以保证可复现）
.venv\Scripts\python.exe tools\run_eval.py --web

# 给报告打标记，便于改动前后对比
.venv\Scripts\python.exe tools\run_eval.py --tag before-fix
```

答题和判分共用配置的模型。报告会记录种子 SHA-256、模型与检索设置、完整回答、带编号的引用，
以及答题时送进模型的证据。评测保存同一次检索的证据，供判分和人工复核。报告是本地产物，
分享前请核对其中的题目、回答和资料原文。

---

## 4. 指标与报告

`metrics` 字段（打印到控制台，也写进 `report-*.json`）：

| 指标 | 含义 |
|---|---|
| 要点覆盖率 | 计分题的平均覆盖比例（核心指标） |
| 完整覆盖率 / 完整覆盖题数 | 要点全中的题数比例 |
| 矛盾题数 | 回答在同一适用范围对同一必答要点给出互相矛盾结论的题数。该要点不给覆盖分 |
| 撤回来源误荐题数 | 回答建议玩家把被该题明确排除的页面用作核对来源的题数 |
| 证据来源命中率 | 最终证据里包含任一 `expected_sources` 的比例 |
| 引用命中率 | 答案引用了任一 `expected_sources` 的比例 |
| 引用支持率 | 判分认为引用内容支持对应事实结论的题目比例 |
| 应保留项覆盖率 | 部分可答题明确说明哪些信息无法确认的比例 |
| 拒答正确率 | 应拒答题里回答「资料未涵盖」的比例 |
| 疑似编造题数 | 出现具体但缺少适用证据支持的说法，例如用旧版数值回答现行规则 |
| 缺口题编造题数 | 知识库缺口题上的编造数（最危险的一类） |
| 答题失败题数 / 判分失败题数 | 两种失败分别计数。无效评分不进入覆盖率分母，有此类失败的运行以退出码 1 结束 |
| 平均延迟ms / 总耗时秒 | 性能参考 |

判分标准，也就是要点覆盖、是否拒答、是否编造，写在 `tools/run_eval.py` 的 `GRADE_SYSTEM` 里。
报告的 `diagnostics` 提示复核入口。出现 `expected_evidence_missing` 时看检索；出现
`citation_does_not_support_claim`、`required_point_missing` 或 `uncertainty_missing` 时，
对照 `evidence_context` 复核证据排序和回答。模型判分适合筛查。公告题按上述采纳标准逐项核对，有争议的结论保留待查。
`contradicted_point` 表示至少一个要点有冲突，`contradicted` 数组标出具体要点。这类答案也会判为引用未完整支撑结论。
检查时同时看标题、摘要、表格和正文。准确标明不同日期、版本或出处的不同数值可以并列。
判分结果只对当前知识库快照成立：知识库更新后，`kb_gap` 与 `time_sensitive` 标签都需要重新确认。

---

## 5. 出题与体检

每次出题建议使用新的 `--out` 文件名。写入已有文件前，工具会先将旧内容保存到同目录的 `.bak`。如果已有同名备份，新备份的文件名会加上唯一编号。需要找回复核记录时，请查看对应的备份。

```powershell
# 生成候选题（必须先配好模型：.env 里 NTE_RAG_DEV_ENV=1 + NTE_RAG_DEV_LLM_*；
# 本工具没有 --with-llm 开关，它始终调用模型。生成后逐题核实，按上述标准写明 review.status 和 review.comment）
.venv\Scripts\python.exe tools\build_eval_set.py --count 60 --out .eval_candidates/candidates.json

# 用数据库副本出题。先退出程序，将要评测的数据库复制为 .eval_build/knowledge.db。
.venv\Scripts\python.exe tools\build_eval_set.py --count 60 --from-db --out .eval_candidates/db-candidates.json

# 知识库体检报告（不调用模型）
.venv\Scripts\python.exe tools\kb_report.py
.venv\Scripts\python.exe tools\kb_gap_report.py

# 把人工写在 JSON 行尾的中文批注迁移进 review.comment（JSON 本身不支持注释）
.venv\Scripts\python.exe tools\repair_eval_notes.py            # 先看会改什么（dry-run）
.venv\Scripts\python.exe tools\repair_eval_notes.py --apply    # 实际写入
```

数据规则与来源取舍见 [docs/architecture.md](../docs/architecture.md) 与
[docs/data_sources_cn.md](../docs/data_sources_cn.md)；
跨源一致性与判例见 [docs/consistency_review.md](../docs/consistency_review.md)。
