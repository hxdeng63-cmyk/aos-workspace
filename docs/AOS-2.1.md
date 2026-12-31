# AOS 2.1 升级与验证

从 2.0 升级只需更新框架文件。保留八个数据目录、原有项目卡、本机映射和启动许可。首次读取旧项目卡时任务清单为空，只有获授权的第一次任务写入才增加托管区。没有批量迁移、后台调度或新数据库。

## 02 和 03 的功能去了哪里

| 需求 | 2.1 的做法 | 适用边界 |
|---|---|---|
| 02 隔离试验 | [experiment](../.dsh/skills/experiment/SKILL.md) 用最小合成输入验证假设，可再生产物放入已有缓存目录 | Git 工作树只能隔离代码。需要控制进程、凭据或网络时另查宿主能力。 |
| 03 工具复用 | [code-quality](../.dsh/skills/code-quality/SKILL.md) 先查现有实现与平台能力。自研脚本沿用 `scripts/`，技能维护在 `.dsh/skills/` | 外部插件和个人设置留在用户环境，升级不安装依赖。 |
| 多 Agent 交接 | [task-lifecycle](../.dsh/skills/task-lifecycle/SKILL.md) 规定任务依赖、写入范围、接手和验收。已授权任务复用同一项目卡 | 不同步聊天、不自动派单、不授予新权限。 |

## 升级后先核对

在主 AOS 根目录执行。Python 3.10+ 可运行以下检查，含本机工作树的核对还需 Git。Windows 本机 Orca 检查使用当前安装的 CLI。

```sh
python -B -X utf8 scripts/aos_audit.py --json
python -I -S -B -X utf8 scripts/aos_doctor.py --all --json
python -B -X utf8 scripts/check_placement.py
```

- [框架审计](../scripts/aos_audit.py) 核对技能登记与源文件是否匹配，检查核心 Markdown 的本地相对链接。外部 URL、文档锚点和私有资料不在核查范围。
- [本机诊断](../scripts/aos_doctor.py) 把通过、提醒、失败和未执行拆开报告。`ok=true` 表示没有失败项，仍应查看 `WARN` 和 `SKIP`。不加 `--all` 时不查全部工作树和 Orca。新克隆可先验框架，业务项目与私有配置需从可信来源另行恢复。
- [落位检查](../scripts/check_placement.py) 默认检查现有项目和顶层。指定 `--project <目录名>` 时只检查该项目。不存在或越界会报错，检查项目数为零不能证明业务项目合规。
- 完整仓库含 11 项技能，其中 `dual-machine` 和 `exa-search` 可选。可选项缺失进入 `optional_missing`，不提供无效路径。必需资源缺失或损坏会阻止就绪。`orca_setup.py` 输出 `DEGRADED` 时非零退出。客户端读取仍需在对应客户端验证。

### 现有 Orca 工作是否受影响

本机正式新项目按 [project-init](../.dsh/skills/project-init/SKILL.md) 自动接入。升级和只读检查保留原有设置，不创建工作树，也不启动或重启助手。启动许可为登记仓库的非空子集。`CHECK EXCLUDED` 表示未获许可，单独指定该仓会失败。批准清单含未知或重复标识时停止检查，不能据此自动补授权。

用户另行批准创建和启动后，遵循[工作区协议](../.dsh/workspace-entry.md)。两步启动器在创建及启动前重查授权，不能将授权文件和 Orca 外部调用锁成一个原子操作。避免在启动过程中同步编辑授权。回执不明时先核实现场，禁止盲重试。Orca 自带的等待选项只控制顺序。

## 任务接力示例

在**目标业务仓库或其工作树**运行主 AOS 脚本。以下为 PowerShell 示例，路径替换为本机可信入口的绝对路径。AOS 自身没有业务卡。只读时到 `list` 或 `show` 为止。

```powershell
$taskTool = 'D:\example\aos\scripts\aos_tasks.py'
python -I -S -B -X utf8 $taskTool list
python -I -S -B -X utf8 $taskTool show export-1
```

