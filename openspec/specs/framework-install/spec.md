# framework-install Specification

## Purpose
帮助项目维护者在指定 Git 工作树内安装完整的研发流程工具，保留现有项目规范、依赖和未提交工作，并在目标路径冲突时停止写入。

## Requirements

### Requirement: AC-1.1 首次安装
系统 SHALL 在在未接入的目标仓库运行无参 init时满足以下要求。从官方 Git 远端默认分支安装最新提交，包含五个默认 Skill、检查脚本、依赖说明、交接模板、流程文档和 devflow schema，inspect 可解析五阶段且新变更可使用 devflow。

#### Scenario: 首次安装
- **WHEN** 在未接入的目标仓库运行无参 init
- **THEN** 从官方 Git 远端默认分支安装最新提交，包含五个默认 Skill、检查脚本、依赖说明、交接模板、流程文档和 devflow schema，inspect 可解析五阶段且新变更可使用 devflow。

### Requirement: AC-1.2 保留项目规则
系统 SHALL 在目标已有 AGENTS.md、OpenSpec 配置或业务依赖时满足以下要求。仅补充可识别的框架区段和缺失配置，保留原文及项目依赖。已有其他默认 schema 时保留并提示显式选择 devflow。

#### Scenario: 安装与接入中的保留项目规则
- **WHEN** 目标已有 AGENTS.md、OpenSpec 配置或业务依赖
- **THEN** 仅补充可识别的框架区段和缺失配置，保留原文及项目依赖。已有其他默认 schema 时保留并提示显式选择 devflow。

### Requirement: AC-1.3 重复安装
系统 SHALL 在同一版本在未修改的目标连续安装两次时满足以下要求。第二次零文件变化，流程区段只出现一次，锁文件字节一致。

#### Scenario: 安装与接入中的重复安装
- **WHEN** 同一版本在未修改的目标连续安装两次
- **THEN** 第二次零文件变化，流程区段只出现一次，锁文件字节一致。

### Requirement: AC-1.4 冲突与隔离
系统 SHALL 在目标有不受管理的同名文件、路径越界或其他无关工作区改动时满足以下要求。同名冲突或越界时列明路径并在写入前停止。仅有无关改动时正常安装且不改变其内容或 Git 暂存状态。

#### Scenario: 安装与接入中的冲突与隔离
- **WHEN** 目标有不受管理的同名文件、路径越界或其他无关工作区改动
- **THEN** 同名冲突或越界时列明路径并在写入前停止。仅有无关改动时正常安装且不改变其内容或 Git 暂存状态。
