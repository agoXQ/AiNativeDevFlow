# DF-007 实现与证据

2026-12-12 基线 ab3078f，原 16 项通过。按行为组在隔离工作区运行 python3 -B -m unittest discover -s tests -p test_install.py -v，再执行全量回归。路径为 tests/test_install.py。

|任务|首次缺口与修复|复验|
|---|---|---|
|1.1|原入口仅接受 inspect/check，新增分发与 bin 启动器|test_update_without_lock、test_launcher|
|1.2|原入口不接受来源与凭据脱敏参数，新增 Git 适配|test_bad_remote、test_timeout_and_auth、test_source_choice|
|1.3|无远端取版能力，按一次 FETCH_HEAD 固定快照|test_remote、test_moving_head|
|2.1|原流程要求人工复制，新增区段合并与路径白名单|test_merge、test_conflict|
|2.2|锁定与版本选项冲突曾输出非 JSON，锁定恢复遇到其他编辑时未补缺，已修复|test_recovery、test_locked_with_edit、test_two_projects|
|2.3|原 CLI 无差异预演和选择性升级，增加摘要对比|test_project_files、test_merge|
|2.4|重复 init 未实现活动变更检查，统一切换保护|test_active_and_local|
|3.1|缺少事务入口，新增逐文件替换与补偿|test_transaction、test_dependency_and_write|
|3.2|doctor 曾放行损坏的 OpenSpec 配置，改为解析配置|test_protect_config、test_dependency_and_write|
|3.3|原流程无法复现旧提交，新增显式版本及不变跳过|test_annotated_tag_and_scale、test_remote|
|3.4|原 README 要求手工复制，改为从框架检出启动并说明恢复|test_launcher、test_project_files|

第一次安装测试六项断言失败，另有缺 JSON 输出错误。追加测试复现恢复和配置诊断缺陷。实现并修复后隔离副本 35 项通过。未接入真实业务项目。
