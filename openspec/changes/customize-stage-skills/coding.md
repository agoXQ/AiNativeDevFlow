# Coding 证据

运行 python3 -m unittest discover -s tests -v，测试位于 tests/test_flow.py。按行为组先运行失败测试，再实现并回归。使用临时目录与本地 Git 夹具，不访问业务系统。

|任务|失败或缺失场景|实现与复验|
|---|---|---|
|1.1|初始空计划未给出默认来源|test_default 验证缺省及栈选择|
|1.2|无效版本和重复键仍退出 0|test_invalid、test_broken_skill 验证退出 2 与脱敏|
|1.3|没有基础与扩展顺序|test_extend 验证强制默认及去重。互斥文本由 Agent 对照来源暂停|
|1.4|覆盖未返回项目路径|test_override、test_two_repos 验证覆盖与无执行|
|2.1|空检查在缺审批时返回 0|test_decisions 逐级移除及恢复依据|
|2.2|失败记录被放行|test_failures、test_nested_task、test_missing_required_check 验证缺证据及失败|
|2.3|范围改变后旧确认仍有效|test_stale、test_recovery、test_two_repos 验证摘要和授权隔离|
|3.1|原 PRD、TD 无重叠和跨域示例|按案例核对单股训练缺口和跨仓授权边界|
|3.2|原指引无环境失败辨别示例|按依赖缺失与行为断言分别走查，前者不能登记 Red|
|3.3|原部署指引缺静态资源故障实例|按首页成功、脚本缺失场景核对停止与回滚|
|3.4|schema 硬编码默认指引|test_default_schema_routes、openspec instructions coding 验证选择入口|
|3.5|原仓库无双仓夹具及回归矩阵|16 项测试、5 个 Skill 校验和 OpenSpec 严格校验通过|

补充回归中发现嵌套未勾选任务被忽略、错误类型的索引触发异常，先复现两项失败再修正任务匹配和类型校验。Python 3.13.9 全套 16 项通过。
