# AiNativeDevFlow 研发约定

先阅读项目约束。用 `openspec list` 定位变更，读取对应目录的 review.md、tasks.md 和已有产物。新需求先通过 `openspec new change <id>` 建立变更，复制 review-template.md 到变更目录并命名为 review.md。每次交接更新当前阶段、阻塞原因和下一步。多个候选无法区分时询问用户。

|阶段|仓库 Skill|产物|进入下一阶段的条件|
|---|---|---|---|
|PRD|devflow-prd|proposal.md、prd.md、specs/|严格校验通过，用户确认需求|
|TD|devflow-td|design.md、tasks.md|用户确认技术方案与任务|
|Coding|devflow-coding|coding.md、任务勾选和测试代码|所有任务完成且有 TDD 证据|
|Test|devflow-test|test-report.md|必要测试通过，用户验收对应版本|
|Deploy|devflow-deploy|release.md|生产执行前取得目标版本与环境授权，验证成功后归档|

按表读取 .agents/skills/ 下对应的 SKILL.md。OpenSpec 状态只说明文件是否存在。以真实用户决定为准，记录日期、范围、版本或文档摘要以及决定依据。禁止自行批准、将沉默视为同意或对相同范围重复索要授权。缺少必要决定时汇总问题并暂停相关步骤。

范围改变返回 PRD，架构或契约改变返回 TD，测试失败返回 Coding。保留历史记录，标记受影响的下游审批失效，重新验证改动。未发布或发布失败不得写为已发布。无生产部署的文档变更记录实际交付目标与验证结果即可。
