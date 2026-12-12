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

## 自定义阶段

同步 scripts/devflow.py、requirements.txt 和 [FLOW.md](FLOW.md)。建议 Python 3.10 以上，在项目虚拟环境安装依赖后检查有效指引。

```sh
python3 -m pip install -r requirements.txt
python3 scripts/devflow.py inspect --root .
python3 -m unittest discover -s tests -v
```

例如只替换部署步骤，在目标仓库的 .devflow/config.yaml 写入以下配置，并提供 .devflow/skills/deploy/SKILL.md。其他仓库没有配置时继续使用默认流程。

```yaml
version: 1
skills:
  deploy:
    mode: override
    path: .devflow/skills/deploy
```

显式引用错误会阻止执行。自定义指引保留审批和 TDD 要求。详见 [配置与检查](FLOW.md)。
