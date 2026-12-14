## 实现版本与范围

2026-12-14，基线 703df66d74f8d2c97de4f261d9c7d116b353e0f3 的本地工作树。实现 scripts/isolation.py、devflow.py 和 installer.py，更新指引及测试。原工作区只有本变更材料。本次开发沿用单任务路径，仅在临时仓建立测试工作树。未提交、未部署。

## 任务、AC、测试路径与 Red / Green / Refactor 证据

测试入口为 python3 -m unittest discover -s tests -p test_isolation.py -k <关键词>。1.8 安装测试改用 test_install.py。下表按失败断言、最小实现和回归组织。

|任务与验收|关键词|首次失败|实现与回归|
|---|---|---|---|
|1.1 AC-8.1|start|并发 start 返回 2，期望至少一个成功|分支、目录锁、双侧索引。并发重试、同文件修改及原暂存树保持通过|
|1.2 AC-8.2|resume|status 返回 2，期望绑定|抽取 verify，核对注册路径、分支和公共目录。换代、错目录、分支漂移、丢失与 pending 阻塞通过|
|1.3 AC-8.4|candidate|inspect 未返回提交与差异|集中检查候选，比较其他活动分支。脏目录、共享提交、未复核与过期提交拒绝通过|
|1.4 AC-8.3、8.4|snapshots、edges|已复核提交导出返回 2。补测发现跨任务嵌套输出被接受|批量读取 Git 对象，独立目录与运行清单，统一保留路径检查。忽略文件、同名输出、嵌套拒绝通过|
|1.5 AC-8.3、8.5|scopes、cross_repo|生产检查额外缺验收与交付目标|稳定 repo、候选摘要与制品哈希。跨仓、B 变动、环境与实物变化通过|
|1.6 AC-8.5|baseline、rebase|缺实际基线仍允许准备|比较实际版本并核实 guard。模拟条件更新拒绝抢发，B 交付后换代保留 B 修改并拒绝旧运行证据|
|1.7 AC-8.6|archive|无回执仍可归档|逐次复核回执、封存并释放索引。模拟失败恢复、重复、乱序、未归档释放及 B 继续工作通过|
|1.8 AC-8.1、8.2、8.6|parallel_install、documentation|安装后缺 isolation.py|安装清单加入模块，保留旧锁读取，切换前检查公共占用。安装、单任务、换代及文档路径通过|
|1.9 AC-8.1 至 AC-8.6|guidance|六份指引和模板缺 isolation.json|更新入口、交接与流程。逐项对照 start、resume、baseline、archive 场景并通过文本检查|

回归命令 python3 -m unittest discover -s tests -v，47 项通过，随后新增的 -k rebase 独立通过。git diff --check、openspec schema validate devflow 和 python3 -m compileall -q scripts tests 通过。首次编译缓存写入受沙箱限制，获得权限后重跑通过，不计为行为失败。

性能实测为 arm64 Darwin 25.5.0，Git 2.39.2。10 个绑定、1 万个小文件，预热后 20 次 status 的中位数 0.104 秒，P95 0.108 秒。B 新增 1 万个未提交文件前后各 5 次 A 候选检查中位数 0.223 和 0.217 秒。单次导出 1.854 秒，输出占用 40076 KiB。未计外部构建工具的磁盘空间。

### 1.8 发布准备回退与兼容性修复

已验收的原候选 a3d1d5f 使用新版启动器升级成功，但旧版启动器使用固定文件清单，实际升级返回 0 后 inspect 缺少 isolation 模块、doctor 返回 2。停止发布。新增 tests/test_install.py 的 test_legacy_snapshot，先按旧清单还原安装目录和锁，断言 inspect 返回 0，实测返回 1。增加旧版能接收的托管副本，按锁校验加载，安装时比对副本，保留旧清单的 --locked 恢复。运行 python3 -B -m unittest discover -s tests -p test_install.py -k legacy_snapshot，通过 inspect、doctor、锁定恢复与后续升级。后续修改隔离模块要同步两份文件，测试检查字节一致性。
