# 文档索引（docs/）

使用前先在「关于」确认程序版本。仓库中的手册会随源码更新，[正式发行版](https://github.com/chaly27yhy/nte-rag/releases/latest)的功能和内置资料可能有所不同。带日期的来源复核和发版记录保留当时的结果。

## 常用入口

- 安装与使用请看[项目首页](../README.md)。升级后找不到资料，先[核对数据目录](troubleshooting.md#升级后看不到原来的资料)。遇到配置警告，请按[配置恢复步骤](troubleshooting.md#配置文件损坏或只剩备份)处理。
- 开发与打包请看[架构与数据流](architecture.md)和[正式发版清单](development.md#正式发版清单)。
- 查公告和卡池可以按[两组连续追问示例](../README.md#按版本查公告和卡池)试用。提示「无法确认」时，先核对[版本、期次和补查方式](troubleshooting.md#查询某个版本时提示无法确认)。
- 维护资料时可查[离线回归](../eval/README.md#3-怎么跑)、[本地候选版核验](development.md#本地候选版核验)、[发版验收记录](development.md#发版验收记录)和[本地清理与保留范围](development.md#本地清理与保留范围)。各版本功能变化见[更新日志](../CHANGELOG.md)。

---

## 现状参考

| 文档 | 是什么 | 谁该读 |
|---|---|---|
| [使用排障](troubleshooting.md) | 启动日志、资料迁移、配置恢复、连接测试、更新报告和资料纠错 | 使用 Windows 发行版时遇到问题的玩家 |
| [`architecture.md`](architecture.md) | 架构现状说明：模块划分、入口点索引、检索与可信度派生链路、常见改动的落点 | **所有人**，尤其是第一次改代码的人 |
| [`development.md`](development.md) | 开发与打包手册：评测集怎么跑、环境搭建与依赖、运行调试、开发期 `.env`、诊断工具、重建种子库、打包与发布、平台适配、项目结构与入口文件说明、踩坑记录（README 里面向用户的部分不重复这些内容） | 要改代码、重新打包或排查构建问题的人 |
| [`data_sources_cn.md`](data_sources_cn.md) | 中文数据源清单：官方站、wiki、社区站的定位、可信度等级与可用性备注 | 增删数据源、调可信度权重的人 |
| [`consistency_review.md`](consistency_review.md) | 跨来源冲突、实拍复核与历史裁决的依据 | 提交知识纠正与查阅历史结论 |
| [`eval/README.md`](../eval/README.md) | 离线题集、来源回归和模型评测的运行方式与结果口径 | 要检查检索证据或评估回答质量的人 |
| [`codeql.md`](codeql.md) | CodeQL 默认扫描和 PR 对比的排障步骤 | 要核对 GitHub 仓库设置和扫描结果的维护者 |

---

## 维护约定

- 新增文档放进本目录，并在上表里加一行：写清**是什么**、**谁该读**。
- 文档里提到实现时，要给出**具体位置**（`app/core/trust.py:139` 或函数名），
  不要写「相关模块里」这类没法 grep 的说法，见 [`../CONTRIBUTING.md`](../CONTRIBUTING.md) §3.4。
- 内置资料数量或评测基线变化时，同步更新引用这些数据的页面。自检以本次实际输出为准，保留[发版验收记录](development.md#发版验收记录)中的历史数字。
