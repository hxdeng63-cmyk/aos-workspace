---
name: project-init
description: "[治理] 用户要求在 01_PROJECTS 新建、首次克隆或拉取、导入正式项目时，自动完成项目初始化、AOS 映射和本机 Orca 接入。为项目建 Git 远端时也用本技能核对归属。"
---

# 新建和导入项目

## 流程

0. **先核对远端归属**。新建仓库前问清「这个项目的 Git 远端走 GitHub（个人）还是 Gitea（公司），还是暂不建远端？」未回答只建本地目录，不 `git init`、不建远端、不推送。导入用户已指定的现有仓库时核对来源和归属，保留原远端，不重复建仓或推送。归属不明或拟更换远端时先问。
1. 在 `01_PROJECTS/{name}/` 新建或导入。正式 Git 项目先按下节核对拟用的本机名称和项目卡归属。保留已有文件、仓库规则和本地改动，只补缺项。
2. 项目根 `AGENTS.md` 写项目定位、技术栈事实和约束，敏感信息只引用凭据 id。头部项目状态段写去除凭据后的远端 URL 与归属，或标明仅本地。
3. 项目根 `README.md` 写基本信息。
4. 由获授权主协调者核对 `04_MEMORY/project/proj_{name}.md`（项目名中的 `-` 换成 `_`）。新项目确认无同名卡后独占新建，在 `04_MEMORY/INDEX.md` 补齐指针。已有卡复用，需更新时按[工作区协议](../../workspace-entry.md)核对版本并加锁。执行者只回报建议。
5. 仅对新建远端按用户回答建库并首次推送（见速查表）。用户对「走哪个远端」的回答即视为建**私有**远端和首次 push 的授权。**公开**仓库仍按 AGENTS.md 行为不变量 7「对外发布门禁」单独确认。
6. `06_LOGS/{name}/` 追加一行立项记录（含远端归属）
7. 在主 AOS 用 `python -B -X utf8 scripts/check_placement.py --project <项目目录名>` 核对项目两件套与实际检查范围。正式 Git 主仓继续执行下节，完成核验才可报告接入成功。

## 本机自动接入 AOS 与 Orca

用户明确要求新建、首次克隆（拉取）或导入项目，且项目按落位规则成为本机 `01_PROJECTS` 下的正式 Git 主仓时，经办 Agent 在该任务内逐仓自动接入，无需另等配置指令。旧仓日常 `git pull`、临时克隆、资料目录、陌生仓库和关联工作树不触发。不扫描目录或登记表扩大范围，不安装后台监控。用户明确拒绝、撤销或限制的项目保持原状。

1. **核对主仓和映射。** 在主 AOS 核实目标绝对路径与 Git 主仓一致，排除重定向。在 `.dsh/project-map.json` 中复用或仅补本仓的 `id`、`project`、`path`。`id` 对应仓库末级目录名，`project` 对应 `01_PROJECTS` 下的项目目录名，`path` 是从 AOS 根起算、用正斜杠分隔的相对路径。
   - 写入前按 [映射校验逻辑](../../../scripts/resolve_project.py) 检查完整候选表。标识和每级本地目录名均应匹配 `[A-Za-z0-9][A-Za-z0-9_-]*`，业务项目不得用 `aos`。仓库标识忽略大小写后唯一，项目名忽略大小写并将连字符转为下划线后不得与其他项目共用一张卡。
   - 名称不合规、路径或归属冲突时保留原表，报告冲突并建议可用的本地名，不擅自移动已有仓库。核对原表未变后再按根规则写入，保留其他条目。
