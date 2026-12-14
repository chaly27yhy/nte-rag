## 改动说明

<!-- 说明要解决的问题、改动范围和用户能看到的变化。关联 Issue 可写「修复 #123」。 -->

## 验证结果

<!-- 列出实际运行的命令、结果和跳过原因。请保留历次发版记录中的原始数字。 -->

- 机制自检（`python tools\quality_check.py --quiet`）通过 ___ 项，失败 ___ 项，跳过原因 ___。
- 其他检查及结果（按改动范围填写）：

## 提交前检查

- [ ] 自检退出码为 0，汇总显示「失败 0」和「全部通过」。已核对所有跳过项。
- [ ] 变更中不含密钥、令牌、个人路径、用户数据或临时产物。

按改动范围勾选适用项。纯文档改动请核对事实、示例命令、链接和章节锚点，保留原有 CI 检查。

- [ ] 界面改动已运行 `node --test tools/test_player_ui.cjs`，并验证受影响的交互。
- [ ] 检索、内置资料或评测有变化，已按[评测说明](https://github.com/chaly27yhy/nte-rag/blob/main/eval/README.md#3-怎么跑)运行相关离线回归。
- [ ] 涉及版本或公告时，已运行 `python -m unittest tools.test_maintenance`，核对新库命中、旧库缺证和连续追问。新增公告题已注明出处、适用范围和核对方式。待核实题的结果单列。
- [ ] 涉及项目介绍、下载、资料或截图，已按[同步维护清单](https://github.com/chaly27yhy/nte-rag/blob/main/docs/development.md#仓库介绍与项目主页的同步维护)核对 GitHub About、中英文 README 和 Pages。修改主页时已检查桌面和手机布局。
- [ ] 新增依赖或修改构建流程时，已说明原因、打包影响和体积变化。修改的 PowerShell 脚本保留 UTF-8 BOM 和 LF 换行。
- [ ] 用户可感知的程序变化已写入 `CHANGELOG.md`。纯文档维护无需创建新版本。
