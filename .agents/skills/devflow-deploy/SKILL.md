---
name: devflow-deploy
description: 为已验收的版本准备发布、执行授权部署并验证归档。
---

先读项目 AGENTS.md 和当前变更的 review.md，核对上游产物与审批。运行 `openspec status --change <id>`，用 `openspec instructions <artifact> --change <id>` 获取对应模板。完成文件不等于审批通过。

核对目标环境、已验收提交、构建产物、配置、备份和迁移顺序。记录回滚条件、步骤及验证方式，不写入密钥。提交发布计划，核对人对目标环境和版本的授权后才执行。记录真实部署结果、冒烟测试和监控信号。异常时停止扩大影响，按授权范围回滚并复验。成功后核对增量规格，执行 openspec archive <id> 并验证归档结果。
