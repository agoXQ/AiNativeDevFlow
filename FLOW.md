# 配置与检查

## 项目选择

在目标工作树顶层执行 inspect。无 .devflow/config.yaml 时默认选用 .agents/skills/devflow-<阶段>/SKILL.md。提供配置时版本必填，允许以下结构。

```yaml
version: 1
stack:
  coding: .devflow/stack/go-tdd
skills:
  coding:
    mode: extend
    base: stack
    path: .devflow/skills/coding
  deploy:
    mode: override
    path: .devflow/skills/deploy
```

键仅限 prd、td、coding、test、deploy。stack 逐阶段映射到本地目录。省略阶段或使用 inherit 只选择技术栈，未映射时回退默认。extend 先按继承选择再补充 path，显式 base 可强制 default 或 stack。override 仅用 path。重复真实路径去重。扩展若与基础指引冲突，暂停并展示两处要求，由项目维护者澄清或改用覆盖。所有目录均相对目标仓，需有带 name、description 前言和非空正文的 SKILL.md。检查所有声明，禁止 YAML 别名、重复字段和外部路径。

## 交接与恢复

每个变更在主仓 openspec/changes/<id>/ 下维护 review.md 和 gates.json。新变更可从以下内容开始。

```json
{"version":1,"change":"demo","approvals":[],"tasks":{},"checks":{},"deliveries":{}}
```

以下为字段示例，deliveries 展示旧版单项交付。示例不能作为真实证据使用。

```json
{
  "version": 1,
  "change": "demo",
  "approvals": [
    {"action":"td","date":"2026-12-12","status":"approved","reference":"用户对 PRD v1 的决定原文","scope":"从对应检查结果取得"}
  ],
  "tasks": {
    "1.1":{"red":"assertion","green":"pass","regression":"pass","evidence":"coding.md 第 1.1 项"}
  },
  "checks":{"AC-1.1":"pass"},
  "deliveries":{"backend":{"environment":"prod","artifact":"制品摘要","status":"success","smoke":"pass"}}
}
```

