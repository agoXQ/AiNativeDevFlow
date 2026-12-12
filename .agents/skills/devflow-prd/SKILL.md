---
name: devflow-prd
description: 制定 PRD，澄清新需求、目标与验收标准，适用于需求探索和范围变更。
---

先读项目 AGENTS.md 和当前变更的 review.md，核对上游产物与审批。运行 `openspec status --change <id>`，用 `openspec instructions <artifact> --change <id>` 获取对应模板。完成文件不等于审批通过。

核对已有能力与用户目标，列出使用者、触发条件、主流程、异常、排除项、可衡量的性能要求和待定决策。给验收条件编号 AC-01 等。按能力写增量规格，新增、修改、移除分别使用 ADDED、MODIFIED、REMOVED。修改时保留完整要求。每条 Requirement 至少一个 Scenario，写清 WHEN 和 THEN。提交评审，记录用户对范围和验收条件的决定。
