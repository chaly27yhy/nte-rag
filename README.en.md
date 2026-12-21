# NTE-RAG · A Chinese-language assistant for Neverness to Everness

Ask about characters, equipment (弧盘), and mainland China server announcements in *Neverness to Everness* (《异环》). This unofficial Windows app searches its local Chinese knowledge base first, then optionally uses a cloud API or a local model (such as Ollama) to organize an answer from the retrieved evidence. Skip model setup to read verified entries and source links directly.

**[Download portable Windows ZIP](https://github.com/chaly27yhy/nte-rag/releases/latest/download/NTE-RAG-onedir.zip)** · [Release notes & single-file EXE](https://github.com/chaly27yhy/nte-rag/releases/latest) · [Project homepage (Chinese)](https://chaly27yhy.github.io/nte-rag/) · [中文主文档](README.md)

Requires Windows 10 / 11 with no separate Python install. The latest release is [v2.0.0](https://github.com/chaly27yhy/nte-rag/releases/tag/v2.0.0) (December 22, 2026) shipping data edition `cn-20261222.2`. Previous release: [v1.2.4](https://github.com/chaly27yhy/nte-rag/releases/tag/v1.2.4).

> **Upgrading from v1.2.4?** Back up your entire data directory and follow [Upgrading & Migration](#upgrading--migration) below.

---

## What's new in 2.0.0 (`cn-20261222.2`)

A fresh installation ships **42 documents, 109 passages, 270 active facts, and 0 pending review items**, covering mainland China announcements through December 17, 2026 (including 10 human-confirmed reviews, the shared-pity / independent 50-120-200 milestone reward rule, and the full-year timeline of the three closed beta tests). Upgrades preserve all local records and handwritten notes.

![The 2.0 home screen showing a dated banner deadline and links to evidence](docs/screenshots/v2/home.png)

More screenshots: [Multi-source citations](docs/screenshots/v2/multisource.png) · [Appearance & covers](docs/screenshots/v2/appearance.png) · [Online updates & source badges](docs/screenshots/v2/update.png) · [Mint Cat cover](docs/screenshots/v2/mintcat.png) · [Compare](docs/screenshots/v2/compare.png) · [Timeline](docs/screenshots/v2/timeline.png)

- **Side-by-side multi-source evidence**: Citations from two or more independent domains render in a two-column grid on desktop with a **多源对照** badge.
- **Collapsible home launch strip**: Once a chat begins, the hero banner collapses into a compact summary strip that can be expanded without clearing the conversation.
- **Local chat history**: Conversations save automatically to `data/chat_history.json` (up to 30 sessions / 60 messages / 2 MiB), completely separate from SQLite, exports, and snapshots.
- **Character & Arc comparison**: Compare starting stats across 19 characters and same-rank effects across 11 Arcs with strict scope checks.
- **Timeline & bookmarks**: Track announcements, deadlines, and maintenance extensions with local bookmarks.
- **Grouped Appearance settings**: Reorganized into three groups with soft ambient background enabled by default and a quick toggle inside the cover picker.
- **Diversified data sources**: Adds **ntestation.com** (`异环信息站`) as a second structured source for character and Arc fields (respecting its 10s `robots.txt` `Crawl-delay`). The 3DM list page now sits behind a frontend cookie gate and is not bypassed per policy (historical guides are retained).

---

## Decoupled Client vs. Data Packs

Version 2.0 separates the app binary, curated data editions, and personal data:

| Component | Location / Format | How it updates |
| --- | --- | --- |
| **Client app** | `NTE-RAG.exe` + `_internal\` | Replace only when upgrading app features; keep your `data\` folder intact. |
| **Data edition / patch pack** | `seed/updates/cn-YYYYMMDD.N.json` (`nte-rag-data/1`) | Curated announcements, rules, and hash-bound review confirmations. Import inside Maintenance without re-downloading the EXE. |
| **Personal `data\` folder** | `knowledge.db`, `config.json`, `chat_history.json`, `snapshots/`, `artwork/` | Stays on your computer. Back up before major upgrades; never share publicly. |

---

## Upgrading & Migration

### From v1.2.4 to 2.0.0

1. Open **关于 → 运行信息** in v1.2.4 and note the data directory path. Close the app completely and back up the entire directory outside both app folders.
2. Extract 2.0 into a **new empty folder** (keep `_internal\` next to `NTE-RAG.exe`). Do not overwrite v1.2.4.
3. Copy your backed-up `data\` folder beside the new `NTE-RAG.exe` (portable mode). If using `%APPDATA%\NTE-RAG`, set `NTE_RAG_PORTABLE=0` to keep using it; if using `NTE_RAG_DATA_DIR`, keep pointing to that folder.
4. Launch 2.0. Non-empty databases are snapshotted automatically before applying `cn-20261222.2`. Verify the version, data path, `cn-20261222.2`, and an old local entry inside the app.

### Future Upgrades (Three Independent Tracks)

| What changed | How to update | Re-download EXE? |
| --- | --- | --- |
| **New game patch / banner / maintenance notice** | Enable **自动跟进官网** (checks every 6 hours while running) or click **立即同步**. No model or API key required. | **No** |
| **Curated data pack / cross-PC sync** | Go to **资料维护 → 更新预览 → 导入增量包**, pick a `cn-*.json` pack, inspect the diff, and confirm. Auto-snapshots before merging. | **No** |
| **App feature release (2.0.x → 2.1)** | Close the app, replace `NTE-RAG.exe` and `_internal\`, and **keep `data\` untouched**. | App files only |

---

## Local Verification & Docs

- Automated checks on `cn-20261222.2`: **935/935** quality checks, **178/178** Python unit tests, **52/52** frontend UI tests, and **77/82** Top-1 (**81/82** Top-3, **82/82** Top-5) on the main retrieval benchmark (see [docs/validation-v2.md](docs/validation-v2.md)).
- A 25-question end-to-end sample audit with local `qwen3:4b-instruct` (19 accurate including 5/5 refusals, 4 partial/minor, 2 errors) is documented in [docs/llm_eval_sample_20261222.md](docs/llm_eval_sample_20261222.md).
- Chinese manuals: [2.0 Guide](docs/v2.md) · [Validation](docs/validation-v2.md) · [Troubleshooting](docs/troubleshooting.md) · [Sources](docs/data_sources_cn.md) · [Data License](DATA_LICENSE.md) · [Architecture](docs/architecture.md) · [Development](docs/development.md) · [Changelog](CHANGELOG.md).

## License & Disclaimer

Unofficial fan project. Source code is MIT-licensed ([LICENSE](LICENSE)). Third-party game text, data archives, and dependencies remain the property of their respective owners; see [DATA_LICENSE.md](DATA_LICENSE.md) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
