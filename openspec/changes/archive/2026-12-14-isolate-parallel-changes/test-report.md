## 环境与版本

2026-12-14，AiNativeDevFlow 本地工作树，基线 703df66d74f8d2c97de4f261d9c7d116b353e0f3，未提交。按 devflow.implementation 排除本变更材料，测试前后摘要均为 bc3e83651b60b4c68c00e581fb63c09e68b7e7cd8a5f210ffa44f34b3b17f9ef。arm64 Darwin 25.5.0，Python 3.9.6，Git 2.39.2。

## AC、场景、命令、预期、实测、结论与证据

运行 python3 -B -m unittest discover -s tests -v，48 项全部通过，44.622 秒。每项使用临时目录，Git 操作使用本地仓库，环境更新与授权为模拟夹具。下列用例见 tests/test_isolation.py。

|编号|预期|实测与结论|
|---|---|---|
|AC-8.1|同文件独立编辑，保留主仓暂存区|test_start 并发申请后保留唯一绑定，两份内容独立，原索引树相同，通过|
|AC-8.2|唯一绑定可恢复，异常拒绝|test_resume、test_edges 验证错工作树、分支漂移、丢失、事务中断、损坏记录和换代，保留旧现场，通过|
|AC-8.3|B 不干扰 A 的输入、制品和审批|test_snapshots、test_edges、test_scopes 验证同名输出隔离，阻止嵌套，修改 B 后 A 的检查仍通过|
|AC-8.4|仅导出核实过的 A|test_candidate、test_snapshots、test_scopes 拒绝脏状态、共享提交、过期提交、未复核差异、制品替换。A 导出不含 B 标记，通过|
|AC-8.5|抢先上线或变更目标时停发|test_baseline、test_rebase_after_delivery、test_cross_repo、test_scopes 验证缺实测值、缺并发保护、版本漂移和环境变化。换代保留 B 修改，旧运行证据失效，通过|
|AC-8.6|失败停发，成功只释放 A|test_archive 模拟失败与恢复、重复及乱序回执、归档目录移动前后重试。B 的提交和未提交内容均保留，通过|

补充验证二进制文件。使用 Parallel 临时夹具在 A 提交包含 0 至 255 全部字节、权限 0755 的文件，复核后导出，逐字节和执行位断言通过，B 的 HEAD 与文件未变。安装、升级、单任务与纯文档回归通过。性能测量见 coding.md，查询 P95 0.108 秒，达到小于 1 秒目标。git diff --check、Python 语法检查、openspec schema validate devflow 与变更严格校验通过。

## 遗留风险及复验

编码阶段发现跨任务嵌套导出和损坏清单异常，修复后 test_edges 及全量回归通过。仅验证本地 POSIX 环境。未接入真实生产平台，条件更新或互斥由部署端执行，CLI 不验证平台是否真正持锁。业务归属、复制代码和实际回执仍需人工复核。未执行生产操作或归档本变更。验收只适用于上述工作树。

## 2026-12-14 修订版复验（当前待验收）

原版 48 项记录仅适用于历史版本。原版发布准备时，真实旧安装器升级后缺少 isolation 模块，inspect 报 ModuleNotFoundError，doctor 返回 2。原候选停用，修复记录在 coding.md 1.8。

- 本地主仓工作树摘要 3ecc13f791cdb86b3a922a9c8bfb14d413e7f64eef35d438f408e3a9206ddea5。临时仓提交 5383767747bd36908a6f945671ae76b011d378fd，排除本变更目录后，主仓与干净检出的 75 个文件路径、内容和执行位逐项相同。工作树摘要含绝对路径，比较时统一使用主仓路径。
- 新检出执行 python3 -B -m unittest discover -s tests -v，49 项全部通过，45.605 秒，检出保持干净。复验涵盖原六项 AC、安装回归及新增 test_legacy_snapshot。git diff --check、schema 校验和制品校验通过。
- 临时项目先安装 703df66，再由该旧版脚本 update --source 指向临时修订仓。inspect、doctor 成功，update --locked 零写入，后续普通 update 补齐独立模块并更新锁。再次 doctor 成功。指定 703df66 完整提交号回退并通过 doctor。全新安装、同版更新零写入及 schema 校验通过。未推送远端。兼容副本必须与主模块同步，已加一致性检查。
