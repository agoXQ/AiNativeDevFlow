## 实现版本与范围

2026-12-16，AiNativeDevFlow 主工作树 aec43e9，单活动变更，workspace status 报无绑定，核实无其他工作树或隔离占用。只改两个默认技能、各自指南和五个模板。之前的归档及正式规格改动不属本次。

## 任务、AC、测试路径与 Red / Green / Refactor 证据

### Red 原版场景走查

读取两份 SKILL.md 与 references/guide.md，核对 openspec/schemas/devflow/templates 下五份原模板。按 tasks.md 的输入逐项走查。

|任务|原版无法验证的结果|
|---|---|
|1.1 AC-10.6|“增加失败重试”可直接填入“用户目标与非目标”，无受益者、成功判据及未知基线的检查，无法识别把手段当目标。|
|1.2 AC-10.1|用 A、B 升级故障走查，“每个 AC 都能在规格中定位”在只写普通恢复时也能满足，未检出预检冲突和恢复冲突缺失。|
|1.3 AC-10.4|“主流程与异常”允许空数据和权限拒绝均写成无数据，未要求区分可用操作和未知授权。|
|2.1 AC-10.2、AC-10.4、AC-10.6|原 TD 要求事务边界与回滚，但仅写“失败回滚”无法定位恢复前比较位置、两种错误结果与保护编辑的断言。|
|2.2 AC-10.3、AC-10.6|原任务示例仅有编号及 TDD 动词。保留普通恢复测试后删掉恢复冲突、移除目标全部 AC 或新增自动合并，原逐 AC 检查无法逐项定位。|
|2.3 AC-10.5|帮助文案改写时原设计模板保留迁移和性能标题，两指南没有相同文案的前后对照和参数行为回归示例。|

### 可重复的模板和示例回归

在仓库根用 python3 执行下段。检查实际输出、关键提示、同名场景、示例任务编号与负例。语义另做场景走查。

```python
from pathlib import Path
import re
import subprocess

change = 'deepen-prd-td-guidance'
prompts = dict(proposal='价值', prd='观察期', specs='场景名',
               design='技术保证', tasks='预期失败断言')
for name, term in prompts.items():
    rendered = subprocess.check_output(
        ['openspec', 'instructions', name, '--change', change], text=True)
    template = Path(f'openspec/schemas/devflow/templates/{name}.md').read_text().strip()
    assert template in rendered and term in template, name
    print(name, 'OK')

prd, td = [Path(f'.agents/skills/devflow-{stage}/references/guide.md').read_text()
           for stage in ('prd', 'td')]
rows = re.findall(r'(?m)^- \[ \] (\S+) (AC-\S+) ([^（\s]+).*$', td)
assert len(rows) == len({r[0] for r in rows}) == 4
expected = {('AC-9.3', s) for s in ('预检冲突', '写入失败', '恢复冲突')}
expected.add(('AC-2.1', '预览说明'))
assert all(ac in prd and name in prd for ac, name in expected)
actual = {(ac, name) for _, ac, name in rows}
assert actual == expected
missing = ('AC-9.3', '恢复冲突')
extra = ('AC-9.3', '自动合并')
mutated = (actual - {missing}) | {extra}
assert expected - mutated == {missing} and mutated - expected == {extra}
goals = {'G1': 'AC-9.3', 'G2': 'AC-2.1'}
def uncovered(pairs):
    return {g for g, ac in goals.items() if ac not in {item[0] for item in pairs}}
assert not uncovered(actual)
assert uncovered({pair for pair in actual if pair[0] != 'AC-9.3'}) == {'G1'}
print('4 tasks, 3 negative cases OK')
```

### Green 最小修改与回归走查

