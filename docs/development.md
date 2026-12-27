# 开发、打包与踩坑记录

README 只保留**用户使用**部分（快速开始、使用说明、常见问题、数据来源与授权）。
这一页收录与使用者无关的专业内容：评测集怎么跑、环境搭建与依赖、运行与调试、开发期 `.env`、
自带诊断工具、重建种子知识库、打包与发布、发布前验证、平台适配、项目结构与入口文件说明，
以及开发过程中踩过的坑（无控制台陷阱、GBK 控制台、MediaWiki JSON 被当 HTML 抽取、PowerShell 编码等）。

返回入口：[`README.md`](../README.md) ｜ 架构与取舍：[`architecture.md`](architecture.md) ｜
评测集说明：[`../eval/README.md`](../eval/README.md)

发布 Windows 新版请按[正式发版清单](#正式发版清单)操作。收尾时核对[清理与保留范围](#本地清理与保留范围)，再补充[发版验收记录](#发版验收记录)。

> 这一页各部分的写作时间不同，正文里出现的数字（断言数、体积、哈希）都是**各自那一步的快照**：
> 断言总数以当次 `tools/quality_check.py` 的输出为准，发行附件的哈希以对应 Release 的 `SHA256SUMS.txt` 为准。

---

## 2.0 本地验收

本地预览的测试对象、结果和隔离步骤见[2.0 验收记录](validation-v2.md)。下方[本地发行核验](#本地发行核验)保留 v1.2.4 当时的数据。不要用旧版发行数字判断新版的新装库。

在仓库根目录使用锁定环境。[`tools/check_client_v2.py`](../tools/check_client_v2.py) 会以空配置启动本机服务，通过独立的 Edge 无头配置验证离线向导、问答、角色与弧盘对比、时间线和增量导出。`layout.json` 中 `layouts` 是 192 组基础布局，另有 `artwork_layouts` 64 组自选外观和 `portrait_layouts` 128 组人物封面，共 384 组。每次使用新的输出目录。

```powershell
.venv\Scripts\python.exe -m unittest discover -s tools -p "test_*.py"
node --test tools/test_player_ui.cjs
.venv\Scripts\python.exe tools\quality_check.py
$out = Join-Path '.shots' ('preview-2-' + [guid]::NewGuid().ToString('N'))
.venv\Scripts\python.exe -m tools.check_client_v2 --out $out
.venv\Scripts\python.exe tools\secret_scan.py
```

Windows 单文件与目录版由同一批次构建。运行 `.venv\Scripts\python.exe tools\release_checks.py verify <批次路径> --port 0` 时把占位符替换成实际批次目录。命令会校验清单、解压 ZIP 并分别验证两个成品。请只把干净新库的截图放到 `docs/screenshots/v2`。完整用户数据、运行时配置、模型凭据及资料快照都不参与构建。上面的命令不发布任何内容。

改动公告或问答时，可先运行 `.venv\Scripts\python.exe -m unittest tools.test_freshness tools.test_official_sync`。重点核对无模型、无结果、预览取消、检查不完整和重新启用模型后的历史边界。检查实现时从[问答与资料更新](architecture.md#3-问答入库与资料更新)进入。

## 评测

「这次改动到底让答案更准了还是更差了」不能凭感觉判断，因此仓库里带了一套可复跑的评测集，
放在 [`eval/`](../eval/README.md)（评测数据**不随程序分发**，不进 exe、不进种子库）：

| 文件 | 内容 |
|---|---|
| [`eval/eval_set.json`](../eval/eval_set.json) | 主评测集 **60 题**，人工逐题审核过（`review.status` = ok / fixed / drop） |
| [`eval/eval_api.json`](../eval/eval_api.json) | **21 题**，聚焦结构化接口（MediaWiki 模板 → 原子条目）的抽取质量 |
| [`eval/eval_tables.json`](../eval/eval_tables.json) | **18 题**，聚焦表格类数值（角色初始数值、弧盘效果等） |
| [`eval/kb_report.json`](../eval/kb_report.json) | 2026-09-21 的历史体检报告。`tools/kb_report.py` 默认统计仓库审计档案，核对 Windows 包时用 `--seed` 指向解压后的 `_internal/seed/seed_kb.json`。 |

**日常回归**可直接运行下面的命令。第一条使用临时库，检查上面三份题集中符合条件的问题能否命中预期来源。第二条默认检查题目要点在 `seed/seed_kb.json` 中有没有依据。两者都无需联网或模型 Key。

```powershell
.venv\Scripts\python.exe tools\run_eval.py --retrieval-only
.venv\Scripts\python.exe tools\kb_gap_report.py
```

CI 还单独核对准确性题、国服维护公告、首次提问示例、[冻结版本题](../eval/version_cases.json)和[历史快照题](../eval/real_snapshot_cases.json)。2.0 另跑当前公告、国服 1.6 及历史卡池三个补充集。各组命令、完整模型评测及判分规则见[评测说明](../eval/README.md#3-怎么跑)。本地生成的 `eval/report-*.json` 无需提交。

补录版本公告时，保留旧版资料缺失的场景。运行 `python -m unittest tools.test_maintenance`，核对离线缺证、错误网页、联网失败、正确网页入库和升级复用。前瞻与正式更新按不同出处记录。检查可见摘要时，除命中链接外，还要核对预期版本、名称或日期确实在摘要中。

**公告可直接作为验收依据。** AI 已对照官方原文核实区服、版本、适用时间和所问事实时，可将该题标为 `ok`。保留公告链接和原文片段，在 `review.comment` 中注明核对日期和方式，无需维护者重复确认。部分可答题将缺失细节列入 `expected_unknowns`，不得把计划当成实际结果。若缺少关键依据或公告之间的冲突尚未查清，保留 `pending`。

---

## 环境搭建、运行与打包

### 环境要求

- Windows 10/11 x64
- Python 3.12（本仓库用 3.12.10 验证）
- 运行和打包应用无需 Node.js。运行界面测试需要 Node.js，无需安装 npm 依赖。

### 安装依赖

普通机器（推荐，一条命令）：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

> 关键是**用 venv 自己的解释器**装进 venv。不要用系统 `python` 跑 `pip install`，
> 否则依赖会落到全局 site-packages，而 `run.py` 用的是 `.venv` 里的解释器。

受限环境（沙箱、企业策略、受限账户）里的备用方式：

```powershell
python -m venv .venv
# 这类环境下 venv 里可能连 pip 都没有（ensurepip 被拦），所以用带 pip 的 Python
# 把包装进 venv 的 site-packages
python tools\pip_runner.py install --target .venv\Lib\site-packages -r requirements-dev.txt
```

> 受限环境里 `tempfile.mkdtemp()` 创建的目录（内部以 `0o700` 创建）会拒绝后续写入，
> pip 解包 wheel 会报 `[Errno 13] Permission denied`，所以要 `tools\pip_runner.py`：
> 它只是把 `mkdtemp` 换成默认权限实现，不影响产物。
> 若环境确实不能构建 `proxy_tools` 的旧式源码包，可用下面的命令应急解包模块：
> ```powershell
> python tools\fetch_pure_sdist.py proxy_tools --target .venv\Lib\site-packages
> ```
> 单纯解包不会安装其 `.dist-info`，也不会补齐 `pywebview` 的其他依赖。此时模块能导入，
> 但 `importlib.metadata.version("proxy_tools")` 和 `pip check` 仍会把它视为未安装的发行版。
> 验收锁定闭包或构建发行包时，请回到能正常构建 sdist 的全新环境，用
> `-r requirements-dev.txt -c requirements.lock.txt` 安装后再跑 `pip check`。

### 运行与调试

```powershell
# 开发态启动（打开桌面窗口；--no-window 用浏览器，--headless 只起服务）
.venv\Scripts\python.exe run.py

# 只起服务，不打开界面
.venv\Scripts\python.exe run.py --headless --port 8765

# 使用全新临时库离线自检，检查鉴权、接口、知识库和问答流
.venv\Scripts\python.exe run.py --selftest

# 窗口冒烟测试：开窗数秒后自动关闭（退出码 2 = 本机 WebView2 不可用，属预期）
.venv\Scripts\python.exe run.py --window-test
```

> 也可以直接用 `.venv\Scripts\python.exe -m app.main <参数>`，效果相同。

自检结束后删除测试数据，默认只保留 `%TEMP%\NTE-RAG\selftest_report.json`。设置了 `NTE_RAG_DATA_DIR` 时，报告写入该目录，测试仍使用独立临时库。普通启动时同一数据目录只允许一个实例运行。浏览器模式可通过「关于」中的「退出本机服务」结束进程。

### 界面主题与壁纸

2.0 的配色、头像与封面见 [`app/web/appearance.js`](../app/web/appearance.js) 和 [`appearance.css`](../app/web/appearance.css)。修改后同时检查欢迎页、首页、窄屏和无图回退。标准包与自选图的范围见[外观说明](v2.md#调整配色和本机插画)。

`app/web/app.js` 的 `applyTheme()` 将深色、浅色和跟随系统三个选项写入 `ui.theme`。本机服务的端口会变，
将主题保存在程序配置里，重启后仍能沿用。界面图标来自 `app/web/index.html` 内联的 SVG sprite。

`app/web/style.css` 用两层背景显示用户选择的本机壁纸。默认 `contain` 居中保留整张图，后方用同图模糊填满留白。
选择「铺满裁切」时，`ui.wallpaper_fit` 改为 `cover`，并隐藏模糊底层。设置页的 16∶9 预览复用同一套
`background-size` 规则，避免高宽比和最大高度约束把竖图下半截裁掉。

### ⚠️ 窗口程序的「无控制台」陷阱

打包成 `console=False` 的窗口程序后，**双击启动时 `sys.stdout` 与 `sys.stderr` 都是 `None`**。
这会引发一类只在双击时出现、用命令行参数无法复现的崩溃：

- **uvicorn 默认日志格式器**（`uvicorn/logging.py`）在 `__init__` 里对 `sys.stdout.isatty()` 求值，
  `None.isatty()` 直接抛 `AttributeError`，被 `logging.config.dictConfig` 包成
  `Unable to configure formatter 'default'`，表现为**双击后弹「本地服务启动失败」**。
  本项目通过给 uvicorn 传 `log_config=None` 绕开了它（窗口程序本来也不需要它的彩色控制台格式）。
- **任何裸 `print()`** 都会抛 `AttributeError`；本项目统一走 `app/main.py` 的 `_say()`
  （stdout 为 None 时写空设备或落日志，绝不抛异常）。
- `logging.StreamHandler(sys.stderr)` 不能在 `sys.stderr is None` 时创建，`setup_logging()` 已做判断。

另有一个诊断开关 `--no-console`，它把 `sys.stdout/stderr` 置空，能精确复现双击时的状态。例如：

```powershell
# 复现「双击条件」下的完整自检（报告仍会写盘）
.venv\Scripts\python.exe run.py --selftest --no-console
```

`tools\verify_exe.ps1` 里的服务实跑与窗口冒烟测试**都带上了 `--no-console`**，
以覆盖这个盲区。

### 开发期配置 `.env`

复制 `.env.example` 为 `.env` 并填入自己的测试 Key：

```ini
NTE_RAG_DEV_ENV=1
NTE_RAG_DEV_LLM_PROVIDER=openai
NTE_RAG_DEV_LLM_BASE_URL=https://api.deepseek.com/v1
NTE_RAG_DEV_LLM_API_KEY=你的测试Key
NTE_RAG_DEV_LLM_MODEL=deepseek-chat
NTE_RAG_DEV_SEARCH_PROVIDER=bocha
NTE_RAG_DEV_SEARCH_API_KEY=你的博查Key
```

`.env` 有**两道闸门**，两道都满足才生效：只在非打包状态下起作用（`apply_dev_env()` 里的 `is_frozen()` 判断），
**并且必须显式写上 `NTE_RAG_DEV_ENV=1`**。没有这一行，整个 `.env` 会被忽略：写入的只是**空着的**密钥字段，
界面里已经保存好的 Key 不会被覆盖。`.env` 已被 `.gitignore`、`.spec`、`secret_scan.py` 三重排除。

> 进程级开关也走同一套前缀：`NTE_RAG_DATA_DIR` 指定数据目录、`NTE_RAG_PORTABLE=1`
> 强制便携模式（`=0` 强制 `%APPDATA%`）、`NTE_RAG_DISABLE_AUTH=1` 关闭接口鉴权
> （只给自动化测试用）。名字与读取规则集中定义在 `app/core/env.py`。

### 自带诊断工具

**离线检查**可在仓库根目录运行。记录通过数、失败数和跳过原因，具体要求见[贡献指南](../CONTRIBUTING.md)。

```powershell
.venv\Scripts\python.exe tools\quality_check.py --quiet
node --test tools/test_player_ui.cjs
.venv\Scripts\python.exe tools\secret_scan.py
.venv\Scripts\python.exe tools\crawl_probe.py --list
.venv\Scripts\python.exe tools\crawl_probe.py --from-seed --tables
.venv\Scripts\python.exe tools\kb_probe.py "薄荷" --use-seed  # 在 .probe_data 空库中导入种子，已有数据时复用该库
.venv\Scripts\python.exe tools\dedupe_report.py
.venv\Scripts\python.exe tools\consistency_report.py --file seed\seed_kb.json --show 40
```

**历史证据与在线诊断**请分开处理。BWIKI 已暂停，`tools/wiki_api_check.py --list` 可查看接口源配置，`tools/field_report.py` 和 `--caliber` 可复核本地缓存。要检查当前启用的来源，可单独运行下面的联网命令。

```powershell
.venv\Scripts\python.exe tools\crawl_probe.py --source official_lore
```

**模型评测**会调用配置的模型，使用收费接口时会产生费用。比较两份种子时使用相同的题集、模型和参数。下面两次运行各用一个全新的临时库。

```powershell
$oldSeed = Read-Host '输入旧种子 JSON 的完整路径'
if (-not (Test-Path -LiteralPath $oldSeed -PathType Leaf)) { throw '未找到旧种子文件' }
.venv\Scripts\python.exe tools\run_eval.py --set eval\eval_api.json --tag api-new
if ($LASTEXITCODE -ne 0) { throw '当前种子评测失败' }
.venv\Scripts\python.exe tools\run_eval.py --set eval\eval_api.json --seed $oldSeed --tag api-old
```

**写入操作**只在确认目标并备份后执行。下列工具会修改本地库、题集或生成文件。

| 目的 | 工具与注意事项 |
|---|---|
| 合并重复记录、应用冲突裁决 | 先用 `--data-dir` 指向测试库预览。确认后才为 `dedupe_report.py` 添加 `--merge`，或为 `consistency_report.py` 添加 `--apply`。 |
| 生成候选题 | `build_eval_set.py`、`build_api_eval.py` 用 `--out` 指向新文件，按[评测说明](../eval/README.md)逐题核实后再更新正式题集。前者调用已配置的模型，可能产生费用。后者读取历史缓存，可用 `--base-seed` 指定对照种子，跳过已有答案的题目。 |
| 修复题集批注 | `repair_eval_notes.py --apply --in-place` 会原地写回 JSON。先检查差异并保留副本。 |
| 核对 Windows 版本资源 | `make_version_info.py --check` 只校验。不加该参数时会生成资源文件。 |

### 更新发行截图

2.0 的仓库截图先用[新版界面验收脚本](#20-本地验收)生成。核对示例问答、来源和数据批次后再挑选截图。保留 v1.2.4 的原图和说明，避免让旧版下载用户寻找新版入口。下面的流程用于已打包版本的单独复核。

完整解压要核验的 ZIP。正式版用公开附件，候选版用同批次验收的 ZIP。在新解压的 `NTE-RAG` 目录另开 PowerShell，启动独立的数据目录，避免在截图里带入个人设置或聊天内容。

```powershell
$env:NTE_RAG_DATA_DIR = Join-Path $env:TEMP ("nte-shots-" + [guid]::NewGuid().ToString('N'))
.\NTE-RAG.exe --headless --port 8765
```

在仓库根目录另开一个 PowerShell。核对上一步的实际端口，若有变化，同步修改 `--port`。脚本通过无头 Edge 操作真实页面，先把图片写到临时目录。

```powershell
$out = Join-Path '.shots' ([guid]::NewGuid().ToString('N'))
.venv\Scripts\python.exe tools\make_readme_shots.py --port 8765 --fresh --width 1080 --height 800 --out $out
```

- **01 至 07** 由 [`make_readme_shots.py`](../tools/make_readme_shots.py) 生成。`--fresh` 会截取 01 并在首次使用向导中选择离线模式。已有配置时去掉它，只生成 02 至 07。检查版本号、资料数、第一条命中和出处，再把需要更新的图片复制到 [`docs/screenshots/`](screenshots/)。
- **08 和 09** 是单独实测的连续追问截图。用浏览器打开 `http://127.0.0.1:8765/`，关闭联网补查并保持模型未配置。按[两组示例](../README.md#按版本查公告和卡池)逐句提问，每组从空白会话开始。保留问题、来源卡片和追问结果，确认没有令牌、个人路径或私人对话。
- 后续若已收录示例中的版本或期次，改用确实缺资料的版本或隔离的旧库复查，同时更新图注和示例。保留原图时注明拍摄版本。完成后关闭本次启动的程序与测试终端。

### 开发排障记录

> 工具脚本都 import 了 `tools/_console.py`：Windows 控制台默认 GBK，
> `✅`/`✓` 这类符号编码不了会让 `print` 抛异常，这个坑发生过两次。
> `secret_scan.py` 在**成功**那一行崩掉，构建脚本因此误报「发现密钥泄漏」；
> `seed_builder.py` 则在抓完页面准备输出汇总时崩掉，白抓一轮。

> 另一个坑出在结构化接口上。抓取层原本对所有响应都跑 HTML 正文抽取
> （BeautifulSoup + trafilatura）。MediaWiki 的 JSON 响应里带原文，`<br>`、`<span>`
> 会被当成 HTML 标签吃掉，JSON 尾部整段消失 → 「不是合法 JSON」→ 一次 20 页的批量请求
> **整批判为失败**（弧盘 44 页里有 20 页因此丢了很久）。现在 `app/core/fetch.py` 会先看
> `Content-Type`：JSON 响应直接原样解码，不进 HTML 抽取。
> 断言里用本地 `http.server` 起了个返回 JSON 的假接口守住这条（`quality_check.py` 【6】）。

> **行内放行标记（合成样本专用）**：自检脚本 `tools/quality_check.py` 必须拿看起来像真密钥的合成串来验证脱敏
> 逻辑（`sk-…`、`X-API-KEY: …` 之类），这些合成串会被同一套门禁判成泄漏，
> 把 `tools/build_exe.ps1` 卡在第 3 步（2026-09-23 卡住过一次）。现在两种做法配合使用：
> 一是**运行时拼装**（`"sk-" + "a"*27`），源码里不存在可直接复制的完整串，这是首选做法；
> 二是确实要写成字面量时，在**同一行行尾**加注释 `# secret-scan: allow`。
> 标记只对该行生效、且必须写在 `#` 或 `//` 注释里；`.env` 里真实密钥的精确指纹
> **不受标记影响**，永远拦截。判据由 `quality_check.py` 【23】守住。

> **robots 语义与「抓回无关页面」（2026-09-24 发现）。** 在打包版里点
> 「立即更新」，报告里出现 5 条 `robots.txt` 相关错误，官网 `yh.wanmei.com` 每轮都被跳过。
> 查下来是 `allowed()` 只认 `status == "ok"`：官网的 `robots.txt` 是 **HTTP 200 但空文件**，
> 被判成 `missing`，而 `note()` 却写着「robots.txt 不存在，允许抓取」——行为与文案互相矛盾，
> 这句还作为「错误」写进了更新报告。现在按 RFC 9309 处理：404 或 200 空文件都算
> 「站点没有声明任何规则」→ 允许抓取；只有读不到（网络错误、403、超时、5xx）才保守不抓。
> 回归断言【31】。修复后实测官网可以抓取（正文 181 字符——官网是 JS 壳，只够当叙事来源）。
>
> 同一轮还有一批「跟游戏无关」的页面进了库：`hanyuguoxue.com`、`hgcha.com` 的汉字字典页
> （搜索把「异环 地图 区域 探索」拆出了「异」这个字，返回字典条目），以及 B 站视频页
> （抓到的正文只有标题与推荐列表）。`quality.validate_page()` 只看长度、信息密度、
> 跨作品污染，字典页又长又密，全部放行——**搜索层的分词质量不该由清洗层兜底**，
> 现在在入库层加了两道默认闸门：字词/字典站与视频页进预置黑名单（发请求之前就跳过），
> 社区来源的页面要求标题或正文里出现主题词（默认取各更新主题的共有词「异环」）。
> 百度百科整站保留（那里有正经《异环》词条），只封 `hanyu.baidu.com` 子域；
> 官方站与 wiki 站不受主题闸门约束（BWIKI 模板页标题本来就不带游戏名）。
> 已入库的 6 篇垃圾页连同 16 个切片一并删掉。
>
> **「关于」页要能脱离 README 单独读（2026-09-24）。** 那一页原本只有免责声明、项目背景与运行信息，
> 不读 README 就看不出这程序能干哪些事、资料从哪来、代码与资料各是什么许可。现在补了
> 「这个程序能做什么」（五个页签各自的作用 + 内置资料规模）与「授权与许可」（代码 MIT、
> 内置资料走 `DATA_LICENSE.md`、依赖与署名见 `THIRD_PARTY_NOTICES.md`、不含官方美术素材），
> 抓取那条也补上预置黑名单与主题词闸门。顺带修掉一处不准确：设置页写的是「模型 API（必填）」，
> 但没配模型时程序会退化为「本地资料直出」，并非不可用——现在改叫「可选」，`README.md` 同步。
> 当时通过 `tools/make_readme_shots.py` 重拍 06 和 07，并用 Pillow 在像素不变的前提下压缩，分别从 372 KB / 410 KB 减至 343 KB / 399 KB。
> 现在的操作步骤见[更新发行截图](#更新发行截图)。若 Edge 无响应，只处理本次脚本创建的测试进程与独立配置目录。

> **更新报告的计数口径（2026-09-24 发现）。** 这轮日志写着「抓取 17 页，
> 过滤低质量页面 1 页，8 条错误」，可同一批主题里实际只碰到 **15 个不同页面**。查出来是三个原因：
> ①按 robots 规则主动跳过的页面（官网 3 次、百度百科「异」2 次）被当成失败写进了「错误」；
> ②被清洗层拒收的那 1 页同时进了「过滤」和「错误」；③内容没变的重抓在判断 `changed` 之前
> 就把 `pages` 加了 1，所以重复抓到的页面也算「新页面」。现在报告拆成六个计数：
> 「取到正文 / 新页面（+ 内容未变）/ 按 robots、黑名单规则跳过 / 过滤 / 抓取失败 / 错误」，
> 且 `取到正文 = 新页面 + 过滤 + 内容未变`；错误明细不再每个主题只留前 3 条。
> 更新页的状态卡同步改成同一套说法（以前只有一个「抓取 N 页」，看到「抓取 17 页却新增 0 条」
> 会以为更新没起作用）。**`ingest_sources()` 那条内置数据源路径有同样的「被拒页面同时进过滤与错误」
> 写法，这一处刻意未改**——它的错误列表被 `tools/seed_builder.py` 与 `tools/wiki_api_check.py` 消费，
> 改动影响面更大。回归断言【32】。
>
> **「同一个问题出现两个矛盾说法」（2026-09-24 发现），根因在一张已证伪的页面上。**
> 以截图 02/03 里那句「薄荷的生日是哪天？」为例：生日早就人工核对过是 6月1日，
> 为什么助手还是答「一条写 6月1日，另一条结构化字段写 8月20日」。查下来，条目层只剩人工裁定过的
> `薄荷·生日 = 6月1日`，8月20日 是 **BWIKI 薄荷页的正文切片**——那张页面早前被查实技能抄自另一款游戏的
> 角色、人物故事抄自同站早雾页、生日与 CV 与同站娜娜莉页相同，当时只删了它派生的 13 条条目、
> 给 6 条打了「存疑」，**页面本身仍以 `active` 留在库里**，检索层继续把它当证据送进提示词。
> 只删字段不够，因为这张页面没有任何一个字段能证明可信。
> 现在新增 `app/core/curation.py`：一份「已证伪页面」名单 + `KnowledgeBase.revoke_source()`，
> 把命中页面派生的 `documents`/`chunks`/`facts` 全部置为 `revoked`（软撤回，记录留库供复核，
> 检索只读 `active`/`conflict`），写入侧、种子导入侧、老库启动迁移三处一起收。
> **种子文件本身不改**：改了它会变 `seed_fingerprint`、让所有老用户重导一遍，
> 所以过滤放在 `load_seed()` 里，名单放在代码里。修完重跑同一个问题，回答只剩「薄荷的生日是 6月1日」；
> 开发库 84 篇/747 条 → 83/744，发行库 82/685 → 81/682。回归断言【33】。
>
> **设置页与向导使用同一套连接检查。** 拉取模型和测试连接可接收扁平字段或按设置分区嵌套的请求。
> `_probe_config()` 在临时副本上调用 `_apply_config()`，采用与保存时相同的地址和密钥校验，探测不会写入配置。
> 回归时同时检查更换预设、只改变端口、只改路径、提交掩码和自定义地址留空。
> 还要确认切换主题或保存其他分区不会带上未提交的模型设置。详见[架构与数据流](architecture.md)。

> **CI 工作流被 GitHub 静默拒收（【35】）。** 推送之后，Actions 里出现两条
> `completed / failure` 但**一个 job 都没有**的记录，页面上写着 `Invalid workflow file:
> Unrecognized named-value: 'runner'`。根因是 `.github/workflows/ci.yml` 的工作流级 `env` 里写了
> `NTE_RAG_DATA_DIR: ${{ runner.temp }}\nte-rag-ci`：`runner` 上下文在工作流级的 `env` 里不可用，
> GitHub 在解析阶段就整份拒收，本地把同样的命令跑一遍完全看不出问题（本地验证过的是「命令在干净
> clone 里能过」，没验证「工作流文件能被接受」）。改法是把数据目录挪进自检步骤
> （`$env:NTE_RAG_DATA_DIR = $dataDir`，`$dataDir` 仍取自 `$env:RUNNER_TEMP`），工作流级只留字面量。
> 自检【35】钉住这条：工作流级不允许出现 `${{ }}`（注释行不计），数据目录必须在步骤里设置，
> 退出码 / 失败 0 / 全部通过 / 总数下界 / 密钥门禁 / 失败留档六项也一并钉住。回归断言【35】。

> **Dependabot 提过一个装不上的升级（【36】）。** PR 只改了 `requirements.lock.txt` 里的一行：
> `pydantic_core` 从 2.46.5 升到 2.49.0。`pydantic` 2.13.5 的元数据里写死了
> `pydantic-core==2.46.5`，应按该版 pydantic 声明的精确依赖锁定 core，单独升级 core 可能导致导入失败。
> CI 当时是绿的：`requirements-dev.txt` 装的是 `requirements.txt` 里的 `>=` 范围，
> 锁文件自身没有任何人校验，这类「绿着进来、装不上」的 PR 一直没人拦。改法有两处：
> `.github/dependabot.yml` 的 pip 段忽略 `pydantic-core`（要升就两个包一起升），自检【36】
> 钉住锁文件里的精确配套关系——凡是被另一个包用 `==` 精确固定的依赖，版本必须一致
> （带 extra / 环境标记或通配的不算），并按已装元数据把整份锁文件自动扫一遍。
> 配套值的更新方法写在【36】的注释里。回归断言【36】。

### 重建种子知识库

[`seed/seed_kb.json`](../seed/seed_kb.json) 保存冻结审计档案。`seed/updates` 中的后续批次按序叠加。两份打包配置都会调用 [`write_release_seed()`](../tools/release_seed.py)，过滤暂停来源、含暂停来源内容的混合条目及已撤回的事实。以下命令只检查仓库档案。核对随包数量时请读取同批 ZIP 中的 `NTE-RAG/_internal/seed/seed_kb.json`。

```powershell
.venv\Scripts\python.exe tools\seed_builder.py --inspect
```

若要重新采集，先检查 `.seed_build` 是否有要保留的中间库。未使用 `--resume` 时，工具会清空该工作目录。下面的联网示例只采集两个官网来源，单独生成候选文件，便于对照审核。

```powershell
$candidate = Join-Path '.archive' ("seed-" + [guid]::NewGuid().ToString('N') + '.json')
.venv\Scripts\python.exe tools\seed_builder.py --out $candidate --sources 'official_lore,official_news' --per-source-limit 8
```

如需额外的模型抽取，可在配置模型后添加 `--with-llm`，可能产生费用。替换仓库种子前复核来源、授权和资料差异，再跑离线回归。
仅在输出路径已有可读种子且原事实数大于零时，工具才会比较事实数量。默认情况下，数量减少会另存为 `*.partial.json`。写入新路径时需自行对比。

### 打包

从已冻结的发行源码根目录打开 Windows PowerShell。以下命令创建本次专用的 Python 3.12 x64 环境。后续命令沿用同一个 PowerShell 窗口中的变量。

```powershell
$releaseTemp = Join-Path ([IO.Path]::GetTempPath()) ('nte-rag-release-' + [guid]::NewGuid().ToString('N'))
$releaseEnv = Join-Path $releaseTemp 'venv'
py -3.12 -m venv $releaseEnv
if ($LASTEXITCODE -ne 0) { throw '创建发行环境失败' }
$releasePython = Join-Path $releaseEnv 'Scripts\python.exe'
& $releasePython -m pip install -r requirements-dev.txt -c requirements.lock.txt
if ($LASTEXITCODE -ne 0) { throw '安装锁定依赖失败' }
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\build_exe.ps1 -PythonExe $releasePython
if ($LASTEXITCODE -ne 0) { throw '构建失败，请查看本次构建日志' }
```

脚本核对依赖版本与依赖关系，生成 Windows 版本资源，执行源码检查，构建并扫描两种发行附件。当前批次的校验清单随附件写入同一目录。

两份 `.spec` 都通过 `tools/release_seed.py` 从仓库审计档案生成发行种子。导出使用程序本身的暂停来源规则，并把结果写到 `build/release-seed/`，供相应的 Windows 产物使用。

> 构建脚本自身还有两个坑，都不影响产物，但容易误判成「构建失败」：
> 1. **`tools/build_exe.ps1` 与 `tools/verify_exe.ps1` 必须保持 UTF-8 带 BOM**：无 BOM 时 PowerShell 5.1
>    按 ANSI 解码、中文注释会把字符串引号吃掉，报 `The string is missing the terminator`。
>    用编辑器改写这两个文件时容易丢掉 BOM，而一旦丢掉，本机自检会因此少掉 8 条断言
>    （`quality_check.py`【22】核对这两个文件的前三字节必须是 `EF BB BF`，正是按这个下界守住）。
> 2. **自检的 stderr 会污染构建脚本的退出码。** `app.main --selftest` 会把 INFO 日志写到 stderr，
>    PowerShell 5.1 又把原生程序的 stderr 包成 `NativeCommandError`；实测「管道」与 `2> 文件` 两种写法
>    都会让**整个构建成功却以退出码 1 结束**；脚本现在用 cmd 把 fd2 接到
>    `.build_selftest\<本次构建编号>\selftest_stderr.log`，PowerShell 看不到 stderr，完整日志仍留在磁盘上。

每次构建在独立目录完成，通过构建检查后移入 `dist` 下的新批次目录。历史候选包与便携数据保存在各自的目录中。

```
dist\windows-build-<批次>\NTE-RAG.exe
dist\windows-build-<批次>\NTE-RAG\
dist\windows-build-<批次>\NTE-RAG-onedir.zip
dist\windows-build-<批次>\SHA256SUMS.txt
```

> 压缩包里带顶层文件夹是刻意的：早先用 `Compress-Archive -Path 目录\*` 打出来的包里
> 没有这一层，解压会把 2600 多个文件倒进当前目录。现在传的是目录本身。
>
> `tools/make_version_info.py` 会在打包前生成 `assets/version_info.txt`（Windows 版本资源），
> 所以两个 exe 的属性面板里能看到产品名与版本号。版本号唯一来源是 `app/__init__.py` 的
> `__version__`；该文件是构建产物、**不提交**（`.gitignore` 已忽略）。

### 发布前验证

```powershell
$manifest = Read-Host '粘贴本次构建末尾打印的 SHA256SUMS.txt 完整路径'
$batchDir = Split-Path -Parent (Resolve-Path -LiteralPath $manifest -ErrorAction Stop).Path
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\verify_exe.ps1 -Batch $batchDir -PythonExe $releasePython -Port 0
if ($LASTEXITCODE -ne 0) { throw '本批次成品验收失败' }
```

该脚本会在**全新的空目录**里模拟用户首次拿到产物的场景，逐项验证：

1. 产物信息（体积、SHA256、形态自动识别）；
2. `--selftest` 独立自检：鉴权是否生效、静态资源是否齐全、知识库可读写、种子库是否导入、
   界面结构完整（`ui_markup`）、临时目录内壁纸字节往返一致（`wallpaper_roundtrip`）、SSE 正常完成且无错误（`chat_stream`）。
3. 窗口冒烟测试（`--window-test`，开窗数秒后自动关闭，不留残留）；
4. `--headless` 实跑：轮询 HTTP 健康检查，验证无令牌请求被拒绝（403）、带令牌可正常访问；
5. 干净目录中不含任何密钥配置；
6. 对 exe 二进制做密钥扫描；
7. 分发目录清洁度检查（不含 `.env` 与私钥文件）。

按批次验证会核对两个附件与 `SHA256SUMS.txt`，检查 ZIP 的目录结构，分别运行单文件 EXE 和从 ZIP 实际解压的 EXE。用 `-Exe` 可以单独排查某个程序。默认验收端口被占用时，可传 `-Port 0` 自动分配空闲端口。脚本会核对服务返回的版本和数据目录，并把单文件版的临时解包文件限制在本次验收目录内。仅排查问题时使用 `-KeepWorkspace` 保留该目录。

### 平台要求与验证结论

平台相关的要求与限制（与具体开发机器无关）：

| 平台要求 | 说明 |
|---|---|
| **仅 Windows** | 运行与构建都只支持 Windows 10/11 x64（构建脚本用 PowerShell 5.1 + PyInstaller） |
| **原生窗口依赖 WebView2 / .NET（pythonnet）** | 在**子进程**中探测并缓存结果，不可用时自动改用默认浏览器，功能一致、不会因此崩溃 |
| **密钥绑定 Windows 账户** | API Key 用 Windows DPAPI 加密，只有当前 Windows 账户能解密；换机器或换账户则自动失效并要求重填 |
| **构建脚本必须带 UTF-8 BOM** | `tools\build_exe.ps1`、`tools\verify_exe.ps1` 在无 BOM 时中文注释会导致 PowerShell 5.1 语法解析失败 |

v1.0.0 的历史验证记录（2026-09-24）：

- 单文件版与便携目录版**均全部验证通过**（自检 11/11、服务实跑、鉴权 403/200、种子库导入、
  两次二进制密钥扫描、`--no-console` 双击条件复现）；单文件版首次启动需自解包，数秒延迟属正常。
- 真实抓取（官网设定页与新闻列表、BWIKI 含 API 枚举、萌娘百科）无错误；真实模型问答正常
  （流式 2.7s / 731 字 / 8 条引用）；免 Key 的 DuckDuckGo 兜底返回 5 条结果；
  中文检索相关查询相关性 0.766、无关查询 0.000（正确触发联网）。
- 界面结构、图标与元素 id 一致性、壁纸接口往返与两层适配、向导回退结构均已自动化验证
  （见 `tools/quality_check.py` 和程序自检的 `ui_markup` / `wallpaper_roundtrip` / `starter_asks`）。
- 复现方式：把开发用 Key 填入 `.env` 后执行 `.venv\Scripts\python.exe tools\live_check.py`。

### 发布（GitHub Releases）

仓库里只放源码，不放构建产物。`dist/` 已被 `.gitignore` 忽略，任何 exe / zip 都不进版本库
（二进制会迅速把仓库体积撑大，而且 Git 无法给出有意义的 diff，也容易被误以为源码可直接运行）。
从已验收的提交打版本标签。按下面的清单完成发布，并用公开下载复核下列三个附件。

| Release 附件 | 用途 |
|---|---|
| `NTE-RAG-onedir.zip` | 推荐便携版。完整解压后从 `NTE-RAG\` 运行 `NTE-RAG.exe` |
| `NTE-RAG.exe` | 单文件版。启动时在 Windows 临时目录解包 |
| `SHA256SUMS.txt` | 构建脚本生成的两个附件的 SHA256 值 |

发布注意事项：

- GitHub 会自动为标签附带 *Source code (zip/tar.gz)*，那就是源码，不用自己再压一份；
- 不要提交 `dist/`（已忽略）、`assets/version_info.txt`（构建产物，已忽略）与 `data/`（运行时数据）；
- Release 说明里建议写明「中文优先、非官方、素材版权归原站」，与 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) 说法一致；
- 核验历史版本时，从[对应的发行页](https://github.com/chaly27yhy/nte-rag/releases)取得同一版本的清单和附件。重建的文件可能有不同的哈希，发布前保留实际上传的批次。

#### 正式发版清单

1. **冻结版本与源码。** 在发行分支更新 `app/__init__.py` 的 `__version__`、`CHANGELOG.md` 和 `SECURITY.md` 的支持版本。按[主页同步清单](#仓库介绍与项目主页的同步维护)核对中英文 README、资料署名、截图、图标及下载入口。用 `git status` 检查新增资源已纳入发行提交，记下 `git rev-parse HEAD`。可以从该提交的干净检出构建，避免把开发机的配置和知识库带进包里。
2. **打包与本地验收。** 若日常开发环境含额外工具，可用单独的 `.venv-release` 按锁文件安装，将解释器完整路径通过 `-PythonExe` 同时传给 `build_exe.ps1` 和 `verify_exe.ps1`。执行[打包](#打包)和[发布前验证](#发布前验证)中的命令，记下本次批次的完整路径。在隔离的数据目录中运行 `tools/quality_check.py --quiet`，确认退出码为 0、汇总为「失败 0」，记录本次通过数和跳过原因。核对两份 EXE 的 Windows 文件版本、首次启动导入的资料数量及本版改动。检查两个 EXE 中 16–256 像素的十档图标和浏览器页签。保留通过验收的整个批次供上传和回读比对。

   ```powershell
   $previousDataDir = $env:NTE_RAG_DATA_DIR
   try {
       $env:NTE_RAG_DATA_DIR = Join-Path $releaseTemp 'quality-data'
       & $releasePython tools\quality_check.py --quiet
       if ($LASTEXITCODE -ne 0) { throw '源码质量检查失败' }
   } finally {
       $env:NTE_RAG_DATA_DIR = $previousDataDir
   }
   ```

3. **推送、合并、打标签。** 在发行分支执行 `git push -u origin HEAD` 并向 `main` 创建 PR。待 GitHub 上范围依赖与锁定依赖两组检查通过后合并，其中包含界面检查、维护专项和六组离线检索回归。回到本地运行 `git switch main`、`git pull --ff-only origin main`，将 `git rev-parse HEAD` 与 GitHub 上的合并提交核对。用 `git diff <已验收的发行提交> HEAD --` 比较两棵源码树。若打包输入发生变化，从合并后的源码重新打包并验收。逐条执行下面的命令，给确认过的提交创建新的附注标签。

   ```powershell
   $version = & $releasePython -B -c "from app import __version__; print(__version__)"
   if ($LASTEXITCODE -ne 0) { throw '读取程序版本失败' }
   $tag = 'v' + $version.Trim()
   git tag -a $tag -m "NTE-RAG $tag" HEAD
   if ($LASTEXITCODE -ne 0) { throw '创建标签失败，请核对版本和已有标签' }
   git push origin "refs/tags/$tag"
   if ($LASTEXITCODE -ne 0) { throw '推送标签失败' }
   ```

4. **发布 GitHub Release。** 在 Releases 创建草稿，选择刚推送的标签，写明本版变化、Windows 下载方式和便携版升级时如何迁移 `data`。从同一个 `$batchDir` 上传上表三个附件，核对文件名与字节数后发布为最新正式版。标签触发的 `windows-release` 工作会另行构建和验收，并将结果保存在 Actions 的构建产物中。公开下载由这一步上传的 Release 附件提供。[发行页](https://github.com/chaly27yhy/nte-rag/releases)
5. **从公开入口下载验收。** 在仓库根目录运行下方 PowerShell，用新目录接收最新发行版的三个附件。它会检查最新版标签、GitHub 附件状态和字节数，并把每个下载文件与本地已验收批次逐一比较 SHA256。再核对清单、ZIP 结构与压缩数据完整性，并实跑公开下载的单文件版和解压后的便携版。两次验收都使用 `-Port 0` 自动选择可用端口。

   若 GitHub API 返回 `403 rate limit exceeded`，可在已登录 GitHub CLI 的环境中将下方获取 `$latest` 的一行换成 `$latest = gh api repos/chaly27yhy/nte-rag/releases/latest | ConvertFrom-Json -ErrorAction Stop`。确认版本号后，仍从公开下载链接取回附件，逐一核对大小和 SHA256。

   ```powershell
   $repoUrl = 'https://github.com/chaly27yhy/nte-rag'
   $latest = Invoke-RestMethod 'https://api.github.com/repos/chaly27yhy/nte-rag/releases/latest' -ErrorAction Stop
   if ($latest.tag_name -cne $tag -or $latest.draft -or $latest.prerelease) { throw "最新版与 $tag 不符" }
   $downloadDir = Join-Path $releaseTemp ('public-downloads-' + [guid]::NewGuid().ToString('N'))
   New-Item -ItemType Directory -Path $downloadDir -ErrorAction Stop | Out-Null
   foreach ($name in 'NTE-RAG.exe', 'NTE-RAG-onedir.zip', 'SHA256SUMS.txt') {
       $asset = @($latest.assets | Where-Object name -eq $name)
       if ($asset.Count -ne 1 -or $asset[0].state -ne 'uploaded') { throw "公开附件异常：$name" }
       $file = Join-Path $downloadDir $name
       Invoke-WebRequest -UseBasicParsing "$repoUrl/releases/latest/download/$name" -OutFile $file -ErrorAction Stop
       $actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256 -ErrorAction Stop).Hash
       $expected = (Get-FileHash -LiteralPath (Join-Path $batchDir $name) -Algorithm SHA256 -ErrorAction Stop).Hash
       if ((Get-Item -LiteralPath $file).Length -ne $asset[0].size -or $actual -ne $expected) { throw "下载不匹配：$name" }
   }
   & $releasePython tools\release_checks.py check $downloadDir
   if ($LASTEXITCODE -ne 0) { throw '公开下载的清单或 ZIP 校验失败' }
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\verify_exe.ps1 -Batch $downloadDir -PythonExe $releasePython -Port 0
   if ($LASTEXITCODE -ne 0) { throw '公开下载的两种 Windows 成品验收失败' }
   ```

6. **验收主页与 GitHub Actions。** 等 Pages 部署到本次合并提交，用桌面、手机和 320 像素窄屏宽度打开[公开主页](https://chaly27yhy.github.io/nte-rag/)，实际检查下载按钮、图标、截图切换和资料来源链接。确认来源指向本次标签，更新过的图片与本地文件一致。收尾前在 [Actions](https://github.com/chaly27yhy/nte-rag/actions) 确认 `main`、标签的质量检查、标签的 `windows-release` 和 Pages 部署全部成功。
7. **记录结果并清理。** 记下标签、合并提交、正式批次路径和检查结果。若在临时源码目录打包，先将完整批次移到保留位置，再按[本地清理与保留范围](#本地清理与保留范围)收尾。将可公开的结果补入下表，机器路径和私有报告仅留在本地。

#### 本地发行核验

2026-12-14，v1.2.4 在本地独立目录验收。以下记录供下一次维护复查。[下载 v1.2.4 和校验清单](https://github.com/chaly27yhy/nte-rag/releases/tag/v1.2.4)

| 核验范围 | 结果 |
| --- | --- |
| Windows 成品 | 单文件 EXE 和从 ZIP 解压的程序均通过 `tools/verify_exe.ps1` 验收。便携版另测 28 个问题，覆盖连续追问、历史相邻版本、卡池期次、点号月日、公告日期和维护时长。同步与流式回答的正文、引用一致。 |
| 资料与升级 | 仓库审计档案有 76 篇资料、166 个片段、743 条事实。Windows 包新库有 38 篇、100 个片段、266 条事实。v1.2.3 临时库添加一条手写记录后升级，重启仍有 267 条事实，`top_k=6` 保留，最近一篇国服官网资讯发布于 2026-12-09。 |
| 旧库缺证 | 移除 1.6 前瞻后，查询其名称和上线安排不会引用 1.5。固定旧库另测 8 个缺失版本 × 20 种问法 × FTS5 和 LIKE 两条检索路径，共 320 种组合。 |
| 机制自检 | 锁定依赖环境带本批附件通过 931 项，开发环境无发行附件通过 930 项，均为 0 失败。两份隔离副本都未带历史 Wiki 缓存，原始资料在本机另行只读核对，8 条记录均与审计材料相符。 |
| 离线评测 | [六组来源回归](../eval/README.md#离线检索验收记录)通过 129 题，含 12 道历史快照题。维护者复核 3 题，AI 对照国服官网公告核实 9 题，其中 3 题保留部分可答的判分要求。历史快照题全部在前三条摘要中找到依据，无待核实题。57 项维护测试覆盖快照日、跨年、区服、口语追问、相邻版本、维护时长、旧库升级、更新恢复和评测候选文件保护等情况。 |
| 玩家界面 | 15 项界面测试通过。向导用模拟服务核对过 289 种预设切换组合。另见[跨版本追问](screenshots/08-version-followup.png)和[卡池期次追问](screenshots/09-banner-followup.png)。 |
| 项目主页 | 本地核对 320、390、768、1024、1440 像素宽度下的三组界面预览、问答展开和两张追问原图。线上 Pages 另按正式发版清单验收。 |

补录新公告后，除了重跑上表的检查，还要保留旧资料不足的对照。把最早的问题移出对话窗口再追问，确认版本和期次仍正确。对照公告发布日期、计划上线日和活动起止日，检查同名主题删除重建后旧任务返回失败的情况。人工操作步骤见[更新发行截图](#更新发行截图)。

#### 发版验收记录

以下数字记录发版当天的结果。后续验收以当次检查输出和对应版本的校验清单为准。

| 版本与日期（北京时间） | 合并提交 | 本地检查及公开下载 | 线上验收 |
|---|---|---|---|
| [v2.0.1](https://github.com/chaly27yhy/nte-rag/releases/tag/v2.0.1) · 2026-12-27 | [`03618a8`](https://github.com/chaly27yhy/nte-rag/commit/03618a8af565bb695cc9f7e48acbc7a0126489e6) | 质量检查 940 项、Python 单测 237 项、前端测试 72 项、主基准检索首条 77/82（前 5 为 82/82）、隔离 `--selftest`、`live_check.py` 与 Playwright 实机界面/CSRF 403 验收均通过；三个公开附件的大小和 SHA256 与云端构建产物核对一致 | [标签构建](https://github.com/chaly27yhy/nte-rag/actions/runs/52092949288) · [CodeQL](https://github.com/chaly27yhy/nte-rag/actions/runs/52092943327) · [Pages](https://github.com/chaly27yhy/nte-rag/actions/runs/52092942435) |
| [v2.0.0](https://github.com/chaly27yhy/nte-rag/releases/tag/v2.0.0) · 2026-12-22 | [#35](https://github.com/chaly27yhy/nte-rag/pull/35) · [#39](https://github.com/chaly27yhy/nte-rag/pull/39) · [`5ad47a7`](https://github.com/chaly27yhy/nte-rag/commit/5ad47a79345c7f47e02560c8d9dd7b6753b951e1) | 质量检查 935 项、Python 测试 178 项、前端测试 52 项、主基准检索首条 77/82（前 5 为 82/82）、384 组界面布局通过，主干 CodeQL 开放告警 0 条。三个公开附件的大小和 SHA256 与本地新批次一致，下载后实跑单文件版和 ZIP 便携版均通过 | [标签构建](https://github.com/chaly27yhy/nte-rag/actions/runs/51053633052) · [Pages](https://github.com/chaly27yhy/nte-rag/actions/runs/51048701285)（主页经 [#36](https://github.com/chaly27yhy/nte-rag/pull/36)–[#38](https://github.com/chaly27yhy/nte-rag/pull/38) 美化并上线 Windows 11 预览框，1280 × 840、390 × 844、320 × 700 零溢出） |
| [v1.2.4](https://github.com/chaly27yhy/nte-rag/releases/tag/v1.2.4) · 2026-12-14 | [#30](https://github.com/chaly27yhy/nte-rag/pull/30) · [`cb141f7`](https://github.com/chaly27yhy/nte-rag/commit/cb141f753c68c5745ee289958c00464dcb353afa) | 质量检查 931 项、维护测试 57 项、界面测试 15 项、离线检索 129 题通过。三个公开附件的大小和 SHA256 与本地批次一致。下载后实跑单文件版和从 ZIP 解压的便携版，两者均通过 | [标签构建](https://github.com/chaly27yhy/nte-rag/actions/runs/49292882325) · [Pages](https://github.com/chaly27yhy/nte-rag/actions/runs/49292814701) · 1440 × 900、1024 × 768、768 × 1024、390 × 844、320 × 700 |
| [v1.2.3](https://github.com/chaly27yhy/nte-rag/releases/tag/v1.2.3) · 2026-12-10 | [#29](https://github.com/chaly27yhy/nte-rag/pull/29) · `8256e0c` | 质量检查 931 项、界面测试 10 项、离线检索 99 题通过。三个附件与本地批次一致，两种 Windows 成品实跑通过 | [标签构建](https://github.com/chaly27yhy/nte-rag/actions/runs/48567500243) · [Pages](https://github.com/chaly27yhy/nte-rag/actions/runs/48567445630) · 1440 × 900、390 × 844、320 × 700 |
| [v1.2.2](https://github.com/chaly27yhy/nte-rag/releases/tag/v1.2.2) · 2026-12-10 | [#28](https://github.com/chaly27yhy/nte-rag/pull/28) · `e145702` | 质量检查 892 项、界面测试 6 项、离线检索 99 题通过。两种 Windows 成品下载后实跑通过 | [标签构建](https://github.com/chaly27yhy/nte-rag/actions/runs/48560486343) · [Pages](https://github.com/chaly27yhy/nte-rag/actions/runs/48560016459) · 1366 × 900、390 × 844 |
| [v1.2.1](https://github.com/chaly27yhy/nte-rag/releases/tag/v1.2.1) · 2026-12-04 | [#24](https://github.com/chaly27yhy/nte-rag/pull/24) · `fe4e611` | 质量检查 885 项、两种 Windows 成品验收通过。三个公开附件与本地批次一致，清理约 507 MiB 临时文件 | [标签构建](https://github.com/chaly27yhy/nte-rag/actions/runs/47157155695) · 1366 × 900、390 × 844 |

v2.0.1 的两份 EXE 文件版本均为 `2.0.1.0`，随包国服资料批次保持 `cn-20261222.2`，新装含 42 篇资料、109 个片段、270 条有效事实、0 项待复核。集中加固 SSRF/重定向/IP 固定、本机同源 CSRF、密钥清除与 Ollama 免密切换、对话历史代次与损坏拒写、隔离自检与单实例锁、事务与快照轮转及冷启动首屏等。[下载该版 SHA256SUMS.txt](https://github.com/chaly27yhy/nte-rag/releases/download/v2.0.1/SHA256SUMS.txt)

v2.0.0 的两份 EXE 文件版本均为 `2.0.0.0`，随包国服资料批次 `cn-20261222.2`，新装含 42 篇资料、109 个片段、270 条有效事实、0 项待复核。详见[2.0 验收记录](validation-v2.md)与[本地模型 25 题抽检](llm_eval_sample_20261222.md)。[下载该版 SHA256SUMS.txt](https://github.com/chaly27yhy/nte-rag/releases/download/v2.0.0/SHA256SUMS.txt)

v1.2.4 的两份 EXE 文件版本均为 `1.2.4.0`。新库含 38 篇资料、100 个片段和 266 条事实。公开下载的便携版复测 28 个问题，同步和流式回答的正文与引用一致。从 v1.2.3 升级后，首次启动和再次启动时均保留手写记录与设置。线上主页的 11 个静态资源与本地文件一致，五种屏宽下均可切换界面预览和展开问答。[下载该版 SHA256SUMS.txt](https://github.com/chaly27yhy/nte-rag/releases/download/v1.2.4/SHA256SUMS.txt)

v1.2.3 另用模拟服务验证了向导的 289 种预设切换组合。两种成品的文件版本均为 `1.2.3.0`，首次启动导入 37 篇文档、99 个片段和 266 条事实。[下载该版 SHA256SUMS.txt](https://github.com/chaly27yhy/nte-rag/releases/download/v1.2.3/SHA256SUMS.txt)

#### 本地清理与保留范围

1. 关闭本轮验收启动的程序和浏览器。核对绝对路径，逐项清理专用临时环境、源码副本、构建中间文件、浏览器测试配置和下载副本。只清除有对应源码的 Python 字节码及清空后的缓存目录。
2. 保留最新验收通过的完整 `dist/windows-build-…` 批次。旧批次须先核对对应 Release 的三个附件、解压目录和 ZIP 内容。若发现额外文件、用户数据或校验不符，保留该批次待复核。
3. 保留开发环境 `.venv`、`.env`、用户配置和备份、知识库及其备份、种子库、评测题集和 `eval/kb_report.json`。`data/cache/wiki_api/` 用于离线复核历史证据，清理时保留。
4. 历史评测报告可按原相对路径压缩到本机 `.archive/`。核对文件清单、压缩包完整性和逐文件 SHA256 后再移除散件。归档可能含问题和回答，仅在本机保存。
5. 用 `git worktree list --porcelain` 核对工作树。先运行 `git worktree prune --dry-run --verbose`，确认过期记录只指向已移除的临时目录，再运行 `git worktree prune --verbose`。最后执行 `git status --short --branch`，检查预期改动与分支状态。

### 仓库介绍与项目主页的同步维护

每次发版，或功能、界面、下载方式有变化时，按本次改动核对下面几项。GitHub Pages 从根目录的 `index.html` 发布，修改 README 后也要检查网页上对应的内容。[中文 README](../README.md) · [英文 README](../README.en.md) · [主页源码](../index.html)

- [ ] **项目定位或网址有变化时**，在 GitHub 仓库首页的 About 区更新受影响的 Description、Website 或 Topics。这些字段保存在 GitHub 上。同时核对两份 README 的首段，以及网页的标题、简介和链接分享预览。[仓库首页](https://github.com/chaly27yhy/nte-rag)
- [ ] **发布 Windows 新版时**，对照 `CHANGELOG.md`、本次 Release 的说明和实际附件。升级说明要区分便携目录和账户目录。旧版使用 `%APPDATA%\NTE-RAG` 时，新目录可写会使默认位置改变，需说明 `NTE_RAG_PORTABLE=0` 和 `NTE_RAG_DATA_DIR` 的优先级。两份 README 和网页的主下载按钮都应能从 `releases/latest/download/NTE-RAG-onedir.zip` 取到便携包。附件改名时同步改链接，并核对单文件版入口和 `SHA256SUMS.txt` 中的文件名。
- [ ] **候选版准备期间**，在中英文 README 和主页标清截图与资料所属版本，下载按钮仍指向最新正式版，更新日志保留「待发布」。候选资料说明可以链接到 `main`。准备正式发布时再核对发布日期、正式版措辞和对应标签下的 [`DATA_LICENSE.md`](../DATA_LICENSE.md) 链接。
- [ ] **内置资料有变化时**，从同一批 ZIP 的发行种子核对资料、片段与事实数，并与首次启动结果比较。同步中英文 README、网页资料栏、授权说明、评测和更新日志。不要把审计档案的总数填入下载说明。
- [ ] **界面或操作步骤有变化时**，用对应发行包走一遍受影响的流程，按[更新发行截图](#更新发行截图)核对两份 README、网页预览和常见问题。沿用旧截图时，图注保留实际拍摄的版本。
- [ ] **应用图标有变化时**，更新 [PNG 源图](../app/web/icon.png)，运行 `python tools/make_icon.py` 并提交生成的 [Windows 图标](../assets/icon.ico)。核对单文件版、便携版、浏览器页签和项目主页的图标，在 16 和 32 像素下检查是否清晰。
- [ ] **主页改动上线后**，在桌面和手机宽度各打开一次公开网址，实际点开下载、界面预览和资料出处。若更换首屏插画，一并检查 `site/` 中的桌面图、手机图和分享封面。[公开项目主页](https://chaly27yhy.github.io/nte-rag/)

---
## 项目结构

```
nte-rag/
├─ run.py                  # 运行/打包入口（先建立包上下文，再调用 app.main）
├─ app/
│  ├─ main.py              # 起本地服务 + 窗口/浏览器；含 --selftest/--headless/--window-test
│  ├─ config.py            # 配置读写、默认值合并、密钥字段的加解密出口
│  ├─ core/
│  │  ├─ paths.py          # 只读资源 vs 可写数据；便携模式判定
│  │  ├─ secrets.py        # DPAPI 加解密、掩码、日志脱敏、密钥特征识别
│  │  ├─ llm.py            # 三协议模型客户端（OpenAI 兼容 / Anthropic / Gemini）
│  │  ├─ search.py         # 搜索提供商（博查/Tavily/Serper/DDG/必应）+ 降级链
│  │  ├─ fetch.py          # 抓取 + robots 策略 + 正文抽取 + 退避重试
│  │  ├─ chunk.py          # 中文 bigram 分词、切块、SimHash
│  │  ├─ store.py          # SQLite + FTS5：documents / chunks / facts / 日志 / 主题队列
│  │  ├─ ingest.py         # 入库流水线：抽条目、判定重复/更新/冲突、按主题更新
│  │  ├─ sources.py        # 内置数据源目录 + 三种连接器（page/list/mw_allpages）
│  │  ├─ autoupdate.py     # 主题更新、官网检查调度和进度上报
│  │  ├─ official_sync.py  # 国服公告列表、同稿去重、修订与排期补充
│  │  ├─ freshness.py      # 官网完整核对时间、时效提示和预览状态
│  │  ├─ notice_cards.py   # 提取公告排期，关联修订并回答时间问题
│  │  ├─ field_answers.py  # 无模型字段直查和比较
│  │  ├─ player.py         # 角色与弧盘对比、时间线、收藏
│  │  ├─ library.py        # 资料副本、更新预览、确认合并
│  │  ├─ editions.py       # 资料批次、哈希绑定复核状态和历史修订
│  │  ├─ chat_history.py   # 本机轻量对话历史（data/chat_history.json）
│  │  ├─ ntestation.py     # 异环信息站结构化图鉴连接器（遵守 10s 间隔）
│  │  ├─ transfer.py       # 增量包校验、导入与导出
│  │  ├─ snapshots.py      # 快照、校验和恢复
│  │  ├─ starter.py        # 从知识库选取开场推荐问题
│  │  ├─ versioning.py     # 版本号、公告日期与活动时段
│  │  ├─ version_query.py  # 版本、区服、卡池期次和历史排期的匹配
│  │  └─ rag.py            # 问答链路：检索 → 联网补齐 → 带引用作答
│  ├─ server/api.py        # 服务状态、配置、问答与会话校验
│  ├─ server/library_api.py # 资料维护、官网同步和玩家视图接口
│  └─ web/                 # 原生前端，公共层、聊天、设置、玩家视图和资料维护分文件加载
├─ seed/seed_kb.json       # 冻结档案，打包时合并增量并过滤
├─ seed/updates/           # 国服补充批次、摘要来源及排期索引
├─ assets/icon.ico         # 应用图标（由 tools/make_icon.py 从 app/web/icon.png 生成）
├─ tools/                  # 开发与构建工具（不进入 exe）
├─ docs/                   # 操作排障、架构、维护手册、模型抽检报告与来源复核记录
│  ├─ llm_eval_sample_20261222.md  # 本地 qwen3:4b-instruct 25 题端到端准确率抽检
│  └─ screenshots/         # v2/ 存放 2.0 新库截图，01–09 为旧版说明保留
├─ eval/                   # 评测集与体检报告（见 eval/README.md）
├─ NTE-RAG.spec            # PyInstaller 配置（单文件版）
├─ NTE-RAG-onedir.spec     # PyInstaller 配置（便携目录版）
├─ LICENSE                 # MIT 代码许可
├─ DATA_LICENSE.md         # 游戏资料的来源、授权与移除说明
├─ THIRD_PARTY_NOTICES.md  # 第三方组件和依赖声明
├─ requirements.txt        # 运行时依赖
├─ requirements.lock.txt   # Windows 构建时的依赖版本约束
└─ requirements-dev.txt    # 打包期依赖（PyInstaller 等，壁纸解码用的 Pillow 属于运行时依赖）
```

---
## 开发环境适配说明

`tools/` 下有三个**为受限环境（沙箱、企业策略、受限账户）准备**的运行器，普通机器上不需要它们：
`pip_runner.py`（`tempfile.mkdtemp()` 以 `0o700` 创建的目录会拒绝后续写入，导致 pip 解包 wheel 报
`[Errno 13]`）、`fetch_pure_sdist.py`（旧式 `setup.py` 包需要 pip 起子进程，受限环境禁止管道通信）、
`pyinstaller_runner.py`（PyInstaller 的 `isolated` 机制同样依赖子进程管道，该运行器改为就地执行）。

`tools/build_exe.ps1` 与 `tools/verify_exe.ps1` 必须以 **UTF-8 BOM** 保存：Windows PowerShell 5.1
在无 BOM 时会按 ANSI 解码，中文会导致语法解析失败。编辑器改写这两个文件后要确认 BOM 仍在。

## 入口文件说明

打包入口用的是项目根目录的 `run.py`，不是 `app/main.py`。
PyInstaller 会把入口脚本当作 `__main__` 直接执行，此时没有包上下文，
`app/main.py` 里的相对导入会抛 `ImportError: attempted relative import with no known parent package`。
`run.py` 先建立包上下文再调用 `app.main.main()`，`.venv\Scripts\python.exe run.py` 与打包运行都能正常工作。
