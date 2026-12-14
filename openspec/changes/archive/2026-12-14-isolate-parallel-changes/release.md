## 版本与目标环境

2026-12-14 发布准备记录。原候选 a3d1d5f32501f1274990424dc9f1063e39858ba4 在旧客户端升级演练中失败，停止发布。修订版已验收并获授权。

- 参照前两次交付，拟将框架源码快进发布至 https://github.com/agoXQ/AiNativeDevFlow.git 的 main。仅限本次源码交付。无业务系统部署、数据库迁移、版本标签或服务重启。
- git ls-remote 实测远端 HEAD 指向 main，备份与回滚基线为 703df66d74f8d2c97de4f261d9c7d116b353e0f3。执行前重新核实。
- 临时 Git 仓修订候选 5383767747bd36908a6f945671ae76b011d378fd，父提交为上述基线，树 1ab662ee03b0d26c96bef3f6ca100add9f8f1cdc。仅 12 个实现、测试与指引文件发生变化。变更材料保留在规格主仓，交付验证后再处理归档。
- 增量包 /private/tmp/devflow-release.81mcOLVw/revision.bundle，SHA-256 为 3798b0971de2b79ace93e520bc3005360a21319168fd4f8211296193fce0c859。需基线对象，git bundle verify 通过。临时目录可能被清理，制品丢失时须重新核对提交与授权范围。

## 发布步骤及回滚条件

1. 复核修订版验收、prepare-release、批准的仓库与目标分支、候选提交和实际远端基线。保留独立基线检出，核对可恢复性。要求 Git、POSIX 文件锁、Python 3.9+、PyYAML 6.x 与 OpenSpec。保留目标项目配置及原锁，禁止有活动变更的项目跨版升级。
2. 记录实际环境与制品，取得对应用户授权，通过 production 检查后才从已核实提交常规快进推送。禁止强推。远端变化、候选不符、审批不匹配或任何检查失败立即停止。
3. 从远端重新核对 main 提交号。使用全新临时仓从默认源安装，检查 version、doctor、inspect、schema 校验、同版更新零写入及旧版项目升级。核对隔离模块可用和测试通过后才记录成功。
4. 若推送结果未知先查远端。若失败停止扩大范围并保留记录。已发布后需回滚时另行授权，在干净检出核对分支后 git revert 对应候选，检查回退树和基线一致，再快进推送并重复冒烟。远端有后续变动或冲突则暂停人工核对。下游仓库须确认无活动变更，备份锁和受管内容后用新版启动器指定旧提交回退，检查 version 和 doctor。

## 授权记录

用户原文“可以，验收通过，开始发布准备吧”对应工作树 bc3e83651b60。该验收不覆盖修订版，未授权生产操作。

2026-12-14 修订版授权原文“可以，修订版 5383767 验收通过，授权发布到 GitHub 的 main 分支。” 核对远端 main 和独立基线检出均为 703df66。

## 执行结果与冒烟验证

原候选干净检出 48 项通过，新启动器升级、回退通过。旧版项目用自带脚本 update 返回成功，但漏装 scripts/isolation.py，inspect 缺模块、doctor 返回 2。修订后沿用旧版安装器识别的托管路径提供兼容副本，见 test-report.md。原候选未发布。

2026-12-14 修订版交付成功。生产检查通过后，GitHub main 从 703df66 快进至 5383767747bd36908a6f945671ae76b011d378fd。远端 HEAD、main、全新检出与本地 main 一致。新检出树为 1ab662ee03b0d26c96bef3f6ca100add9f8f1cdc。python3 -B -m unittest discover -s tests -v 共 49 项全部通过，46.819 秒，检出保持干净。

两个临时项目分别从默认 GitHub 来源全新安装、从 703df66 用旧版自带 update 升级。version 均返回指定提交，doctor、inspect、OpenSpec schema 校验、workspace start 和 status 均通过。新安装同版更新零写入。无需回滚。源码提交不含正式规格与交接归档。两者按用户后续授权单独提交到 GitHub main。