|任务|实现位置与复查结果|整理与回归|
|---|---|---|
|1.1|PRD 步骤 1 至 3 与提案、PRD 提示。输入重试建议后列出人工介入率与保护编辑两个不同目标，要求核实优先级。|行为目标按文件前后对照，比例示例注明观察期和统计口径，未提供的基线未填值。|
|1.2|PRD 指南 AC-9.3 与规格模板。预检保留个人版、正常恢复回到 A0、恢复冲突保留 A2，B0 和锁不变。|以相同场景名连接两阶段。规格片段明确 WHEN 的触发时点与 THEN 的文件、提示断言。|
|1.3|PRD 条件表与模板。空列表可清筛选，拒绝时不展示记录。申请权限入口和时限保留为未知。|用闭区间 1 至 10 复查 0、1、10、11。命令示例只写输入、状态和下一步，无页面要求。|
|2.1|TD 步骤 1 至 3、指南 D1/D2 和设计模板。定位 installer.apply 的逆序恢复与比较。普通写入异常退出 5，冲突退出 6 并保留备份。|将契约字段、兼容、异步去重和指标依据整理为条件表。未把比较与替换视为原子操作。|
|2.2|TD 步骤 4 至 5 与任务模板。逐场景核对发现缺少 A2 断言、G1 无依据和无来源的自动合并。|示例 4 个唯一任务。首次辅助脚本误将中文括号内引用计入场景名，修正提取边界，断言不变，重跑通过。|
|2.3|两指南 G2 和模板。demo --help 文案由“预览”改为“预览变更，不写入文件”，任务断言目录不变，略去无关迁移。|两阶段共享编号与名称，模板只放提示。五次 openspec instructions 均包含对应完整模板。|

命令记录：在根目录执行上方 Python 片段，五个模板均 OK，输出 4 tasks, 3 negative cases OK。openspec schema validate devflow、openspec validate deepen-prd-td-guidance --strict 及 git diff --check -- .agents openspec/schemas 均通过。走查使用示例输入，无实际业务更新。

全量回归 python3 -m unittest discover -s tests 通过，73 项，148.533 秒，无跳过。

### 模板预览复验 · 2026-12-16

用户反馈“模板感觉不是很直观”。回到 Coding 复查原任务。原检查仅匹配源码。去掉 HTML 注释和标题后，提案、PRD、TD 正文分别为 0、0、0 行。规格与任务只有连续占位符，无法分行核对结果和断言。改用可见 Markdown 字段、分支与填写行，保留阶段、文件和编号规则。

改动与复验：1.1 提案与 PRD 展示目标和成功判据，1.2、1.3 分列流程、异常及验收行，2.1 展示技术保证、调用与失败出口，2.2 用单一任务和四条子项，2.3 统一可见占位符，附 template-example.md。用 markdown-it 渲染五个模板及样稿并检查正文、表格列数及嵌套列表，均通过。重跑上方 Python 片段、schema、严格校验及全量测试，73 项通过。

### TD 方案结构复验 · 2026-12-16

任务 2.1、2.3 复查。原版仅在权衡段要求选择方案，背景和目标分散，兼容性仅在接口字段或约束中出现。检查模板二级标题顺序并验证原有章节仍在。以下从仓库根执行。

```python
from pathlib import Path
td = Path('openspec/schemas/devflow/templates/design.md').read_text()
headings = [line[3:] for line in td.splitlines() if line.startswith('## ')]
required = ['背景','目标','技术方案','统一语言与上下文','领域规则与不变量','方案权衡与接口契约','兼容性','数据迁移与回滚','测试计划及性能预算']
missing = [h for h in required if h not in headings]
assert not missing, missing
assert [h for h in headings if h in required] == required
proposal = td.split('## 技术方案')[1].split('## 统一语言与上下文')[0]
assert all(x in proposal for x in ['推荐方案','替代方案','处理流程','失败'])
print('TD structure OK')
```

原模板断言失败，缺少背景、目标、技术方案、兼容性四个标题。补齐模板并同步 TD 入口、两类指南示例和填写样稿。将方案说明与决策理由分开，保留原五章。两段 Python 回归通过，结构断言输出 TD structure OK，完整测试 73 项通过。
