---
name: project-init
description: "[治理] 在 01_PROJECTS 下新建/导入项目时使用。触发条件：用户要求新建/导入项目，或为项目建 git 远端。v1 六步流程的极简版 + 远端归属必问（GitHub 个人 / Gitea 公司）。"
---

# 新建项目（两件套）

## 流程

0. **先问远端归属（必做，先于一切建仓动作）**：明确问用户「这个项目的 git 远端走 GitHub（个人）还是 Gitea（公司），还是暂不建远端？」速查表见下节。用户没回答 = 不建远端、不 `git init`、不推送，只建本地目录；不得按项目内容自行猜测默认值。
1. `01_PROJECTS/{name}/` 建目录
2. 写 `AGENTS.md`（项目级指令：项目定位、技术栈事实、约束、敏感信息表只引用 credentials.json 的 id）。**头部项目状态段必须写明远端仓库 URL 与归属**：GitHub（个人）/ Gitea（公司）/ 仅本地
3. 写 `README.md`（基本信息）
4. `04_MEMORY/project/proj_{name}.md` 建项目记忆 + INDEX.md 加一行指针
5. 按用户回答建远端并首次推送（见速查表）。用户对「走哪个远端」的回答即视为建**私有**远端 + 首次 push 的授权；若用户要的是**公开**仓库，再按 AGENTS.md 行为不变量 7「对外发布门禁」单独确认
6. `06_LOGS/{name}/` 追加一行立项记录（含远端归属）

## 远端归属速查（用户 2026-12-25 定规：每次新建项目必问，不得默认）

| 归属 | 主机 | 账号 | 仓库地址形态 | 建仓方式 | 认证 |
|---|---|---|---|---|---|
| GitHub（个人） | github.com | `hxdeng63-cmyk` | `https://github.com/hxdeng63-cmyk/{repo}.git` | `gh repo create {repo} --private --source <项目目录> --remote origin`（gh 已登录该账号） | Windows 凭据管理器已存 `git:https://github.com` |
| Gitea（公司） | `gitea.yijingcv.cn:8443` | `andy` | `https://gitea.yijingcv.cn:8443/andy/{repo}.git` | 网页 `https://gitea.yijingcv.cn:8443/repo/create` → 私有 → **不勾**初始化 README → `git remote add origin <url>` | 凭据管理器已存 `git:https://gitea.yijingcv.cn:8443` |
| 仅本地 | — | — | 无远端 | 不建远端；AGENTS.md 标「仅本地」 | — |

- 现有归属：commerce-agent → GitHub（个人）；dyl → Gitea（公司）；tcl / lule 不是 git 仓库（资产与文档面，被根 .gitignore 排除）。
- AOS 根仓库（`D:\dsh-work`）的远端独立于各项目（用户 2026-12-25 定）：`origin` = 自己的私有库 `https://github.com/hxdeng63-cmyk/aos-workspace.git`（GitHub 个人）；`upstream` = 上游公开仓库 `https://github.com/MagicalYuYu/agent-operating-system.git`（只读拉更新，**严禁 push**）。日常 `git push` 走 origin。
- 「看起来像公司项目」不是默认依据：个人项目放公司 Gitea、公司项目放个人 GitHub，都先问。
- 用户 2026-12-25 补充：个人 GitHub 是常态选择，Gitea（公司）按项目在出现需求时由用户指定——新建项目仍按第 0 步问一次，不据此默认。
- 嵌套仓库与根仓库互不可见（根 `.gitignore` 排除 `01_PROJECTS/*`），不需要 submodule。

## 项目类型

- 单一项目：`src/` 直接放代码
- 项目集：`src/` 放子项目目录，AGENTS.md 含子项目清单
- 子目录按 file-placement skill §2 标准骨架与按需启用规则创建（有文件才建目录，禁过度建层）

## 导入已有项目（额外步骤）

- 服务发现：`nssm list`、`docker ps -a`、端口监听扫描
- 凭据提取 → credentials.json（引用不复制）
- 依赖推断（端口连接/配置引用）记入 AGENTS.md"相关项目"
- 已有远端的项目：`git remote -v` 核对归属并在 AGENTS.md 记录；要换远端同样先问

## gotchas

- 禁止 `src/{name}/` 冗余嵌套
- PROGRESS.md/STATUS.md 已废弃：长任务用 goal，项目状态写 AGENTS.md 头部小节
- 敏感信息表只写 credentials.json 的 id，绝不复制 value
- 远端归属没问清就建仓 = 违规；用户跳过提问（未回答）≠ 默认 GitHub
- 已有上游 `origin` 的仓库（如 AOS 根）：先 `git remote rename origin upstream`，再让 `gh repo create … --remote origin` 建自己的 origin；不要把私有内容 push 到上游
- GitHub push 报 `RPC failed; HTTP 401 curl 22` + `send-pack: unexpected disconnect`（GET info/refs 200、POST git-receive-pack 401）：凭据没问题，是 POST 包体超过 1 MiB 被流式发送、401 后无法重发。加 `-c http.postBuffer=524288000` 重推即可；本机 ~/.gitconfig 已配 gh 的 git-credential（`D:\gh.exe`），凭据管理器里的 `git:https://github.com` 是陈旧项
- 在 Codex 等宿主内置终端里 git 可能报 `missing config key GIT_CONFIG_KEY_0`（宿主注入了残缺的 `GIT_CONFIG_*` 环境变量）：先清掉 `GIT_CONFIG_*` 再用 git
- 公司 Gitea 用 `gitea.yijingcv.cn:8443` 会 301 到 `gitea.yijingcv.com:8443`（git 每次报 warning: redirecting）；新建远端直接写 `.com` 域名，老仓库的 `.cn` remote 可继续用。
