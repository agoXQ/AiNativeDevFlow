# AiNativeDevFlow

基于 DDD 领域设计和 TDD 测试驱动开发的 AI 研发流程。用 OpenSpec 管理变更，用五个仓库级 Skill 执行 PRD、TD、Coding、Test、Deploy。

## 开始使用

在仓库根目录打开 Codex，提出需求并指定从 PRD 开始。首次使用需安装 OpenSpec CLI，本仓库已在 1.13.1 验证。手动启动示例如下。

```sh
openspec schema validate devflow
openspec new change add-pattern-screening
cp review-template.md openspec/changes/add-pattern-screening/review.md
openspec status --change add-pattern-screening
openspec instructions proposal --change add-pattern-screening
```

编写规格后运行 `openspec validate add-pattern-screening --strict`。后续按 [阶段与审批规则](AGENTS.md) 执行。每个需求在 openspec/changes/ 中单独记录，归档后正式规格位于 openspec/specs/。

## 接入其他仓库

选定本仓库的 Git 提交，复制 .agents/skills/devflow-*、openspec/schemas/devflow 和 review-template.md，合并 AGENTS.md 的流程说明。在 openspec/config.yaml 中设置 `schema: devflow`，保留项目已有配置。将来源提交号记入项目文档，升级时按提交比较差异。跨仓需求指定一个规格主仓，在同一份验收记录中列出各仓提交号。

审批由 Agent 按记录核对，OpenSpec 只管理产物依赖。当前版本不含自动安装、CI 审批拦截或业务项目部署脚本。
