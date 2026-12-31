"""Read-only validation of explicit, locally owned Orca Bot requests (not Worker Dispatches)."""
import json
import re

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
ENVELOPE = re.compile(
    r"──── From: ORCA_SESSION_ID:(?P<display>[\w-]+) \(orca_session_id:(?P<chat>[\w-]+)\) \(status\) ────\n"
    r"Subject: Re: [^\n]+\n(?P<body>.+?)\n\[Payload: (?P<payload>[^\n]+)\]\n"
    r"\[This answers your request, so don't acknowledge it; reply to (?P<receipt>msg_[A-Za-z0-9_-]+)"
    r" only if it asks you something\]\n─+"
    r"(?:\n\n\[Agent mail\. [^\n\]]+\])?", re.S)


def bot_answer(payload, request):
    if not isinstance(payload, dict) or payload.get("requestId") != request:
        return False
    marker = payload.get("botAnswer")
    return marker is True or (isinstance(marker, dict) and marker.get("answers") == "your question"
                              and isinstance(marker.get("from"), str) and bool(marker["from"].strip()))


def native_answer(transcript, *, sender, request, receipt):
    """Read a single inbound Orca status envelope from the recipient's chat transcript."""
    checked(request)
    checked(receipt)
    if (not isinstance(sender, str) or not UUID.fullmatch(sender) or not isinstance(transcript, dict)
            or transcript.get("kind") != "chat" or transcript.get("source") != "chat"
            or not isinstance(transcript.get("entries"), list)):
        raise ValueError("Invalid native chat transcript or sender UUID")
    if transcript.get("limited"):
        raise ValueError("Incomplete native chat transcript")
    matches = []
    for entry in transcript["entries"]:
        if not isinstance(entry, dict) or entry.get("kind") != "message" or entry.get("role") != "user":
            continue
        text = entry.get("text")
        match = ENVELOPE.fullmatch(text.replace("\r\n", "\n")) if isinstance(text, str) else None
        if not match or match["receipt"] != receipt:
            continue
        if match["chat"].lower() != sender.lower() or match["display"].lower() != sender.lower():
            raise ValueError("Conflicting receipt sender")
        body = match["body"].strip()
        if (not body or any(line.startswith(("[Payload:", "[This answers", "──── From:"))
                            for line in body.splitlines()) or not bot_answer(json.loads(match["payload"]), request)):
            raise ValueError("Invalid receipt body or request")
        matches.append(body)
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous native receipt")
    return matches[0]


def checked(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("Missing or invalid Orca identifier")
    return value


def answer(messages, bot_chats, *, request, chat, excluded):
    """bot_chats must come from the expected bot's own 'bot chats --bot ID'."""
    checked(request)
    checked(chat)
    rows = [row for row in bot_chats if row["id"] == chat]
    if (chat in excluded or len(rows) != 1 or rows[0].get("home") is not False
            or rows[0].get("closed") is not False):
        raise ValueError("Expected a new, open, non-home conversation on the assigned bot")
    replies = [m for m in messages if isinstance(m, dict) and m.get("type", "status") == "status"
               and m.get("from") == "orca_session_id:" + chat and bot_answer(m.get("payload"), request)]
    if len(replies) != 1:
        raise ValueError("Missing or ambiguous answer; inspect this request, never resend")
    msg = replies[0]
    if not isinstance(msg.get("body"), str) or not msg["body"].strip():
        raise ValueError("Empty answer")
    return checked(msg["id"]), msg["body"].strip()


def chinese_ack(body, *, task_id, dispatch, owner, run, checkout, scope, repo, base):
    """Recognize the two observed read-only acceptance forms and their optional audit details."""
    esc = re.escape
    selection = r"验收标准已核对：1\. 勾选 \[[0-9, ]+\] 时精确导出对应 ID：\[[0-9, ]+\]；2\. 未选时保持完整筛选集，有序导出 [0-9.]+（当前页仅 [0-9]+ 条）。"
    revision = (r"已知 v1 失败原因：v1（SHA256：[0-9a-f]{64}）审核被拒收，Criterion 0 通过"
                r"（勾选导出 [0-9]+ 条，精确 ID \[[0-9, ]+\]），Criterion 1 失败（未选时错误使用当前页，"
                r"仅导出 [0-9]+ 条，位置 [0-9]+ 为 end 而非 [0-9]+；需修复为导出完整筛选集有序 [0-9.]+）。")
    pattern = (rf"已只读确认接单(?: {esc(dispatch)})?。身份：[\w/ -]+，Bot UUID：{esc(owner)}。"
               rf"任务编号：{esc(task_id)}。(?:新)?派工编号：{esc(dispatch)}。Run 标签：{esc(run)}。"
               rf"合成仓库：{esc(repo)}。合成 checkout：{esc(checkout)}。"
               rf"(?:基准提交 base：{esc(base)}。)?唯一允许范围（scope）：{esc(' | '.join(scope))}。"
               rf"(?:{selection}|{revision})?(?:当前阶段未运行 write-v[12]，未修改或写入任何文件。)?")
    return re.fullmatch(pattern, body) is not None


def acknowledge(task_id, task, *, run, bot, receipt, body):
    """Only the exact echo from the assigned new chat can acknowledge this attempt."""
    gate = task["orca"]
    dispatch = gate["attempts"][-1]["dispatch"]
    if gate["run"] != checked(run) or gate["phase"] not in {"claimed", "unknown"} or task["owner"] != checked(bot):
        raise ValueError("Wrong run, bot or phase")
    expected = f"ACK {checked(task_id)} {checked(dispatch)} {task['checkout']} " + " | ".join(task["scope"])
    first, _, result = body.partition("\n")
    if first.rstrip("\r") != expected and not chinese_ack(
            body, task_id=task_id, dispatch=dispatch, owner=bot, run=run,
            checkout=task["checkout"], scope=task["scope"],
            repo=task.get("repo", ""), base=gate["attempts"][-1].get("base", "")):
        raise ValueError("Worker did not acknowledge the exact task, attempt, checkout and scope")
    return dict(dispatch=dispatch, owner=bot, checkout=task["checkout"],
                scope=task["scope"], receipt=checked(receipt)), result.strip()
