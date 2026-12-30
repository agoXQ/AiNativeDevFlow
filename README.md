# AiNativeDevFlow

AiNativeDevFlow 帮团队在 Git 项目里用 Codex 开发需求。你负责确认需求、技术方案、验收结果和发布目标。Codex 按仓库里的指引编写规格、实现代码、运行测试并保存交接记录。

**第一次使用**，先[安装工具](#安装工具)，再[接入项目](#接入项目)。**仓库已经接入**，准备好依赖后可直接[开始第一个需求](#开始第一个需求)。

[五阶段流程](#五阶段流程) · [命令速查](#命令速查) · [自定义部署](#自定义部署) · [升级与恢复](#升级与恢复) · [常见问题](#常见问题)

## 安装工具

以下命令适用于 macOS 和 Linux 的 Bash 或 Zsh。先准备 Git、Python 3.9+、Node.js 20.19+ 和 npm。示例使用本项目验证过的 OpenSpec CLI 1.13.1。访问框架仓库需要相应的 Git 读取权限。

### 1. 准备 OpenSpec

已有可用的 OpenSpec 时，跳过安装命令。

```sh
npm install -g @fission-ai/openspec@1.13.1
openspec --version
```

### 2. 安装本地启动器

在存放项目的目录执行。已有框架检出时，直接进入该目录，从创建虚拟环境开始。

```sh
git clone https://github.com/agoXQ/AiNativeDevFlow.git
cd AiNativeDevFlow
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
export PATH="$PWD/bin:$PATH"
devflow --help
```

帮助中应能看到 `init`、`update`、`version`、`doctor`、`inspect`、`check` 和 `release`。保留这份框架检出，`devflow` 从这里启动。

上面的环境设置只在当前终端生效。打开新终端时，用框架的实际路径替换下面的示例路径。启动器使用 PATH 中的 `python3`，该解释器需要能导入 PyYAML 6.x。

```sh
export DEVFLOW_HOME="$HOME/Projects/AiNativeDevFlow"
source "$DEVFLOW_HOME/.venv/bin/activate"
export PATH="$DEVFLOW_HOME/bin:$PATH"
```

<details>
<summary>团队成员只需要使用已接入的仓库？</summary>

如果项目已提交框架文件，可以在业务仓根目录使用自己的 Python 虚拟环境安装依赖，直接运行项目内的脚本，无需再次克隆框架或执行 `init`。

```sh
python3 -m pip install -r .devflow/requirements.txt
python3 scripts/devflow.py doctor
python3 scripts/devflow.py inspect
```

下文的 `devflow` 都可以替换成 `python3 scripts/devflow.py`。如果 Codex 使用另一个 Python 环境，请确认该环境也能加载 PyYAML。

</details>

## 接入项目

**切换到业务仓库根目录**。首次试用可以先在临时仓库练习，下面两行会创建并进入一个空白 Git 仓库。

```sh
demo="$(mktemp -d)"
git init -q "$demo" && cd "$demo"
```

先预览，检查 `source`、目标提交 `to`、文件清单 `changes` 和冲突 `conflicts`。预览会访问 Git 来源，但不会写入目标项目。

```sh
devflow init --dry-run
```

确认计划后执行安装和检查。

```sh
devflow init
devflow doctor
devflow version
devflow inspect
openspec schema validate devflow
git status --short
```

安装成功后，`doctor` 返回 `status: ok`，`version` 显示实际安装的完整提交号，`inspect` 列出五个阶段各自使用的 Skill。真实项目中，请审查并提交安装产生的文件和锁文件，方便团队复用。CLI 不会替你暂存或提交。

| 项目里的文件 | 用途 | 如何维护 |
|---|---|---|
| `AGENTS.md` | Codex 的流程入口 | 项目规则写在 `devflow:begin` 和 `devflow:end` 标记之外 |
| `.agents/skills/devflow-*/` | 五个默认阶段的指引与示例 | 框架管理，项目定制放入 `.devflow/skills/` |
| `.devflow/lock.yaml` | 已安装的提交与文件摘要 | 随项目提交，由 CLI 更新 |
| `.devflow/config.yaml` | 可选的项目级 Skill 选择 | 需要定制时自行创建 |
| `openspec/schemas/devflow/` | 变更的产物顺序与模板 | 框架管理 |
| `openspec/changes/`、`openspec/specs/` | 进行中的工作、归档和生效规格 | 随业务需求维护 |

## 开始第一个需求

在**已接入的业务仓库**中打开 Codex。可以直接发送下面这段话。

> 按 AGENTS.md 启动一个新需求，变更名为 add-csv-export。用户希望将筛选后的订单导出为 CSV。请先检查现有导出能力，明确导出范围、空结果和权限不足时的行为。使用 devflow schema，只完成 PRD 和验收场景，等我评审。

第一轮先看 `openspec/changes/add-csv-export/prd.md` 和 `specs/`。检查场景是否可验证。例如，筛选后只剩 3 条记录，导出文件应只有这 3 条数据和表头。若范围有误，直接告诉 Codex 哪一条需要修改。

确认后可以回复“PRD v1 通过，请进入技术设计”。设计通过后再授权编码。中途换会话时，可以说“继续 add-csv-export，先读 review.md 和 gates.json，说明已完成的任务和下一步”。

<details>
<summary>也可以手动创建同一个示例变更。Codex 已创建时跳过此步骤。</summary>

以下命令仅用于全新变更，请勿覆盖已有审批记录。

```sh
openspec new change add-csv-export --schema devflow
cp review-template.md openspec/changes/add-csv-export/review.md
printf '%s\n' '{"version":1,"change":"add-csv-export","approvals":[],"tasks":{},"checks":{},"deliveries":{}}' > openspec/changes/add-csv-export/gates.json
openspec instructions proposal --change add-csv-export
```

创建变更只会准备工作目录。将变更名交给 Codex，让它按模板填写需求与规格。

</details>

查看当前进度，或者检查是否已满足进入技术设计的条件。

```sh
openspec status --change add-csv-export
devflow check --change add-csv-export --action td --json
```

尚未完成 PRD 或评审时，`allowed: false` 是预期结果。`missing` 会列出缺少的材料或决定。OpenSpec 显示文件已完成，不代表用户已经批准。填写规格后可运行 `openspec validate add-csv-export --strict`。

## 五阶段流程

| 阶段 | Codex 的工作 | 你需要确认什么 |
|---|---|---|
| PRD 产品需求 | 核对已有能力，编写 `proposal.md`、`prd.md` 与验收场景 | 目标、范围和验收条件 |
| TD 技术设计 | 用领域驱动设计（DDD）明确业务规则和接口，生成 `design.md` 与 `tasks.md` | 设计、风险和任务拆分 |
| Coding 编码 | 按测试驱动开发（TDD）先验证预期失败，再实现和重构，在 `coding.md` 保存证据 | 发生范围或设计变化时重新评审 |
| Test 测试 | 对照验收场景回归，区分通过、失败、阻塞和未执行，生成 `test-report.md` | 验收对应版本 |
| Deploy 发布 | 准备 `release.md`，核对环境、制品和回滚方案，验证交付后归档 | 生产操作前明确授权目标和版本 |

`review.md` 保存用户决定及交接说明，`gates.json` 索引对应版本和证据。`check` 只检查记录，不验证审批人的身份，也不会执行部署。详细规则见 [AGENTS.md](AGENTS.md) 和 [FLOW.md](FLOW.md)。

### 多个需求先后上线

用 `devflow inspect --change <id> --json` 核对各需求实际使用的流程。`retained-v2` 按同一仓库、发布分支及目标的实际变化交付。单项也适用。已有 `shared-v1`、`worktree-v1`、`retained-v1` 需求沿用原版规则。旧版待发项须先按原流程完成，或明确选择迁移并重新验证。

| 情况 | Codex 如何处理 |
|---|---|
| B 抢先上线，A 仍在开发 | 在最新主干上试合 A，保留 B，验证双方行为。正常前进和能验证的冲突不单独询问换基线。无法兼容时列出影响和选择 |
| A 已合入待发布，B 也准备好，C 仍在开发 | 从实际生产版本核对差异。若 A 仍有效，整版清单列出 A、B，排除 C。一次整版验收、一次生产授权，部署一次，分别保留回执 |
| A 已合入，暂时没有新需求 | 直接续发当前主干。已证实交付的版本显示原回执，无须重复发布 |

项目需能核实远端主干、实测生产版本与修订号，提供受保护的合入、生产条件更新或互斥，以及可查询的执行记录。合入即触发上线的项目须在合入前取得生产授权。详见 [整版交付](FLOW.md#整版交付)。

## 命令速查

| 命令 | 使用场景 |
|---|---|
| `devflow init` | 首次安装。重复运行也会检查最新版本 |
| `devflow update --dry-run` | 预览已接入项目的升级或回退 |
| `devflow update` | 应用最新版本，未接入时会提示先初始化 |
| `devflow version` | 离线查看默认版本。加 --verbose 显示来源与完整提交 |
| `devflow version --change <id>` | 对比项目默认版本与需求实际版本 |
| `devflow migrate --change <id> --dry-run` | 只预演指定需求的迁移，显示需复核的阶段 |
| `devflow doctor` | 离线检查依赖、托管文件、Skill 与 schema |
| `devflow inspect` | 查看每个阶段的 `mode`、加载顺序 `sources` 和选择原因 `reason` |
| `devflow check --change add-csv-export --action test` | 检查能否从编码进入测试，不会执行测试 |
| `devflow release --change <id> --action status --input <文件>` | 用项目实测输入查询目标和待发布状态，不部署 |

使用 `--root` 指定目标工作树根目录，`--json` 输出便于脚本读取的结果。跨仓需求用 `check --change-root` 指向保存规格的主仓。可用动作依次为 `td`、`coding`、`test`、`prepare-release`、`production` 和 `archive`。

## 自定义部署

例如后端与前端各有自己的发布方式，只需分别在两个仓库配置 Deploy。下面用 `extend` 保留默认发布检查，再补充项目步骤。

先创建 `.devflow/skills/deploy/SKILL.md`。

```markdown
---
name: project-deploy
description: 为本项目补充静态资源发布检查。
---

发布前记录上一版资源清单。发布后检查首页和入口脚本能否加载。
若脚本返回 404，暂停后续发布，保留检查结果并按授权执行回滚。
```

在 `.devflow/config.yaml` 中加入以下配置。已有文件时合并对应字段。

```yaml
version: 1
skills:
  deploy:
    mode: extend
    path: .devflow/skills/deploy
```

运行 `devflow inspect`，确认 `stages.deploy.sources` 先列出默认指引，再列出项目指引。

- `inherit` 或省略该阶段时，优先使用已配置的技术栈 Skill，没有映射时使用默认 Skill。
- `extend` 在基础指引之后加载项目补充。
- `override` 只加载项目指引，仍须遵守全局审批和质量要求。

显式配置的目录不存在或 Skill 无效时，检查会停止并指出原因。更多示例见 [配置与恢复说明](FLOW.md)。

## 升级与恢复

使用支持持久工作树的独立启动器。长期开发目录默认位于 `~/.devflow/worktrees`。交接时用 `workspace --action status` 核对进度，按需用 protect 保护选定文件。缺目录时先从项目主目录预演 restore。旧目录仍有回收风险，保留原绑定或经明确决定换代。详见[保护与恢复进度](FLOW.md#保护与恢复进度)。

多个仓共用规格主仓时，先用同一个正式提交及 --change-root 分别预演，全部通过后再用各自的 --expect-plan 逐仓更新。项目默认版与旧需求有效版可以不同。可核实原版的缺树项会单列待恢复，能升级不代表能直接继续开发或交付。详见[两仓兼容升级](FLOW.md#两仓兼容升级)。

**项目有未完成需求时也可以升级。** 首次使用前用 `command -v devflow` 确认启动器路径。先在独立的框架检出中更新启动器，然后回到业务仓根目录。若帮助没有 migrate，当前启动器仍可能把所有活动需求当作阻塞项。不要为了升级移动变更目录。

默认输出中文摘要。用 `--verbose` 展开明细。解析旧版默认 JSON 的脚本应改用显式 `--json`，例如 `devflow update --dry-run --json`。正式发布版本取自指向同一提交的唯一 vX.Y.Z 标签。离线查询只读锁定信息，未标版本会附短提交号。锁格式号与产品版本分别记录。

**无参 `init` 和 `update` 使用远端默认分支最新提交**，即使最新标签仍指向旧版也会更新。锁文件记录安装结果。日常检查不会主动联网更新。

```sh
devflow update --dry-run --verbose
devflow update
devflow doctor
devflow version
```

已有需求保留原指引、检查方式、进度和审批记录，新需求使用项目默认版本。跨仓升级和恢复都需指定 `--change-root <规格主仓>`。将 .devflow/versions 与锁文件一起评审和备份。按需执行 `devflow migrate --change <id> --dry-run`，检查计划后用返回的摘要替换预演参数，详见 [单需求迁移](FLOW.md#在途升级与迁移)。

- **精确安装或回退**。将 --verbose 预演输出的完整提交号或兼容标签传给 `devflow update --version <提交号或标签>`。预演和正式执行分别获取快照。只有包含安装模块的版本可用。
- **补回缺失文件**。执行 `devflow init --locked` 恢复锁定版本的缺失内容。仍需访问对应 Git 来源，不能与 `--version` 同时使用。
- **切换来源**。用 `--source` 指定可信的 HTTPS、SSH 仓库或本地 Git 目录。成功安装的自定义远端会被记住。本地路径只对本次有效，仅读取已提交的内容。使用 Git 凭据管理，避免把令牌写入地址。
- **更新外部启动器**。项目升级只更新目标仓库。在保存启动器的框架检出中单独运行 `git pull --ff-only`，然后复核 Python 依赖。

## 常见问题

| 现象 | 处理方法 |
|---|---|
| 找不到 `devflow` 或 `yaml` | 检查 `command -v devflow` 和 `python3 -c "import yaml"`。重新激活虚拟环境并设置 PATH |
| 已有其他 OpenSpec 工作流 | 保留原有默认值，创建变更时显式指定 `--schema devflow` |
| 更新列出 `conflicts` | 检查同名文件、本地修改和暂存内容。保留备份，把定制移到项目 Skill 后重新预演 |
| 更新列出 `blockers` | 核对提示的冲突、未完成事务或缺失的版本材料。旧启动器先更新，普通保留项见 retained |
| Git 获取失败 | 检查来源、网络、读取权限和提交是否存在。取源失败会保留原安装 |
| 命令返回 6 | 先确认没有并行写入，再按 [事务恢复步骤](FLOW.md#安装与回退) 核对备份，保留用户编辑 |

框架维护者可在框架仓根目录运行 `python3 -m unittest discover -s tests -v` 和 `openspec validate --all --strict` 验证改动。
