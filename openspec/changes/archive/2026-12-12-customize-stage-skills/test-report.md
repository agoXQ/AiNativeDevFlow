# DF-001 至 DF-004 产品验收报告

2026-12-12，基线 1c2c798 上的本地工作区，尚未提交。Python 3.9.6 / PyYAML 6.0.2 在目标仓库执行 16 项通过（4.46 秒），Python 3.13.9 / PyYAML 6.0.3 在隔离副本执行 16 项通过（3.93 秒）。命令为 python3 -m unittest discover -s tests -v。测试夹具和审批均为模拟数据，实际变更仅登记 PRD 与 TD 的真实批准。

|AC|预期与实测|证据|
|---|---|---|
|1.1|五阶段指引有输入、示例、退出与失败交接，逐份检查通过|references/guide.md、五份 quick_validate、test_default_schema_routes|
|1.2|缺失或环境类 Red 拦截，实测退出 3|test_failures|
|2.1|无配置和空映射均返回默认路径|test_default|
|2.2|仅声明 stack 时按阶段选择|test_default|
|2.3|先基础再补充，重复来源去重|test_extend|
|2.4|A 覆盖、B 默认，再查 A 仍覆盖，未执行标记命令|test_two_repos、test_override|
|3.1|错误路径或无效 Skill 均退出 2|test_invalid、test_broken_skill|
|3.2|重复键、类型、版本、别名和越界均被拒绝|test_invalid、test_bad_config_type|
|3.3|inspect 返回来源、原因和顺序，一万无关文件不改变结果，代码走查无业务目录遍历|test_large_workspace、test_extend|
|4.1|缺少各级审批均退出 3，纯文档不能放行生产|test_decisions、test_document_delivery|
|4.2|缺索引要求恢复，修改范围、目标、实现、设计均阻止旧批准|test_recovery、test_stale、test_two_repos|
|4.3|未测、阻塞、失败、遗漏检查与冒烟失败均拦截|test_failures、test_missing_required_check、test_nested_task|

openspec schema validate devflow、openspec validate customize-stage-skills --strict 和 git diff --check 均通过。未做真实生产部署或远端 CI 验证。语义冲突及审批真实性仍需人工核对。含子模块或符号链接的工作树暂不支持生成发布摘要。当前验收范围为框架本身。