`list` 返回版本和任务摘要，`show` 需指定实际存在的 ID。获授权主协调者使用 `apply --coordinator --expected <刚核对的版本> --reason <变更依据>`，从标准输入提供一个 UTF-8 JSON 对象。每次成功后使用新版本。下面四行各代表一次调用的输入，按真实执行阶段分别提交。证据应来自实际测试和独立复核。

```jsonl
{"op":"create","id":"export-1","level":"L3","goal":"导出勾选项","acceptance":["选中三条只导出对应的三个 ID","未勾选沿用原行为"],"depends":[],"next":"分配导出模块"}
{"op":"start","id":"export-1","owner":"developer-a","scope":["src/export","tests/export"],"next":"核对修复前后的输出"}
{"op":"submit","id":"export-1","revision":"attempt-1","evidence":"两组输入均逐行对照通过","next":"等待独立复核"}
{"op":"accept","id":"export-1","reviewer":"reviewer-b","revision":"attempt-1","review":"复测选中和无勾选两组数据，内容符合预期","next":"已验收，可启动依赖任务"}
```

| 操作 | 结果与检查 |
|---|---|
| `create` | `planned`。只记录 L2 或 L3。依赖必须在同一项目中存在，不得成环。 |
| `start` | `active`。依赖均需已验收。`scope` 用仓库内相对路径和正斜杠，禁止通配符、路径越界和交叉占用。 |
| `wait`、`block` | 从执行中进入 `waiting`、`blocked`。用 `next` 写明缺少哪项决定、证据或回执。原负责人按原范围 `start` 恢复。 |
| `pause`、`cancel` | 暂停或取消时释放范围。暂停后可以更换负责人、工作树和范围。不会替执行者停止进程或搬运代码。 |
| `submit` | `review`。要求该仓已有提交。记录 Git HEAD、任务范围内暂存区与工作文件摘要，以及实际证据。 |
| `reject`、`accept` | 都需相同的 `revision`、`reviewer` 和 `review`。拒绝后进入 `rework`，再 `start` 修复。通过后进入 `done`。L3 历任执行者均不得自审。 |
| `archive` | `archived`。输入 `history` 必须指向已存在且非空的 `06_LOGS/{project}/memory_history.md`。先核实本条历史已追加，工具只标记归档。 |
| `recover` | 原工作树失联时，获授权协调者先核实旧执行已停止、未提交成果已妥善处理。在所属主仓传入原 `checkout` 和核实依据 `evidence`，将占用转为 `paused`。 |

所有操作都需要 `op`、`id` 和 `next`。写入用[版本与独占锁](../scripts/aos_memory.py)保护同一份项目卡。不同仓库可共用同一项目卡，变更只能从任务所属仓库发起。未确认的操作保持占用，不能仅因超时就改派。

## 失败、容量与回退

- 写入失败先重读。卡版本变化、未就绪、损坏的任务块、锁占用、超过 32 KB 均会阻止更新。不要删除别人的锁。读不到可靠状态时，保留现场并在对话里交接。
- 验收前确保代码已停止变化。范围检查只覆盖 Git 跟踪文件、暂存区和未被忽略的新文件。忽略文件、外部服务和实际测试结果需另行核对。脚本不能证明执行者的真实身份，也不能阻止编辑器直接修改文件。
- 通用整卡更新保留任务区。接近上限时先保存历史，确认无未解除依赖后，才可剪切已归档或已取消的任务并在卡上保留历史路径。未验收的任务不得按已完成处理。
- 需要回退框架时，先暂停新的任务写入并备份当前卡。按同一版本恢复规则、技能、清单及脚本，保留本机授权和业务目录。旧版工具无法识别托管区，切回前保持项目卡只读，避免旧摘要覆盖新记录。
- 回归测试在仓库根运行 `python -B -X utf8 -m unittest discover -s scripts/tests`。它会创建可清理的隔离测试数据。明确只读时不运行此命令。
