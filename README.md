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

在框架检出的根目录配置一次启动器。使用带 PyYAML 6.x 的 Python 3.9+，另需 Git 与 OpenSpec。以下 PATH 设置在当前 shell 有效。

```sh
python3 -m pip install -r requirements.txt
export PATH="$PWD/bin:$PATH"
cd /path/to/business-repo
devflow init --dry-run
devflow init
devflow doctor
devflow version
```

已有项目从工作树根目录运行 `devflow update`。默认来源为 [AiNativeDevFlow](https://github.com/agoXQ/AiNativeDevFlow)，init 和 update 每次都获取远端默认分支最新提交。已安装项目也可使用 python3 scripts/devflow.py update。首次安装由框架仓启动，项目升级不会更改外部启动器。可用 --root 显式指定目标工作树。安装结果由维护者审查后随项目提交。

```sh
devflow update --dry-run --json
devflow update --version <完整提交号或标签>
devflow init --locked
devflow init --source /path/to/framework
```

首次发布本 CLI 之前的框架提交不含安装模块，不能作为安装源。尚未发布时可在独立测试仓提交框架快照并指定 --source。详见 [冲突处理与恢复](FLOW.md)。

## 自定义阶段

在已接入的项目中检查有效指引。

```sh
python3 scripts/devflow.py inspect --root .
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
