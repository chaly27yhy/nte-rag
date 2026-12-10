# NTE-RAG · A Chinese-language assistant for Neverness to Everness

Ask about characters, equipment (弧盘) and mainland China server announcements in *Neverness to Everness* (《异环》). This unofficial Windows app searches its local Chinese knowledge base first. Connect a cloud API or a model running on your computer to generate an answer from the retrieved material. You can also skip model setup and read the matching entries and their sources.

**[Download the portable Windows ZIP](https://github.com/chaly27yhy/nte-rag/releases/latest/download/NTE-RAG-onedir.zip)** · [Release notes and single-file EXE](https://github.com/chaly27yhy/nte-rag/releases/latest) · [Project homepage (Chinese)](https://chaly27yhy.github.io/nte-rag/) · [中文主文档](README.md)

## Quick start

1. On Windows 10 or 11, fully extract `NTE-RAG-onedir.zip`. Open the `NTE-RAG\` folder and double-click `NTE-RAG.exe`, which has a book-and-orbit icon. Keep the `_internal` folder beside it. The release includes the Python runtime.
2. To try the bundled data first, choose **先用内置资料（离线）** (Use bundled data offline) in the setup wizard. Web lookup and scheduled updates start switched off on a fresh installation. Ask **薄荷的生日是哪天？** (“When is Mint’s birthday?”).
3. The first local entry lists June 1. Open the link in its source card to check the character guide. The interface, bundled material and search are designed for Chinese queries.

![The v1.2.1 chat view showing Mint’s birthday and its source in local retrieval mode](docs/screenshots/02-chat-dark.png)

## Using a model and checking sources

In **设置** (Settings), choose a provider and enter its API key. The presets include cloud providers such as DeepSeek and local services such as Ollama, LM Studio and vLLM. Start your model server first if you use a local model. Choose **拉取可用模型** (Fetch available models), select one, test the connection and save.

When an answer contains a valid reference number such as `[1]`, the matching source card links to the original page. If the model supplies no valid numbers, the app labels the retrieved material as candidate sources. Check the date and game version when looking up an event or a changing character stat.

**With web lookup enabled, the app automatically searches for missing information.** Pages that pass its checks are saved in the local knowledge base. The checkbox beside the chat input applies to the next question. Settings controls its default. The **自动更新** (Automatic updates) tab also lets you refresh selected sources or track topics on a schedule.

## Data and privacy

- Retrieval runs on your machine. A configured cloud model receives the question, relevant conversation context and selected evidence. A search provider receives the lookup query when web lookup runs.
- To switch an existing cloud configuration to offline use, select a local model or clear the model name in Settings and save. Turn off default web lookup, clear the chat checkbox and disable scheduled updates. API keys saved in Settings are encrypted with Windows DPAPI for the current Windows account.
- The v1.2.3 Windows bundle contains **37 documents and 266 structured facts**. It includes a linked AI summary of the November 26, 2026 mainland China maintenance announcement, which records the published schedule. BWIKI’s NTE section is paused and its records are excluded from the Windows bundle. See the [source inventory](docs/data_sources_cn.md) and [data credits and removal process](DATA_LICENSE.md).
- Before upgrading, check the data directory in About, quit the app and extract the new ZIP into a separate folder. For portable installations, copy the old `data\` folder next to the new executable. Verify your settings and knowledge base before removing the old folder. Re-enter keys after switching machines or Windows accounts.
- If your data lives in `%APPDATA%\NTE-RAG`, a writable installation folder can cause the new app to start with an empty database. Set `NTE_RAG_PORTABLE=0` before launching to keep the account directory, or copy the entire account directory as `data\` next to the new executable for portable use. An explicit `NTE_RAG_DATA_DIR` takes precedence.

## Downloads and troubleshooting

The portable ZIP is the recommended build. The alternative single-file EXE unpacks itself into the Windows temporary directory at startup. If that step is blocked, use the ZIP. When the native WebView2 window is unavailable, the app opens its local interface in your default browser.

For a custom model service, enter the full HTTP or HTTPS URL. If you already saved a key, re-enter the appropriate key after changing the scheme, host or port. A masked preview cannot be used as a key.

If your library looks empty after an upgrade, check the data directory in **关于** (About). Back up that directory before restoring settings. `config.json.bak` contains settings only. Your knowledge base lives in `knowledge.db`. See the [troubleshooting guide](docs/troubleshooting.md) (in Chinese) for recovery steps, startup logs and update reports.

To verify a download, run `Get-FileHash -Algorithm SHA256 .\NTE-RAG-onedir.zip` in PowerShell and compare the result with the matching filename in `SHA256SUMS.txt` from the same release. [Releases and checksums](https://github.com/chaly27yhy/nte-rag/releases)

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
