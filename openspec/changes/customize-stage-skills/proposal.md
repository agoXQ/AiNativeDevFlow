## 背景与价值
现有五个 Skill 提供简短步骤，AGENTS.md 已有审批规则。不同仓库要改变发布方式时缺少统一入口，复制默认文件容易丢失后续更新。目标是让维护者只维护项目差异，让执行者能在操作前核对实际采用的指引。
## 变更能力与影响范围
- DF-001 新增 stage-guidance，五阶段执行指引。
- DF-002 新增 skill-resolution，按仓库选择 Skill。
- DF-003 新增 project-config，配置校验。
- DF-004 新增 stage-approval，人工审批与恢复。
涉及默认 Skill、项目配置、Agent 编排及 OpenSpec 交接。保留现有五阶段、产物路径与无配置使用方式。此次不修改业务仓库。