1. 运行 `python3 scripts/devflow.py check --root . --change demo --action td --json`。跨仓用 --change-root 指定规格主仓。0 表示结构检查通过，2 表示输入错误，3 表示缺证据。missing 给出缺口，scopes 提供当前范围标识。先完成上游材料与严格校验，再提交评审。
2. review.md 保留原始依据。只有用户明确批准同一版本后才把对应动作、日期、引用原文、状态和该动作的 scope 追加至 approvals，再检查。td 对应需求，coding 对应设计。任务行格式为 `- [ ] 1.1 行为`。仅勾选状态变化不改变设计摘要。撤回时追加 revoked。旧记录缺索引时逐条核实范围，不可确认则暂停。
3. test 检查任务完成及证据。red 为 assertion，文档走查用 scenario。coding.md 保留具体命令和结果。checks 为全部必要检查及规格的 AC 编号，逐项记录 pass、failed、blocked 或 untested。test-report.md 补充实测。
4. prepare-release 对应产品验收，production 对应生产授权。两者审批记录增加 repo 字段，使用唯一的仓库主目录名。retained-v2 生产交付按[整版交付](#整版交付)逐项留证。旧版交付前填入 deliveries 的环境和制品，生成 release.md，成功后才补充 status 和 smoke。archive 逐仓核验成功结果。仅纯文档交付可设 environment 为 documentation 并填写 reason，记录实际位置、交付内容和验证结果，此路径不能通过 production。
5. 校验器不验证用户身份、审批真实性、语义冲突或操作权限。Agent 必须核对实际决定、变更版本、证据与当前交付目标。禁止以手改通过字段代替测试。

旧版无绑定流程的验收摘要包含仓库绝对路径、Git 已跟踪与未忽略文件的内容和执行位，排除当前变更目录。切换路径或修改无关文件也可能需要复核。实现文件须在验收前固定，未提交改动先核实。暂不支持包含符号链接或子模块的发布工作树。指引解析和阶段检查不运行部署命令。

## 安装与回退

在业务仓根运行 devflow init 或 devflow update。无参操作从远端 HEAD 读取一次快照。--source 可传 HTTPS、SSH 或本地 Git 目录。成功后记住自定义远端，本地目录只用于本次，未提交文件不会被安装。使用 Git 自身的凭据管理，地址中不要嵌入令牌。只接入可信来源，安装后的指引和代码会影响后续开发。

- 预演用 --dry-run，仍需访问来源。需要复现预演时用 --version 指定输出的完整提交号。活动需求按原版保留，跨仓传 --change-root 指向规格主仓。
- 回退用 devflow update --version 加兼容的旧提交。--locked 按 .devflow/lock.yaml 恢复缺失的受管内容，仍需能访问对应提交。用户修改保留并报告冲突。不要手改锁。
- 首次接管已有手工副本时，先比较冲突清单，将专属内容迁移至 .devflow/skills，备份并移开同名手工文件后再次预演。项目规则写在 AGENTS.md 的 devflow 注释区段之外。已有其他 schema 时用 openspec new change <id> --schema devflow。
- 安装后将托管文件和锁随项目一起评审。业务依赖文件不变，框架依赖副本在 .devflow/requirements.txt。version 与 doctor 只查看本地状态。doctor 不替代 openspec schema validate devflow。
- 返回码 2 表示参数、依赖或文件无效，3 表示冲突、无法安全保留或证据不足，4 表示取源失败，5 表示已恢复，6 表示事务需要人工核对。遇到 6 时先排除另一个进程正在写入的可能。用 git rev-parse --git-path devflow-active 定位恢复目录，备份整个目录，对照 before.json 的目标路径、编号文件和原权限逐项比较。null 代表原本不存在。保留并发编辑，人工合并后移走恢复目录，再运行 doctor 和预演。

## 在途升级与迁移

先确认独立框架检出的启动器已更新，`devflow --help` 应有 migrate 和 release。旧启动器执行的是本地的旧逻辑，即使能下载新版本也可能拒绝更新。切换前检查本地受管文件、可用原锁、待发项、未决尝试及跨仓关联，使用 devflow update --dry-run --verbose 查看计划。预演不修改当前项目。普通 update、重复 init 与指定版本切换走同一保护流程。保持项目源码、Git 暂存区和变更目录原状。

- 受支持的旧安装包括 703df66 的共享目录流程、5383767 和 f7074ff 的工作区流程。保留原版规则清单和必要指引，不运行历史脚本。当前项目的自定义指引和业务内容仍要按实际状态复核。版本材料损坏时先从对应项目的可信备份恢复 .devflow/versions 与匹配的锁，禁止改写摘要。安装器无法安全保留旧任务时返回非零。
- 在目标仓运行 `devflow version --change <id> --verbose` 和 `devflow inspect --change <id> --json`。跨仓的 update、inspect、version、migrate、check 均传 --change-root。每个目标分别确认有效版本。不要在已绑定的兄弟工作树中批量替换框架。遇到 shared-v1 的未绑定旧需求按保留指引继续，不强制迁入工作树。
- 读取 inspect 返回的 guide、reviewTemplate、schema 和阶段 sources。若 schema 位于 .devflow/versions 下，对仅支持固定目录的 OpenSpec，在临时目录复制规格主仓的 openspec/config.yaml、正式规格、当前变更及保留的 schema 到 openspec/schemas/devflow。按原模板执行 instructions、严格校验或预演归档。重新核对主仓无并发修改、逐仓归档检查通过后，才按授权同步对应产物与归档结果。不得覆盖全局 schema 或直接执行快照中的代码。
- 迁移仅处理一个需求。执行 `devflow migrate --change <id> --dry-run`。需创建工作区时同时加 --base <已复核的完整 HEAD> --path <新的仓外绝对路径>。先核实旧任务修改归属和提交，目录混杂时停止。核实计划后保留其他参数，把 --dry-run 换为 --apply <计划摘要>。过期计划必须重新预演。新工作树须核对实际安装内容与目标版本一致后再开发。迁移不会批准已变化的验收或生产范围。
- 默认使用中文摘要，--verbose 提供完整提交、文件及审批范围。自动化加 --json，JSON 里的 version 为格式号，release 为可空的发布名，commit 为准确的提交，effective 对应具体需求。未标版本使用短号辨认。正式发布后核实唯一 vX.Y.Z 标签精确指向发布提交，默认分支有新提交时无参更新仍选择 HEAD，不能用最近标签冒充当前版本。标签需按实际发布授权另行创建。

### 两仓兼容升级

1. 使用支持持久工作树的独立启动器，确定包含修复的正式完整提交 N、规格主仓 S 和两个目标主工作树。分别备份和核实本地安装、版本资料、定制指引、暂存区、业务文件与权限，记录初始需求和审批。不要只用主干 HEAD 作备份。
2. 从每仓运行 `devflow update --root . --change-root <S> --version <N> --dry-run --json`，核对各自的 plan、changes、items、conflicts 与 blockers。retain 表示原版可保留，restore 表示原版有依据但业务树待恢复，blocked 表示需先核对身份或材料。目录风险与工作进度分别查看 risk 和 progress。只要一个仓有真实阻塞，两个仓都停在预演。
3. 两仓均预演通过后，分别把 --dry-run 换成 `--expect-plan <本仓的计划摘要>`。逐仓执行并验证。每仓检查 doctor、version、openspec schema validate devflow，逐需求比对 --change 及 --change-root 下的 effective、指引、证据和待恢复清单，复查业务编辑、权限、索引和历史审批未变。同版预演应无文件改动。
4. 若第二仓失败，记录已生效和未完成的范围，停止扩大操作。先确认第一仓未漂移、第二仓事务已核实。两次执行间新增需求时，保持 N 不变，按各仓实际切换时点重做预演，核实跨仓关联后仅续作未完成仓。未完成验证不得报整体成功。

旧需求优先按已核实的保留项或显式迁移决定选版。没有决定时，绑定需求以本仓最新一代可核实的原版为准，草案保留本次切换前的默认版。升级后新增的需求使用已经安装的默认版。不会在升级时搬迁、重建或提前归档工作树。仅缺目录时必须有一致的双侧登记、原分支、基线、本代 reviewed 完整差异和可信版本材料。可从主目录查询或更新框架，依赖工作树的操作仍须先恢复。

## 同仓并行开发

按需求实际版本选择流程。shared-v1 保留共享目录规则。worktree-v1 与 retained-v1 按保留指引单项交付，依赖先上线。retained-v2 的生产交付即使只有一个需求也走[整版交付](#整版交付)。禁止仅按锁格式、目录名或是否已有绑定推断协议。

工作树流程出现多个活动需求或仓库已有隔离占用时，Coding 起每个变更在每个目标仓使用独立工作区。历史任务先核实归属再迁移，保持原目录不动。需要支持目录锁的 POSIX 系统和支持 worktree list --porcelain -z 的 Git。仅在信任的仓库运行，Git 操作可能触发项目钩子。业务基线可带旧安装或原本未接入，使用支持持久工作树的独立启动器从主工作树核实生效资料。已有安装被删改时先修复。

下文命令为参数示例。使用新版独立启动器 devflow，所有 workspace、candidate 和 check 都带 --change <id> --change-root <规格主仓绝对路径> --root <目标工作树绝对路径>。OpenSpec 材料只写在规格主仓。执行各阶段前重新 inspect。

### 创建和恢复

1. 首次在目标主工作树使用 `workspace --action start --base <已核实的完整提交号>`。默认放在 `~/.devflow/worktrees/<唯一名>/<repo>`。可用 --path 指定全新持久仓外目录。禁止放在客户端回收区、仓内或系统临时根。自定义回收根通过 DEVFLOW_RECYCLE_ROOTS 按系统路径分隔符追加，不能屏蔽原有检查。避免自动关联受管会话，接入方无法确认关联后仍持久时不要启用。既有回收区工作树保留原绑定并提示风险。同一请求可重试。检查返回的 repo、branch、path 和 generation。逐仓使用唯一主目录名。
2. 重开用 workspace --action status。从主工作树定位，切到返回路径后复查，通过 coding 检查后再写代码。A 和 B 可以从相同提交出发。不要从 B 的开发分支启动 A。
3. 变更目录的 isolation.json 与 Git 公共目录 devflow-isolation 下的索引必须一致。锁冲突等写入完成后重查。遇到 pending、路径缺失或记录不一致，暂停常规写入，备份两侧记录并核实 git worktree list --porcelain、分支和实际修改。仅按能核实的原意图重试。不得手工删索引或用空目录冒充恢复。
4. retained-v2 遇到主干正常前进时直接试合，不要求换代或确认基线。实际迁移工作区或按旧版单发规则更新基线时，在 review.md 记录真实迁移决定。用 workspace --action replace --generation <旧代次> --reason <决定引用> --base <新基线> --path <新目录>。保留旧目录，迁入已核实修改并重新验证。不要直接在原绑定合并其他任务分支。

### 保护与恢复进度

以下 workspace 参数接在带 --change、--change-root 与 --root 的命令后。保护、恢复和换代均不等于审批或流程迁移。

1. 交接、主动暂停和重开时先查 `workspace --action status --json`。分别核对仓、代次、基线、reviewed、HEAD、暂存和未暂存改动、未跟踪文件及未覆盖类别。risk 为 recyclable 或 unknown 时先确认保留条件。未完成的保护或未知修改必须记录在交接中。
2. 在原开发工作树显式选择要保护的相对路径。使用仓外 JSON 文件，例如 `{"version":1,"paths":["src/example.py"]}`，再运行 `workspace --action protect --generation <代次> --commit <当前完整提交> --input <清单文件>`。暂存与工作层分开保存，材料位于本机私有的 ~/.devflow/progress，未加密。不要选入敏感或忽略内容。核实覆盖时间、缺口及失败提示，修改后重新核对。不会自动提交、推送或清空文件。
3. 在目标主工作树用 `workspace --action restore --generation <代次> --json` 预演。核对原分支、来源、保护点、未覆盖内容与路径。返回原回收区前须把实际选择记录在 review.md 并带 --reason 引用。明确执行时沿用相同参数并加 `--apply <plan>`。中断只重试同一次已核实操作，保留登记和原意图，有冲突先排查。
4. 原分支可用只能证明已提交部分。若返回 gap，先复核已恢复文件、权限和暂存状态。补证或用户明确接受本次缺口并留证后，才能用 `workspace --action acknowledge --generation <代次> --apply <gap> --reason <本次决定引用>` 继续。再查 status、inspect 及原阶段检查。旧路径再次消失须重新核实，不能复用之前的决定。
5. 试合、测试和构建分别使用新的独立目录。status 的 runs 只展示保留原因及可清理候选。未解决冲突、待移交修复、唯一制品或回执一律先保留。原尝试尚未查实，先查询并只补已核实回执，不发起新尝试。所有目标验真并逐仓封存、归档后才允许释放登记。

### 复核开发来源

在绑定工作树提交本任务修改，执行 candidate --action inspect。检查完整差异与提交清单。共享的未发布提交、合并提交或脏目录会阻塞。手工复制、改写历史和外部依赖的来源仍需人工核实。确认后在 review.md 独占一行记录以下内容，替换所有占位符。

```text
reviewed <repo> <generation> <commit> <digest> <实际复核依据>
```

换代时仅当旧树进度完整受保护且新基线与旧 HEAD 相同，才会自动移交已保护的编辑。若返回 `verify-handoff`，旧目录仍保留。先核实两代实际差异，按授权移交本项修改，再在新一代记录 `reviewed <repo> <generation> <commit> <digest> handoff <返回的 handoff 摘要> <移交核对依据>`。摘要标识原进度范围，不能替代实际核对。缺少此证据不得导出或交付。

retained-v2 接着走[整版交付](#整版交付)。原工作区保存开发来源，实际发布的是试合后验收的版本。

### 旧版工作树的测试与构建

通过 test 检查后，两次调用 candidate --action export --commit <完整提交号> --path <全新运行目录>，分别测试和构建。目录按仓库、变更、提交与运行编号区分，禁止嵌套和复用。只提取已提交的普通文件，运行目录不带 .git。核对两次返回的树和提交一致。在 test-report.md 记录命令、依赖、环境、结果和制品来源。失败输出不复用。

保留 isolation.json 中自动生成的 history 与 exports。将运行实测信息写入 gates.json 的 deliveries[repo]，以下为字段示意，编号取自两次返回的 run。file 是构建目录内制品的相对路径，artifact 是制品字节的 SHA-256 小写十六进制值，保留实物直到归档。

```json
{"commit":"候选提交","base":"生产当前提交","environment":"prod","testRun":1,"buildRun":2,
 "testCommand":"测试命令","buildCommand":"构建命令","dependencyLock":"锁文件摘要或无锁原因",
 "result":"pass","file":"dist/app","artifact":"制品摘要","attempt":"唯一尝试编号","guard":"cas"}
```

### 旧版工作树的发布和归档

- prepare-release 和 production 分别用 --observed-base <从环境实测并映射的完整提交号>，不可用期望值代替。无法确定、前置依赖未交付或版本不一致即停止。核实环境、备份、回滚与人工授权。guard 选择 cas 表示执行平台按预期版本条件更新，mutex 表示持有环境互斥锁期间重读、检查、执行。CLI 只检查声明和文件，不能代替实际部署方的并发控制。
- 在 release.md 记录每次尝试。实际执行后给本次 delivery 补 status、smoke 和 receipt（可核对的回执引用），完整复制到 isolation.json 的 repos[repo].attempts 末尾。失败停止，按授权恢复并记录 recovery 与实测版本。结果未知先查询。重试保留旧记录、换新 attempt、移除旧结果并重新授权。不得伪造回执。纯文档沿用原规则并补 commit，无需生产基线或构建。
- 完成交接记录后逐仓 check --action archive --seal。该显式选项写入 archive-seals.json，普通检查只读。最后一次须返回 allSealed 为 true，证据变化需重查。主仓完成 openspec archive <id> 并核实正式规格后，逐仓 workspace --action release --path <主仓归档目录绝对路径>。若中断，从未完成的仓库继续，可重复释放。保留分支、工作区和其他变更。仅在所有活动绑定完成或安全移交后切换框架版本。

## 整版交付

适用于 retained-v2 生产交付。**Agent** 根据项目指引核对来源、权限和实际版本，执行测试并收集真实决定。**CLI** 在本地试合、检查、登记证据，不会执行输入中的命令、推送或部署。**项目执行端** 负责受保护的合入、部署、去重和查询。自定义 Skill 同样遵守这些关卡。

以同一目标为例，生产仍运行 P，A 已合入主干 H1 后暂停，C 尚未合入。B 从 P 开发，试合 H1 得到 H2。核实 A 仍有效后，整版清单包含 A、B。验收 H2 后按权限合入，取得授权后只部署一次。A、B 各有同一回执，C 的工作区不动。若 A 已上线，清单只新增 B。若没有 B，也可直接续发 H1。

### 核对实际目标

每项在首次试合前将全部交付目标写入规格主仓 `openspec/changes/<id>/releases/targets.json`。下例仅展示结构，须按真实配置填写，保留变更历史。

```json
{
  "version": 1,
  "targets": [
    {"repoId":"team/service","repo":"service","ref":"refs/heads/main",
     "environment":"prod","targetId":"prod/service","trigger":"manual"}
  ]
}
```

repoId 对应实际远端仓库，repo 沿用主工作树目录名。targetId 唯一标识物理部署目标，多个分支指向同一目标时共用保护。按实际触发方式选择 manual 或 on-merge。映射、来源、权限或触发方式不明时停止。核对每项有效版本、绑定、严格校验及 test 准入。范围内有旧协议未发项，列出 ID，按原流程完成或经明确选择后 migrate 并重验。

命令示意，替换尖括号内容。每次操作都要核对 --root 和 --change-root。用 --json 读取完整结果，非零退出暂停相应动作。

```text
devflow release --root <目标工作树> --change-root <规格主仓> --change <id> --action <动作> --input <文件> --json
devflow check --root <目标工作树> --change-root <规格主仓> --change <id> --action <prepare-release 或 production> --release <R> --input <证据文件> --observed-base <P> --json
```

每个输入文件是普通 JSON 对象，含整数 version=1 和完整 target（上例 targets 中的一项），按动作增加下列字段。Git 对象用完整提交号，摘要用小写 SHA-256，依据须可复查且不能含密钥。observed 包含从权威远端读取的 main（主干 M）、生产实测 base（P）、生产修订 revision 和查询依据 mainProof、baseProof。检查时 --observed-base 与 observed.base 一致。不得用本地 HEAD 或计划版本代替实测。

### Test 试合与验证

1. **status、plan** 只读查询。两者均带 observed。先查目标上的未决尝试，包括其他需求发起的操作。plan 另带下表字段，返回计划摘要 K（plan）。P 须为 M 本身或其祖先。版本未知、缺对象、回退未核实或分叉时先核查。
2. **stage** 重传完整计划输入并加 plan=K，另传 --path 指向全新仓外绝对路径。只在该整合目录试合，不修改开发分支和绑定。先解决冲突，再暂存已核实的差异，不自行提交。无文本冲突也要回归线上和待发行为。缺陷回 Coding 修复再测。无法兼容时保留现场，列明影响、尝试与取舍，范围变更回 PRD，契约变更回 TD。
3. **freeze** 重读计划输入并核对 K，另加 resolution 的 status 和 proof。只有已验证兼容才能写 compatible。核对完整差异、父链和额外改动，取得候选提交 H、整版清单标识 R（releaseId）及成员。已合入续发跳过 stage，以 source=null 和完整计划冻结 H=M，不重复合入。
4. **export** 传 --release R 及 --path，输入仅含 version、target 和 purpose，分别指定 test、build 到两个全新目录。核实提交、树和用途，按项目指引测试与构建，保留实物、日志和报告。失败目录不复用。

若兼容修复还改动了非冲突路径，先复核并暂存全部预期修改，在 resolution.proof 中说明额外差异与验证依据。冻结前在整合目录以本次主干完整提交号替换 M，取 `git diff --no-ext-diff --no-textconv --binary --full-index --cached <M>` 标准输出的完整原始字节，计算 SHA-256 小写十六进制值写入 `resolution.diff`。保留换行和二进制内容。暂存内容变化后须重新复核和计算。

| 计划字段 | 核对内容 |
|---|---|
| source | change、base（开发起点 D）、commit（开发提交 S）、diff（完整差异摘要）、review（review.md 的来源依据），绑定时加 generation。D 须为 S、M 的祖先。单项无绑定时核实独立开发分支和已提交修改，仅本项规格目录的未提交记录可排除。续发显式填 null |
| associations | 数组，每笔含 commit、change、proof、disposition。结合已登记合入逐笔覆盖 P 到 M，包括直接、压缩合并和撤销。有效填 included，已证实撤销填 revoked，部分覆盖或不明填 uncertain 并阻断。撤销项不能算已交付 |
| dependencies | 数组，每笔含 change、requires、mode、proof。present 须有生产已满足的依据，same-release 要验证同版顺序和兼容。缺项或循环停发 |

查询 status 时，若有未登记的直接提交、压缩合入或撤销，也要带上 associations。完整撤销 A 后，核对原合入及撤销提交，两者均标记 revoked 并保留依据。仅登记撤销提交、原合入仍列为有效时，若其改动已全部消失，查询和计划都将提示核对原提交与路径。试合中丢失待发内容同样会阻止冻结。

撤销与保留的改动涉及相同文件且最终仍有差异时，逐项确认撤销意图及保留行为。复核 `git diff --no-ext-diff --no-textconv --binary --full-index <P> <M>` 的完整输出。确认无遗漏后，在每笔 revoked 关联中补充 reviewedDiff，取该输出原始字节的 SHA-256 小写十六进制值。无法证实撤销时保持阻塞。

没有关联或依赖时相应数组填 `[]`。下例为 A 已合入、B 正在试合的 plan 输入。使用前替换示意值。已登记合入可沿用原始依据。逐笔对照 P 到 H 的最终行为，不能靠手改清单跳过真实改动。

```json
{
  "version": 1,
  "target": {"repoId":"team/service","repo":"service","ref":"refs/heads/main",
             "environment":"prod","targetId":"prod/service","trigger":"manual"},
  "observed": {"main":"<H1>","base":"<P>","revision":"42",
               "mainProof":"<远端查询记录>","baseProof":"<生产查询记录>"},
  "source": {"change":"b","base":"<D>","commit":"<S>","generation":1,
             "diff":"<来源差异摘要>","review":"<来源复核依据>"},
  "associations": [{"commit":"<H1>","change":"a","proof":"<合入凭据>","disposition":"included"}],
  "dependencies": []
}
```

整版检查输入带 observed、verification。后者含 testRun、buildRun、testCommand、buildCommand、dependencyLock、result、log、report 和 checks。使用两次导出的 run 作为运行标识。按需求 ID 再按场景登记，例如 `{"a":{"AC-1":"pass"},"b":{"AC-2":"pass"}}`。各项 gates.json 的 checks 记录本项结果，test-report.md 保留报告及对应来源。必要场景、交叉行为、依赖与线上回归全通过后才能写 result=pass 并请用户验收。

### 整版审批

先用 prepare-release 取得验收范围。生产前另用 production 取得授权范围。示意原文“验收清单 R 中 A、B 的 H2 版本”和“授权尝试 T 在目标 prod/service 将 P 的修订 42 更新至 H2，覆盖 A、B，使用制品 F”。示例不可登记为决定。实际展示完整清单、提交、报告、目标及相应执行证据，核对用户的真实决定。

每类决定可一次明确覆盖全部成员。分别在各项 review.md 保留原文，在 gates.json 的 approvals 追加 action、date、reference、status、repo、targetId，以及本次检查的 `group = groups[action]` 和 `scope = memberScopes[需求ID][action]`。同版共享 group，各项 scope 不同。检查每项最新决定，漏项、撤回或写到一半均阻断。仅在原范围未变且原文确实覆盖时补齐，再检查。

候选改变须重测、重建、重验收及重新授权。清单或报告变化复核受影响决定。仅制品、环境或尝试变化时，重新核对构建、目标及生产授权，验收输入未变可保留。重开或更换发起者无需重复索要同范围决定。

### Deploy 合入与生产

先写 release.md，核实分支保护、实际环境、制品、备份可恢复性与回滚步骤。每次外部写入前用 **begin** 传 --release R、observed、verification 及 execution 保存意图。操作后用 **record** 传 --release R 及 outcome。重复意图先查询，禁止再次发起。

| trigger | 时序 |
|---|---|
| manual | 全体验收后按 M 条件合入 H，execution 只含 op=merge、operationId 和 permission。权限不足保留候选。读回实际落点等于 H 才记已合入待发布，可暂停。续发跳过已完成的合入。全部生产条件满足后以 op=deploy 单独执行 |
| on-merge | 合入即触发生产。先通过 production，再用 op=merge-deploy 按 M 条件合入，同一尝试只触发一次。流水线须固定 H 与制品、保护生产切换并能查询结果，缺任一条件不得合入 |

部署或合入触发生产时，production 和 begin 的 execution 在 op、operationId、permission 之外还含 attempt（等于 operationId）、expectedBase、expectedRevision、guard、file（构建目录内相对路径）、artifact（实物字节摘要）、backup、rollback。例如记录可还原的快照与校验依据、冒烟失败时按授权恢复 P 及验证读写的步骤。不可逆操作须单独确认。

执行端在实际启动节点最后复读主干、目标、授权和尝试，排队后再查。用 cas 原子比较预期生产提交和修订号，或用 mutex 在目标互斥锁内重读、检查和执行。生产从 P 前进后又回到 P 也须核实新修订。本机文件锁不能代替执行端保护。

- 合入前主干改变则重新试合。实际合入生成不同提交时，以真实落点续发并重新验证。生产启动前主干须等于 H，新增合入时自动重算清单并重验，不用旧授权执行。执行已开始后新增内容留待下次。
- 生产先行变化或条件更新被拒，先查结果。扣除已证实交付项，重算剩余内容，不改写原尝试条件。没有剩余且已有成功证明时仅返回原回执。

### 结果、恢复与归档

record 和 **recover** 的输入含 version、target、outcome。后者含 operationId、status、proof。合入成功填 merged 和实际 commit。生产成功填 success，另给 targetId、attempt、commit、artifact、receipt 和逐项 smoke。合入不等于上线。

- 写入 unknown 或尚未恢复的 failed 时，record 退出 3，分别提示查询或恢复。中断时从执行端查询原操作、实测版本、制品、回执及全体冒烟。仅版本相同不足以认定成功。以 --release R 和原操作号 recover 补齐已证实的结果。只写到 A 时从 B 续作只补缺项。结果未知不重发，确证未执行记 not-executed。
- 部署或任一必要冒烟失败，整次记 failed，停止扩大范围。按授权恢复，保留原 status、proof 和其他失败信息，通过 recover 追加 recovery 的 authorization、base（实测恢复版本）、result、proof。已核实恢复至 P 且 result=pass 时退出 0，原尝试仍为 failed，不能据此归档。复读生产修订号，重新计划，重试用新尝试和新授权。
- 对照 Git 公共目录 devflow-releases 下的目标记录与各项 releases 目录的副本。若本地索引丢失，先核对成员的冻结清单、原意图和执行端查询结果。用原目标、R、操作号和实测回执执行 recover，确认交付索引与各项副本一致。证据有缺口或相互矛盾时暂停，不重新发起 begin，不用旧备份覆盖并发修改，不自动提交过程记录。
- 每项完成全部目标后，逐仓 `check --action archive --seal`，无需实时输入。核对 allSealed 为 true 后在规格主仓归档并复核正式规格。仅释放该项已绑定的工作区占用，无绑定则无需释放。A 目标已齐可先归档，B 仍有其他目标待发则保留 B 的记录和工作区，待齐后独立归档。不得删除分支或工作树。
