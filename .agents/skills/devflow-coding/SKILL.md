---
name: devflow-coding
description: 依据已批准的技术设计用 TDD 实现任务或修复缺陷。
---

先读项目 AGENTS.md 和当前变更的 review.md，核对上游产物与审批。运行 `openspec status --change <id>`，用 `openspec instructions <artifact> --change <id>` 获取对应模板。完成文件不等于审批通过。

按 tasks.md 逐项选择最小行为。先写测试并运行，确认失败来自缺失行为，环境报错不能算 Red。实现最小改动让测试通过，再重构并重跑相关回归。领域规则放在领域层，外部依赖通过边界隔离。记录测试路径、命令、失败原因与通过证据后再勾选任务。禁止削弱断言。遇到设计冲突返回 TD。
