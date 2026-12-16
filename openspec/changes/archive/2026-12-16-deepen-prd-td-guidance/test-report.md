## 当前版本 · 2026-12-16 TD 方案结构

基线 aec43e9 上九文件差异 b0ea3f50b9f30ea48b852d5068d975dcf01f06cc659be6a40a8e56a911a87c6f。见[填写样稿](template-example.md)。

- AC-10.2、AC-10.6 复验通过。原模板缺少四个独立章节。执行 coding.md 结构断言并用 markdown-it 核对模板及样稿，九章顺序一致，权衡前能读到两套方案和失败路径，兼容性表列有旧脚本和旧锁验证方法。
- AC-10.1、AC-10.3、AC-10.4、AC-10.5 复验通过。三类故障对应相同场景，四个示例任务、三个反例通过，未知指标处理保留，轻量示例交代帮助快照变化和原参数行为。
- 临时项目 verify-td-layout 加载五份 instructions，样稿拆分后通过严格校验，识别一个任务。schema、变更严格校验、git diff --check 通过。python3 -m unittest discover -s tests 共 73 项通过，94.612 秒。未部署或改写历史需求。

## 历史版本 · 2026-12-16 模板预览修正

本次评审以 aec43e9 上九文件差异 13875a835824f6314ae8bfd72aa1b301113701529a238ec68082abab56e133de 为准。下方保留前版结果。见[填写样稿](template-example.md)。

- 原版去除注释和标题后，提案、PRD、TD 无可见正文。新版使用 markdown-it 开启 HTML 渲染并剔除注释后，三者分别有 2、5、5 张表。检查各行列数一致，规格关键字可见，任务含 4 条嵌套说明。
- 按下表重查六项 AC，逐项通过。模板正文可见目标、用户步骤、拒绝与失败、技术保证、契约、断言与回归项。重跑 coding.md 脚本，5 份实际模板、4 条示例任务、3 个负例通过。
- 临时项目 verify-readable-templates 逐阶段核对 instructions，拆分样稿并为规格片段补上 ADDED Requirements 章标题，严格校验通过。openspec list 识别 1 个任务。
- schema 校验、变更严格校验、git diff --check 通过。python3 -m unittest discover -s tests 通过 73 项，207.408 秒。验证了 Markdown 结构，未逐个检查不同编辑器的显示效果。

## 前版记录

## 环境与版本

2026-12-16，AiNativeDevFlow，Python 3.9.6、OpenSpec 1.13.1。主工作树 aec43e9 加本次九个未提交文件改动。git diff -- .agents openspec/schemas | shasum -a 256 得到 142bb8abc33e1d2370f583921a7203238a48bc962548189ce6a1482582b70f1f。原有其他改动未纳入交付。

## AC、场景、命令、预期、实测、结论与证据

|编号|场景与预期|实测与结论|
|---|---|---|
|AC-10.1|区分升级三类失败|PRD 指南逐行给出个人版、A0、A2 及锁、提示、下一步，与规格模板及 TD 场景名一致。通过|
|AC-10.2|区分自动恢复与需人工核对|TD 的 D1、D2 定位 plan 和 apply，分别核对拒绝、逆序恢复及保留备份，退出 3、5、6 与示例条件一致。通过|
|AC-10.3|同一 AC 内遗漏分支及新增无依据任务|示例核对定位恢复冲突与自动合并，其他分支不受影响。通过|
|AC-10.4|空数据和拒绝应有不同操作|走查分别得到清空筛选、禁止显示记录，申请权限与响应时限未擅定。通过|
|AC-10.5|复杂和轻量案例按影响裁剪|四条任务编号唯一，帮助示例只核对文案与目录内容，复杂示例保留三个分支。新建需求能加载五份模板。通过|
|AC-10.6|只提重试时明确目标，移除目标依据时检出缺口|PRD 先区分人工介入率和保留编辑。G1 经 AC-9.3 关联 A2 断言，移除该编号后缺失目标为 G1。通过|

- 执行 coding.md 中 Python 片段，五份实际模板、四项示例任务和三个负例通过。首次解析错误与修正见 coding.md。
- 独立临时目录仅复制 openspec/config.yaml 和 schemas，执行 openspec new change verify-guidance，再对 proposal、prd、specs、design、tasks 分别执行 openspec instructions 对应产物 --change verify-guidance，逐一断言现状依据、成功判据、场景名、技术保证、失败断言等提示存在，全部通过。
- 同一九文件差异的 python3 -m unittest discover -s tests 全部 73 项通过。openspec schema validate devflow、openspec validate deepen-prd-td-guidance --strict 和 test 准入通过。

## 遗留风险及复验

验证范围是默认指引的语义走查、示例核对和模板实际加载。未对不同模型多轮生成结果做统计。未运行案例中的业务升级或部署。项目覆盖技能和保留旧版的需求仍按实际选用版本执行。
