# DF-007 验收报告

2026-12-12，AiNativeDevFlow 基线 ab3078f 加本地待评审变更。python3 -B -m unittest discover -s tests 在本仓运行 35 项全部通过（23.285 秒），包含新增 19 项和原 16 项。openspec schema validate devflow、openspec validate add-framework-cli --strict 与 git diff --check 通过。

|场景|验证结果|tests/test_install.py 中的 test_ 用例|
|---|---|---|
|AC-1.1|启动器跨目录安装后，新 OpenSpec 变更使用 devflow，五阶段可解析|launcher、remote|
|AC-1.2|原有规则、依赖和其他 schema 得以保留|merge|
|AC-1.3|重复安装计划为空且锁修改时间不变|merge|
|AC-1.4|拦截同名及链接路径，无关暂存树不变|conflict、project_files|
|AC-2.1|自定义远端持久化，本地未提交内容与绝对路径未写入|source_choice、bad_remote|
|AC-2.2|两仓安装不同版本后断开来源仍可查询|two_projects|
|AC-2.3|锁定恢复只补缺，坏锁、冲突选项被拒绝|recovery、locked_with_edit|
|AC-2.4|离线诊断通过，缺依赖、缺文件、损坏配置时失败|two_projects、dependency_and_write、protect_config|
|AC-2.5|默认分支 trunk 超过标签后两命令均获取新提交|remote|
|AC-2.6|一次 fetch 后源前移仍取原提交，附注标签和完整对象号可用|moving_head、annotated_tag_and_scale、remote|
|AC-2.7|模拟超时、认证失败和断网，错误脱敏且既有锁不变|timeout_and_auth、two_projects、bad_remote|
|AC-3.1|只读预演未生成锁，活动变更显示阻塞|merge、active_and_local|
|AC-3.2|旧托管项移除，保留自定义部署、规格和历史|project_files|
|AC-3.3|本地修改、无效版本及过期计划被拒绝|active_and_local、invalid_version、transaction|
|AC-3.4|写入及校验失败均补偿，并发修改无法恢复时保留事务|transaction、dependency_and_write|
|AC-3.5|按旧提交切换后 doctor 成功|remote|
|AC-3.6|活动变更阻止切换，允许同版恢复|active_and_local|
|AC-3.7|未接入时 update 提示先 init|update_without_lock|

默认 URL 通过测试进程私有 Git 配置映射至本地临时仓库，禁用外网协议。另以 git ls-remote --symref 只读确认真实 GitHub HEAD 为 main 的 ab3078f。该版本尚无 installer.py，完整线上安装须发布新提交后复验。没有写入业务仓库。未验证真实私有 SSH 环境和断电恢复。无关文件测试覆盖一万份文件下的安装与幂等性，未直接计量文件系统调用。
