# CodeQL 默认扫描与 PR 增量检查

仓库使用 GitHub 托管的 [CodeQL 默认设置](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/configure-code-scanning/configure-code-scanning)。[质量自检工作流](../.github/workflows/ci.yml)与 CodeQL 是两项独立检查；质量自检不上传 CodeQL 结果，因此不应为修复 CodeQL 而扩大该工作流的 `contents: read` 权限。

## 先确认缺的是哪一侧

- 查看 PR 的 CodeQL **详情**，记录 PR 头提交、目标分支及警告中的配置。`configurations present on refs/heads/main were not found` 表示对比所需的主干配置在 PR 侧没有匹配结果，不表示主干没有扫描。
- 在 Actions 检查托管工作流 `dynamic/github-code-scanning/codeql` 的主干和 PR 分析。用同一个 PR 最新提交或合并引用核对，而不是拿质量自检结果代替。作为参考，[2026-11-29 的主干运行](https://github.com/chaly27yhy/nte-rag/actions/runs/46275047243)中，Actions、JavaScript/TypeScript、Python 三项都成功；[#13](https://github.com/chaly27yhy/nte-rag/runs/139597597832)、[#14](https://github.com/chaly27yhy/nte-rag/runs/139597618505)、[#15](https://github.com/chaly27yhy/nte-rag/runs/139597671955)却因缺少三项匹配配置而为 `neutral`。三个 PR 都是同仓库的 Dependabot 分支，不是 fork；公开 Actions API 按各自的头提交 SHA 查询未列出托管 CodeQL 运行。这只定位到 PR 侧，不足以断定运行未触发、被策略拦截或未成功上传。

- 2026-12-03 补查：#13–#15 只改依赖清单／锁文件；公开 API 在各自的测试合并 SHA 上也没有列出匹配的 CodeQL 运行。这个项目的托管运行在 Actions API 标为 `dynamic`，不能用 `event=pull_request` 返回空结果来判断没有 PR 扫描。
- [#6 CodeQL](https://github.com/chaly27yhy/nte-rag/actions/runs/45641505173)、[#7 CodeQL](https://github.com/chaly27yhy/nte-rag/actions/runs/45640705067) 在 11 月 25 日对同仓库 Dependabot 的依赖清单／锁文件变更扫描成功；[普通 PR #12](https://github.com/chaly27yhy/nte-rag/actions/runs/45638411446) 也有成功的托管运行。因此「依赖文件一律不扫」或「Dependabot 一律没有权限」都不能解释现象，仍需核实本次 PR 的后台记录。

## 有权限的维护者如何继续

1. 用仓库管理员账号查看仓库 **Settings → Code security → CodeQL analysis**，确认默认设置状态、语言列表和分析运行历史；同时核对 Actions 策略与 PR 检查要求。公开 Actions 日志可核对作业，但未认证的默认设置和分析记录 API 返回 `401`，不能据此判断扫描作业的权限故障。
2. 在 **Security → Code scanning** 比较 `main` 与三个 PR 的分析记录，核实相同语言和配置、对应的最新提交。不在分析记录中的 PR，核对触发事件、PR 是否来自 fork（[默认设置不扫描 fork PR](https://docs.github.com/en/code-security/concepts/code-scanning/setup-types#about-default-setup)）和是否有待批准或被跳过的运行。有运行但分析缺失时，检查具体日志和上传结果；只有看到相应的 `403` 才按 [Dependabot 上传权限说明](https://docs.github.com/en/code-security/reference/code-scanning/troubleshoot-analysis-errors/resource-not-accessible)处理。
3. 有对应运行时由有权限者批准或重新运行；没有可重跑记录时，用新的受控 PR 更新验证触发。验收是 `main` 和 PR 上三项配置都能产生可比较的分析，而不是绕过 `neutral`。不关闭或缩小扫描范围，不添加并行的 CodeQL 高级工作流作为未经验证的修复，不使用 `pull_request_target` 执行 PR 代码。若新 PR 仍缺分析，保留运行链接和提交 SHA 向 GitHub 支持核查。
