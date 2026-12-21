# NTE-RAG · A Chinese-language assistant for Neverness to Everness

Ask about characters, equipment (弧盘) and mainland China server announcements in *Neverness to Everness* (《异环》). This unofficial Windows app searches its local Chinese knowledge base first. Connect a cloud API or a model running on your computer to generate an answer from the retrieved material. You can also skip model setup and read the matching entries and their sources.

**[Download the portable Windows ZIP](https://github.com/chaly27yhy/nte-rag/releases/latest/download/NTE-RAG-onedir.zip)** · [Release notes and single-file EXE](https://github.com/chaly27yhy/nte-rag/releases/latest) · [Project homepage (Chinese)](https://chaly27yhy.github.io/nte-rag/) · [中文主文档](README.md)

[v1.2.4](https://github.com/chaly27yhy/nte-rag/releases/tag/v1.2.4) was released on December 14, 2026 for Windows 10 and 11.

> **Already using NTE-RAG?** [Back up your library and settings](#upgrading-nte-rag) before opening the new version. If you already opened it and your old entries are missing, [check the data directory](#missing-entries-after-an-upgrade).

## Local preview of 2.0

This branch contains **2.0.0**, a local preview. The download links above still point to the public release. Data edition `cn-20261222.1` covers mainland China announcements through December 17, 2026, includes 10 verified review confirmations, and clarifies shared pity vs. independent milestone reward counts. A fresh installation contains **42 documents, 109 passages and 269 active facts**. Upgrades preserve local records, so totals will vary.

![The 2.0 home screen with a dated banner answer and links to evidence](docs/screenshots/v2/home.png)

| Try this in 2.0 | Where to start |
| --- | --- |
| [Look up facts offline](docs/v2.md#没有连接模型时) | Select **先用内置资料（离线）** at first launch. Try `薄荷的生日是哪天` or `薄荷和娜娜莉谁的初始攻击力更高` to [compare two starting stats and check the sources](docs/screenshots/v2/offline.png). No model is required. |
| [Keep the timeline up to date](docs/v2.md#让版本问答跟进官网) | Choose **自动跟进官网** at first launch or open **联网更新 → 国服官网公告**. While the app runs, it checks the official mainland China feeds every six hours by default. Sync needs no model or API key and sends no questions. Preview and manual modes are also available. |
| [Check the date](docs/v2.md#离线时怎么看资料日期) | **公告至** shows the latest publication date on the device. **上次完整核对** shows the last completed check in Beijing time. **可能过期** warns about missing or incomplete checks, unapplied changes or a check at least 24 hours old. The warning stays with copied time-sensitive answers. |

If you lose connectivity, the app keeps using the saved library. Ask `最近有哪些活动` to filter events by the clock on this device. If no saved announcement covers the current period, the app explains what it cannot confirm.

- Ask about a banner in Chinese and open its source. The app distinguishes a scheduled maintenance window from the actual reopening time.
- Compare initial stats for 19 characters or inspect Arc records at the same rank. Check missing fields and source links before drawing conclusions.
- Track published announcements, revisions and deadlines on the timeline. Bookmarks stay on the device.
- Select records for offline transfer, preview changes and restore a verified database snapshot. A reading export is for reference only. Web lookup, scheduled checks and model calls remain optional.

Select **换封面** on the home page to pin a cover or let the app choose one based on the featured characters, question and theme. Press Esc to dismiss the picker. **设置 → 界面与外观** (Settings → Appearance) lets you choose a light, dark or system theme, switch palettes, and import a header icon and cover independently. Standard builds include a book icon and scenic illustrations. Optional portraits stay on your device and are excluded from library exports.

[2.0 walkthrough in Chinese](docs/v2.md) · [Light theme](docs/screenshots/v2/day.png) · [Compare](docs/screenshots/v2/compare.png) · [Timeline](docs/screenshots/v2/timeline.png) · [Library](docs/screenshots/v2/library.png) · [Local validation results](docs/validation-v2.md)

## Quick start

The remaining walkthrough and examples cover the public v1.2.4 release.

1. Fully extract `NTE-RAG-onedir.zip`. Open the `NTE-RAG\` folder and double-click `NTE-RAG.exe`. Keep the `_internal` folder beside it. The release includes the Python runtime.
2. To try the bundled data first, choose **先用内置资料（离线）** (Use bundled data offline) in the setup wizard. Web lookup and scheduled updates start switched off on a fresh installation. Ask **薄荷的生日是哪天？** (“When is Mint’s birthday?”).
3. The first local entry lists June 1. Open the link in its source card to check the character guide. The interface, bundled material and search are designed for Chinese queries.

![The v1.2.4 chat view showing Mint’s birthday and its source in local retrieval mode](docs/screenshots/02-chat-dark.png)

## Using a model and checking sources

In **设置** (Settings), choose a provider and enter its API key. The presets include cloud providers such as DeepSeek and local services such as Ollama, LM Studio and vLLM. Start your model server first if you use a local model. Choose **拉取可用模型** (Fetch available models), select one, test the connection and save.

When an answer contains a valid reference number such as `[1]`, the matching source card links to the original page. If the model supplies no valid numbers, the app labels the retrieved material as candidate sources. Check the date and game version when looking up an event or a changing character stat.

The web lookup checkbox beside the chat input applies to the next question. When information is missing, the app can search the web and save pages that pass its checks. To queue eligible unanswered questions for later updates, enable both the checkbox and the default lookup setting. In **自动更新** (Automatic updates), you can also refresh selected sources or track topics on a schedule.

## Checking game versions and banners

Start with the server, game version and the detail you need. These examples use the data bundled with v1.2.4 with web lookup off and no model configured. Your results may change as you add sources.

| Ask in sequence | What the local data supports |
| --- | --- |
| 国服 1.6 版本什么时候上线？ → 那 1.7 呢？ → 那卡池呢？ | [The first result shows the planned 1.6 launch](docs/screenshots/08-version-followup.png). Both follow-ups concern 1.7. The app says it cannot confirm the launch date or banners for that version. |
| 国服 1.5 版本上半卡池有谁？ → 那下半呢？ → 几点开始？ | [The first result lists the first-phase banners and sources](docs/screenshots/09-banner-followup.png). The next two questions concern the second phase. The app leaves the lineup and start time unconfirmed. |

- For current banners, try “本期 UP 池是谁？” The app checks the announced dates in Beijing time. On the first and last day, check the exact time and maintenance status in the game.
- “下个版本什么时候上线？” looks for the nearest future launch in the official announcements. “国服 1.4 之后的下一版叫什么？” asks for the release immediately after 1.4, even if it has already launched. If a schedule or banner detail is missing, the app says what it cannot confirm.
- For maintenance duration, the announcement must give a time window or a duration. You can ask separately when the preview was published and when the update is scheduled. Check the official launch notice or the game to confirm that the update is live.

## Upgrading NTE-RAG

**自动更新** in v1.2.4 and **联网更新** in 2.0 refresh the library. The download links below are for public releases. If you are testing the local preview, use a separate folder and a copy of your data. See the [2.0 migration steps](docs/v2.md#从旧版迁移).

1. **Find your data.** In the old version, open **关于** (About). Under **运行信息** (Runtime information), note the full **数据目录** (Data directory) path. Paste it into the File Explorer address bar to open it.
2. **Quit the app and back up the entire data folder** outside both app folders. It holds your library (`knowledge.db`) and saved settings (`config.json`). A JSON export leaves out your settings.
3. **Put the new version in a separate folder.** Extract the [portable ZIP](https://github.com/chaly27yhy/nte-rag/releases/latest/download/NTE-RAG-onedir.zip) there or save the [single-file EXE](https://github.com/chaly27yhy/nte-rag/releases/latest/download/NTE-RAG.exe) in an empty folder. **Wait to launch it** until you have followed the instructions for your old data path below.

| Old data location | Before the first launch |
| --- | --- |
| `data\` beside the old EXE | Copy the entire `data` folder next to the new EXE. Check that the database is at `data\knowledge.db` and keep the new ZIP’s own `_internal\` folder. |
| `%APPDATA%\NTE-RAG` | To keep using this folder, launch with `NTE_RAG_PORTABLE=0`. To switch to portable storage, create `data` beside the new EXE in a writable folder and copy the **contents** of the old data directory into it. |
| A custom location | Keep `NTE_RAG_DATA_DIR` pointed at the folder containing `knowledge.db`. This setting takes precedence over `NTE_RAG_PORTABLE`. |

<details>
<summary>Launch with your existing Windows account directory or a custom folder</summary>

Open the new EXE’s folder in File Explorer, type `powershell` in the address bar and press Enter. Choose **one** of the two options below.

To keep using `%APPDATA%\NTE-RAG`, run these two lines.

~~~powershell
$env:NTE_RAG_PORTABLE = '0'
.\NTE-RAG.exe
~~~

For a custom directory, replace the example path with the folder containing your old `knowledge.db` before running these lines.

~~~powershell
$env:NTE_RAG_DATA_DIR = 'D:\NTE-Data'
.\NTE-RAG.exe
~~~

These settings apply only to that PowerShell session and programs it starts. Use the same launch method next time. Double-clicking the EXE in a writable folder may create a separate `data\` directory.

</details>

**Verify the upgrade.** Check the app version and data path in **关于**, look up a personal entry in **知识库** and check your preferences in **设置**. Keep your backup. If you changed computers or Windows accounts, you may need to enter your API keys again.

### Missing entries after an upgrade

If you see only bundled entries, compare the new data path in **关于** with the one you recorded. Quit the app and back up both directories separately. Copying one database over another will overwrite entries. For portable storage, start with a fresh copy of the app in an empty folder and place the old `data` folder beside the EXE before launching. Check for an extra folder level such as `data\data\knowledge.db`. For an account or custom directory, use the launch instructions above.

## Data and privacy

- Retrieval runs on your machine. A configured cloud model receives the question, relevant conversation context and selected evidence. A search provider receives the lookup query when web lookup runs.
- **2.0 preview** lets you uncheck **允许模型整理** for chat on the current page. Reloading restores the saved configuration. Turning it back on excludes the intervening local conversation from the model context. For [offline use](docs/v2.md#已有配置怎样完全离线), also switch official sync to **手动**, disable **定时搜索主题** and turn off both default and per-question web lookup.
- **v1.2.4** users with a cloud configuration can select a local model or clear the model name in Settings and save. Turn off default web lookup, clear the chat checkbox and disable scheduled updates. API keys saved in Settings are encrypted with Windows DPAPI for the current Windows account.
- The v1.2.4 Windows release contains **38 documents, 100 text passages and 266 structured facts**. It includes linked AI summaries of the November 26 maintenance schedule and the [December 9 mainland China v1.6 preview](https://yh.wanmei.com/m/news/gamebroad/20261209/265464.html). BWIKI’s NTE section is paused and its records are excluded from the Windows bundle. See the [source inventory](docs/data_sources_cn.md) and [data credits and removal process](DATA_LICENSE.md).

## Downloads and troubleshooting

The portable ZIP is the recommended build. The alternative single-file EXE unpacks itself into the Windows temporary directory at startup. If that step is blocked, use the ZIP. When the native WebView2 window is unavailable, the app opens its local interface in your default browser.

For a custom model service, enter the full HTTP or HTTPS URL. If you already saved a key, re-enter the appropriate key after changing the scheme, host or port. A masked preview cannot be used as a key.

If [entries are missing after an upgrade](#missing-entries-after-an-upgrade), check the data path first. `config.json.bak` contains settings only. See the [troubleshooting guide](docs/troubleshooting.md) (in Chinese) for recovery steps, startup logs and update reports.

To verify a download, run `Get-FileHash -Algorithm SHA256 .\NTE-RAG-onedir.zip` in PowerShell and compare the result with the matching filename in `SHA256SUMS.txt` from the same release. [Latest checksum file](https://github.com/chaly27yhy/nte-rag/releases/latest/download/SHA256SUMS.txt) · [All releases](https://github.com/chaly27yhy/nte-rag/releases)

## Development and feedback

From Windows with Python 3.12, run the following in PowerShell.

~~~powershell
git clone https://github.com/chaly27yhy/nte-rag.git
cd nte-rag
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe tools\quality_check.py
.\.venv\Scripts\python.exe run.py
~~~

The [development guide](docs/development.md), [architecture notes](docs/architecture.md) and [evaluation guide](eval/README.md) are in Chinese. If you find a wrong entry or a broken source, include the question, the result you saw and the source you checked in a [GitHub issue](https://github.com/chaly27yhy/nte-rag/issues).

This is the maintainer’s first open-source project. The author used DeepSeek Harness with DeepSeek v4.1-Flash to help with implementation, debugging, testing and documentation, and makes the editorial and release decisions. The code is [MIT licensed](LICENSE). Game materials and third-party dependencies have their own [data credits](DATA_LICENSE.md) and [third-party notices](THIRD_PARTY_NOTICES.md).
