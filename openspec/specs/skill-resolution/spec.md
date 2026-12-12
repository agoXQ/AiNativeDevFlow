# skill-resolution Specification

## Purpose
让各仓库按阶段继承、补充或替换默认指引，同时隔离不同仓库的选择。未配置时保留默认行为，显式引用无效时停止执行。

## Requirements

### Requirement: AC-2.1 默认回退
系统 SHALL 在仓库没有配置文件或当前阶段没有任何映射时，仅加载该阶段默认 Skill，不继承其他仓库的选择。

#### Scenario: 按仓库选择 Skill — 默认回退
- **WHEN** 仓库没有配置文件或当前阶段没有任何映射
- **THEN** 仅加载该阶段默认 Skill，不继承其他仓库的选择

### Requirement: AC-2.2 继承
系统 SHALL 在项目未覆盖该阶段或指定 inherit，且存在技术栈映射时，使用技术栈 Skill，没有映射则使用默认 Skill。

#### Scenario: 按仓库选择 Skill — 继承
- **WHEN** 项目未覆盖该阶段或指定 inherit，且存在技术栈映射
- **THEN** 使用技术栈 Skill，没有映射则使用默认 Skill

### Requirement: AC-2.3 扩展
系统 SHALL 在配置 extend 且项目扩展有效时，先执行显式 base 或按继承规则选出的基础指引，再执行项目补充，重复引用不重复执行。

#### Scenario: 按仓库选择 Skill — 扩展
- **WHEN** 配置 extend 且项目扩展有效
- **THEN** 先执行显式 base 或按继承规则选出的基础指引，再执行项目补充，重复引用不重复执行

### Requirement: AC-2.4 覆盖
系统 SHALL 在仓库 A 覆盖 Deploy，仓库 B 无配置时，A 仅采用其项目部署步骤，B 使用默认部署指引，其他阶段不受影响，两者均检查发布授权。

#### Scenario: 按仓库选择 Skill — 覆盖
- **WHEN** 仓库 A 覆盖 Deploy，仓库 B 无配置
- **THEN** A 仅采用其项目部署步骤，B 使用默认部署指引，其他阶段不受影响，两者均检查发布授权
