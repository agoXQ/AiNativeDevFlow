---
name: devflow-test
description: 对完成实现的变更执行独立验收与回归，生成测试报告。
---

先读项目 AGENTS.md 和当前变更的 review.md，核对上游产物与审批。运行 `openspec status --change <id>`，用 `openspec instructions <artifact> --change <id>` 获取对应模板。完成文件不等于审批通过。

从规格逐个推导验收场景，检查未覆盖的异常与边界。按风险执行单元、契约、集成、端到端、性能和回归测试，涉及界面时验证真实交互。审查领域依赖、迁移与兼容性。按 AC 记录版本、命令、预期、实测和证据，区分通过、失败、阻塞和未执行。失败返回 Coding 添加复现测试并复验。全部必要检查通过后请求用户验收。