2. **核对就绪状态。** 在实际主仓根按本机条件入口运行主 AOS 的 `aos_context.py`。要求退出码为 0，`matched`、`ready`、`primary` 均为 true，路径、仓库、项目、协议和项目卡指针均与目标一致。不得调用业务仓内的同名脚本。
3. **登记主仓。** 在 Orca 本机环境按绝对路径查重，缺失时添加该已有 Git 主仓，回读唯一路径、仓库 ID 和主工作树归属。先核对现有钩子。如有自定义 Setup、明确禁用或仓内配置冲突，保留原值并报告，暂停该仓后续接入。未经确认不替换、拼接或执行未知脚本。
4. **配置 Orca。** 在「项目设置 → 钩子与清理 → 工作树挂钩」中核对 `hookSettings.mode=auto`。将下方生成并核对的 Setup 命令填入本机项目设置脚本（`hookSettings.scripts.setup`），设 `setupRunPolicy=run-by-default` 和 `setupAgentStartupPolicy=wait-for-setup`。已符合的设置直接复用。保留其他钩子和设置，不写业务仓配置，不改全局默认。保存后重新打开或通过接口回读实际脚本和两项策略。
5. **核验并添加单仓许可。** 回到主 AOS 根目录，以下脚本均用生成 Setup 命令时的可信 Python、相同隔离参数及主 AOS 脚本绝对路径。`--repo` 使用映射的 `id`，不用 Orca UUID。
   - 运行 `scripts/aos_orca_enroll.py --repo <仓库标识>` 只读预检。它会回读 Orca 设置并在主仓独立验证 `AOS READY` 回执。
   - 仅当本次接入的仓库返回 `WOULD APPROVE` 时，为同一命令加 `--apply`，要求返回 `APPROVED`。若已是 `ALREADY APPROVED`，跳过写入。回读 `.dsh/orca-launch.local.json` 的 `approved`，确认只发生预期变化。
   - 运行 `scripts/orca_checked_launch.py --check --repo <仓库标识>`，要求退出码为 0 且返回对应仓库的 `CHECK OK`。检查与设置回读缺一不可。

在 Windows 主 AOS 根目录使用本机可信的 Python（当前接入工具要求用户主目录下的 `miniconda3/python.exe`）和 `-I -S -B -X utf8` 参数运行 `scripts/render_aos_entries.py YYYYMMDD_local`，将日期替换为当天日期并选用未占用的名称。核实生成的 `07_EXPORTS/aos_system/YYYYMMDD_local/orca/setup-command.txt` 指向本机解释器和主 AOS 的 `scripts/orca_setup.py`，将其中的一行原文用作 Setup 命令。已有同机生成且路径仍有效的命令可直接复用。

逐仓报告映射、登记、设置回读、许可和就绪核验结果。工具不可用、回执不明或未通过时，保留现场，报告完成项与缺口，先核实现状再续办。接入不授予创建工作树、启动 Agent、部署或发布的权限。获准启动时另按[工作区协议](../../workspace-entry.md)执行，不能以「等待 Setup」代替启动前核验。

## 远端归属速查

| 用户选择 | 操作 |
|---|---|
| GitHub（个人） | 核对用户指定的个人账号、目标仓库和可见性。 |
| Gitea（公司） | 核对公司实例、命名空间和访问权限。 |
| 仅本地 | 在项目说明中标明仅本地，保留已有远端配置。 |

AOS 根仓和业务仓各自管理远端。推送前核对目标仓库与分支。已有 `upstream` 只用于读取上游更新，个人修改推到自己的 `origin`。本机账号、内部地址和项目清单只保存在相应的本地配置或项目卡中。

## 项目类型

- 单一项目：`src/` 直接放代码
- 项目集：`src/` 放子项目目录，AGENTS.md 含子项目清单
- 子目录按 file-placement skill §2 标准骨架与按需启用规则创建（有文件才建目录，禁过度建层）

## 导入已有项目（额外步骤）

以下调查仅在任务已授权相应范围时执行，单纯接入 AOS 和 Orca 无需执行。

- 服务发现：`nssm list`、`docker ps -a`、端口监听扫描
- 凭据提取 → credentials.json（引用不复制）
- 依赖推断（端口连接/配置引用）记入 AGENTS.md"相关项目"
- 已有远端的项目：`git remote -v` 核对归属并在 AGENTS.md 记录；要换远端同样先问

## gotchas

- 禁止 `src/{name}/` 冗余嵌套
- PROGRESS.md/STATUS.md 已废弃：长任务用 goal，项目状态写 AGENTS.md 头部小节
- 敏感信息表只写 credentials.json 的 id，绝不复制 value
- 远端归属没问清就建仓 = 违规；用户跳过提问（未回答）≠ 默认 GitHub
- 私有仓库返回 `Repository not found` 时先核实地址和已登录账号的访问权限，不猜测仓库名。
