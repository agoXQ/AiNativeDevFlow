## Why

当前 README 要求手动复制 Skill、脚本和 schema，手工合并项目规则并记录版本。inspect 能解释选择结果，check 能核对审批，但两者都无法确认安装的是哪个版本、升级会改动什么。前后端独立迭代时，维护者需要分别升级和复现每个项目的框架版本。

## What Changes

- framework-install 支持在指定仓库初始化并安全合并已有规则。
- framework-version 默认从云端 Git 获取最新提交，支持指定来源、版本查询、锁定恢复和只读诊断。
- framework-update 支持重复 init 与 update 自动选择最新版本、预演、升级、失败恢复及按提交回退。

沿用现有 Skill 选择与审批约束。验收用临时双仓夹具，业务仓接入另行执行。
