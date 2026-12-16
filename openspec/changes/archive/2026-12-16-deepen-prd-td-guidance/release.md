## 版本与目标环境

2026-12-16，AiNativeDevFlow 本地工作树，documentation。基线 aec43e9425fa97f872671ddb2550934c59af1e2c，九文件差异 SHA-256 为 b0ea3f50b9f30ea48b852d5068d975dcf01f06cc659be6a40a8e56a911a87c6f。仅交付 .agents/skills 下 devflow-prd、devflow-td 的 SKILL.md 与 references/guide.md，以及 openspec/schemas/devflow/templates 下 proposal、prd、specs、design、tasks 五个 Markdown 模板。

## 发布步骤及回滚条件

核对 git diff -- .agents openspec/schemas 的摘要，检查两个指南链接、模板实际加载与九章顺序。无服务、数据库迁移或外部部署。若加载失败或破坏审批兼容性，停止分发，保留当前差异，逐项与 Git 基线比对并仅反向应用本次改动，保留其他编辑，复查 schema 与五份 instructions。

## 授权记录

用户已验收 test-report.md 当前版本。详见 review.md 与 gates.json。无生产授权。

## 执行结果与冒烟验证

本地文档已交付，未提交、推送或部署。73 项回归通过。交付复核 schema、五份模板加载、四个示例任务、三个反例及 TD 结构均通过。填写样稿见 template-example.md。
