---
name: devflow-td
description: 为已批准的 PRD 设计 DDD 领域模型、接口和测试计划，适用于技术评审。
---

先读项目 AGENTS.md 和当前变更的 review.md，核对上游产物与审批。运行 `openspec status --change <id>`，用 `openspec instructions <artifact> --change <id>` 获取对应模板。完成文件不等于审批通过。

从业务用语和不变量识别限界上下文、聚合边界、值对象与领域服务。说明事务、并发、事件幂等和依赖方向，简单需求只记录涉及的部分。对照现有实现比较方案，明确接口错误、迁移兼容、性能预算和回滚。按 AC 编号拆成可独立验证的小任务，列出测试层级、命令及跨仓依赖。提交技术评审。
