# AOS 2.2 的 Orca 任务接力

本机 Orca 的协调者可以把接单、独立验收和交付回执记入同一个 AOS 项目卡。前端在分配的工作树内执行，系统架构师按原始验收标准独审，文档工程师只从已放行的同一版本出稿。每个角色都用自己的身份和新任务会话。项目正式写权限、公开发布和合并仍由本次授权决定。

## 选择任务入口

日常单人任务继续沿用原方式。已获准在 Orca 里做多 Agent 接力，并且需要防止下游误放行时，用下表的受控流程。当前实现接受显式选择该流程的新 L3 任务。保持已有任务、业务优先级和授权等级。预算参数 1 至 5 仅表示这一条受控任务的额外修复次数。按照适用的停止条件结束当前分支。

## 协调者操作

在目标工作树运行主 AOS 的上下文检查，核实仓库、分支、修改范围及本次项目卡授权。创建新工作树和启动 Agent 沿用受控启动入口。通过主 AOS 的 `scripts/aos_tasks.py` 从目标工作树读取 `list` 或 `show <id>`。每次写入重新获取卡版本，将一条 UTF-8 JSON 事件交给 `apply --coordinator --expected <version> --reason <reason>`。事件共有 `op`、`id`、`next` 三个字段。保留原有 `create`、历史归档与独占锁流程。[任务接力和卡片版本](AOS-2.1.md)

| 动作 | 事件字段 | 成立条件 |
|---|---|---|
| 认领 | claim，owner、reviewer、recipient、scope、run、dispatch、budget | 在正确工作树预先指定互相独立的执行者、审查者和接收方、相对路径及本次唯一派工标识，成功后才发任务。 |
| 接单 | ack，dispatch、owner、checkout、scope、receipt | 在对应的新会话核对真实发件人、请求、原生回执和执行者报告的现场身份。送达不清时用 unknown 加 dispatch 保留占用，先核对原请求。 |
| 送审 | submit，dispatch、revision、sha256、evidence | 执行者回报实物与校验值，协调者记录 HEAD 和范围快照。可检查的文件须能被范围快照覆盖。 |
| 独审 | decision，dispatch、revision、head、snapshot、reviewer、review、verdict、checks | 审查者独立于历次执行者。按原条件逐条记录 criterion（自 0 开始）、布尔 passed 和单行 evidence；只有全部通过才可 pass。 |
| 返工 | revise，新 dispatch | 原执行者按拒收证据修复，重新接单、提交、独审。同一反例初次失败后两次修复仍失败即暂停；修复轮数达到约定上限时也暂停。 |
| 放行 | deliver，dispatch、revision、snapshot | 独审核对同一版本后仅预留一次交付，另行发出下游请求。Orca 的审查任务 completed 或 succeeded 只说明审查已运行。 |
| 接收确认 | confirm，dispatch、receipt | 核对下游真实回执以及所收实物的版本与摘要。list 的 phase 为 confirmed 后才能启动依赖。 |

由协调者使用 Orca 原生消息投递和收取回执。脚本只管理卡片状态。执行者的幂等操作要在实际写入处实现，并使用同一任务标识。先查证回执不明的请求，禁止重复下发。向旧会话发消息、变更 Bot 默认模型或接管在途工作需要相应授权。

## 接单、复核与接收凭据

对单次原生聊天派工，保留 Orca 返回的 requestId、operationId 和首次投递正文。确认结果不明时先核实现场，按宿主回执指示用同一 requestId 和相同正文执行 `agent send --retry-request`。已存结果只读复用。重新生成请求编号会形成一次新操作。跨会话和外部服务各自在副作用发生处做幂等处理。

可信的本机协作流程使用主 AOS 的 `06_LOGS/<项目>/orca/<run>/<dispatch>/` 保存该轮记录。先由对应角色或已核对真实入站消息的适配器独占创建证据，再交协调者提交事件。JSON 采用 UTF-8 BOM。三份记录都含 task（任务 ID）、run、dispatch。表内各字段须精确符合对应事件与当前任务。

| 记录 | 附加字段 | 来源 |
|---|---|---|
| ack.json | owner、checkout、scope、receipt | 核对新会话、发件人、请求及接单文本。Bot 使用 `aos_orca_receipt.native_answer` 解析入站，再交 `acknowledge` 核对。优先使用单独一行 `ACK <任务> <派工> <checkout> <范围>`，多路径用空格、竖线、空格连接。 |
| review.json | revision、head、snapshot、sha256、reviewer、verdict、checks、review | 独审者对当前实物逐条复测后生成。 |
| receipt.json | revision、head、snapshot、sha256、recipient、receipt | 接收者核对实际接收到的实物后签收，Bot 的入站回执还需核对原请求与版本摘要。 |

每次独审、放行、接收和启动依赖均按所需证据复核。没有证据或内容冲突时停止受影响的动作，保留旧记录，核实后再处理。旧试点的已确认记录可读，缺少绑定时新任务需重新验证。上述机制依赖本机可信写入者，不提供对抗同机任意改写的签名认证。正式凭据写入须有相应任务授权。

## 异常与恢复

已提交或已批准资产发生变化时，用 invalidate 提供 dispatch、revision、reason；失效版本重新验收。确认原执行停止并完成交接时，可按状态使用 withdraw，提供 dispatch、stopped=true、handover。对已预留交付而结果不明的任务，保留占用，先核实接收方。确需主仓收尾时，resolve 需要 dispatch、原 checkout、原 tree、stopped、handover、delivery、evidence；只有查证未送达，或已撤回并隔离结果后，才能关闭。这些操作都不会自动重派。

正式卡开始使用 Orca 字段后，旧版读卡器可能拒读。回退前分别核对当前入口、在途写入、项目卡当前版本与兼容读卡能力。保留当前卡及其并发变更；对不兼容卡使用匹配版本的处理程序，直至按正常归档流程完成交接。切换脚本版本本身不提供卡片降级。
