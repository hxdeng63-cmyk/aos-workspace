#!/usr/bin/env python3
"""Coordinate work in the current project's versioned Markdown card. Never launches agents."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import aos_context
import aos_memory as memory
import resolve_project as identity
from resolve_project import require

BEGIN = "<!-- aos-tasks:v1 -->"
END = "<!-- /aos-tasks -->"
MARKER = re.compile(r"<!--\s*/?aos-tasks\b", re.I)
FENCE = chr(96) * 3
STATES = {"planned", "active", "blocked", "waiting", "paused", "review", "rework",
          "done", "cancelled", "archived"}
HELD = {"active", "blocked", "waiting", "review", "rework"}
FINISHED = {"done", "archived"}
BASE_FIELDS = {"state", "repo", "goal", "level", "acceptance", "depends", "next", "updated"}
WORK_FIELDS = {"owner", "owners", "scope", "checkout"}
SUBMITTED = {"revision", "head", "snapshot", "evidence"}
REVIEWED = {"review", "reviewer"}


def distinct(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "JSON 有重复键")
    return obj


def text(value, size=400):
    require(isinstance(value, str) and 0 < len(value) <= size and value.strip() == value
            and all(ch.isprintable() for ch in value) and "\ufffd" not in value
            and "<!--" not in value and FENCE not in value, "需要非空、单行、长度合规的文本")
    return value


def task_id(value):
    require(identity.NAME.fullmatch(text(value, 64)), "任务 ID 仅可使用字母、数字、下划线和连字符")
    return value


def sequence(value, empty=False):
    require(isinstance(value, list) and (empty or value) and len(value) <= 32, "列表为空或过长")
    return value


def scope(paths):
    result = []
    for name in sequence(paths):
        parts = text(name, 240).split("/")
        require(not any(c in name for c in '\\:*?"<>|') and
                all(p and p == p.strip() and not p.endswith(".") and p.casefold() != ".git"
                    for p in parts), "范围只能是仓库内具体的相对路径，用 / 分隔，不含 .. 或通配符")
        result.append(name.casefold() + "/")
    return result


def overlap(left, right):
    return any(a.startswith(b) or b.startswith(a) for a in left for b in right)


def validate(tasks):
    require(isinstance(tasks, dict), "任务区格式错误")
    require(len({k.casefold() for k in tasks}) == len(tasks), "任务 ID 大小写冲突")
    reserved = {}
    for key, t in tasks.items():
        task_id(key)
        require(isinstance(t, dict) and t.get("state") in STATES and t.get("level") in {"L2", "L3"},
                "未知任务状态或级别")
        state = t["state"]
        fields = BASE_FIELDS.copy()
        if state in HELD | FINISHED | {"paused"} or (state == "cancelled" and "owners" in t):
            fields |= WORK_FIELDS
        if state in {"review", "rework"} | FINISHED:
            fields |= SUBMITTED
        if state in FINISHED | {"rework"}:
            fields |= REVIEWED
        if state == "archived":
            fields.add("history")
        if "owner" in fields and "recovery" in t:
            text(t["recovery"])
            fields.add("recovery")
        if "orca" in t:
            fields.add("orca")
        require(set(t) == fields, "任务字段与当前状态不符")
        task_id(t["repo"])
        text(t["goal"])
        text(t["updated"])
        text(t["next"])
        for criterion in sequence(t["acceptance"]):
            text(criterion)
        deps = sequence(t["depends"], empty=True)
        require(len(set(deps)) == len(deps) and all(task_id(d) in tasks for d in deps), "依赖缺失或重复")
        if "owner" in fields:
            text(t["owner"], 80)
            authors = {text(a, 80).casefold() for a in sequence(t["owners"])}
            require(t["owner"] in t["owners"] and len(authors) == len(t["owners"]), "执行者记录有误")
            text(t["checkout"], 500)
            paths = scope(t["scope"])
            require(all(tasks[d]["state"] in FINISHED for d in deps), "前置任务尚未验收")
            if state in HELD or (state == "done" and "orca" in t
                                 and t["orca"]["phase"] != "confirmed"):
                others = reserved.setdefault(t["repo"].casefold(), [])
                require(not overlap(paths, others), "该仓库有重叠的任务范围，先协调或暂停原任务")
                others.extend(paths)
        if state in {"review", "rework"} | FINISHED:
            text(t["revision"], 160)
            text(t["evidence"])
            require(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", t["head"])
                    and re.fullmatch(r"[0-9a-f]{64}", t["snapshot"]), "验收版本损坏")
        if state in FINISHED | {"rework"}:
            text(t["review"])
            text(t["reviewer"], 80)
            require(t["level"] != "L3" or t["reviewer"].casefold() not in authors,
                    "重大任务必须独立验收")
        if state == "archived":
            text(t["history"])
    if any("orca" in item for item in tasks.values()):
        import aos_orca_gate as gate
        gate.validate(tasks)
    # A cycle can also arrive through an externally edited Markdown card.
    pending = set(tasks)
    while pending:
        roots = {k for k in pending if not pending.intersection(tasks[k]["depends"])}
        require(roots, "任务依赖成环")
        pending -= roots


def parse_card(raw):
    body = raw.decode("utf-8-sig")
    require("\0" not in body and "\ufffd" not in body, "项目卡编码异常")
    markers = MARKER.findall(body)
    if not markers:
        return body, {}, ""
    require(len(markers) == 2 and body.count(BEGIN) == body.count(END) == 1,
            "任务区标记缺失、重复或未知版本")
    before, _, rest = body.partition(BEGIN)
    block, marker, after = rest.partition(END)
    lines = block.strip().splitlines()
    require(marker and (not before or before.endswith("\n")) and (not after or after.startswith(("\n", "\r\n")))
            and len(lines) >= 3 and lines[0] == FENCE + "json" and lines[-1] == FENCE, "任务区边界异常")
    tasks = json.loads("\n".join(lines[1:-1]), object_pairs_hook=distinct)
    validate(tasks)
    return before, tasks, after


def render(before, tasks, after):
    validate(tasks)
    payload = json.dumps(tasks, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    # Keep all unrelated Markdown outside the managed block.
    prefix = before if before.endswith("\n") else before + "\n\n"
    blob = (prefix + BEGIN + "\n" + FENCE + "json\n" + payload + "\n" + FENCE + "\n" + END + after).encode("utf-8")
    require(parse_card(blob)[1] == tasks, "任务区往返核对失败")
    return blob


def check_card_edit(current, proposed):
    """Allow normal prose updates and trimming of archived, unreferenced tasks only."""
    old = parse_card(current)[1]
    new = parse_card(proposed)[1]
    require(all(old.get(key) == task for key, task in new.items()),
            "请通过任务工具创建或更新任务")
    for key in old.keys() - new.keys():
        task = old[key]
        project = aos_context.bound_workspace()[0]["project"]
        history = f"06_LOGS/{project}/memory_history.md"
        require(task["state"] in {"archived", "cancelled"} and history in proposed.decode("utf-8-sig")
                and identity.local_file(history).stat().st_size,
                "整卡更新须保留未归档任务和历史指针")


def checkout(info):
    root = Path(info["workspace"])
    private = Path(identity.git(root, "rev-parse", "--absolute-git-dir").strip()).name
    try:
        ref = identity.git(root, "symbolic-ref", "HEAD").strip()
    except identity.CheckError:
        # For a detached checkout HEAD must resolve to an actual commit.
        head(info)
        ref = "DETACHED"
    return ("primary" if info["primary"] else "linked/" + private) + "@" + ref


def head(info):
    return identity.git(Path(info["workspace"]), "rev-parse", "--verify", "HEAD").strip()


def snapshot(info, paths):
    """Bind the review to this scope's index and non-ignored working files."""
    root = Path(info["workspace"])
    specs = [":(literal,icase)" + p for p in paths]
    index = identity.git(root, "ls-files", "-z", "--stage", "--", *specs)
    files = identity.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *specs)
    digest = hashlib.sha256(index.encode("utf-8") + b"\0")
    for name in sorted(set(files.split("\0")) - {""}):
        path = root / name
        require(path.is_relative_to(root) and ".." not in path.parts and path.resolve() == path,
                "范围内有重定向，不能核对版本")
        digest.update(name.encode("utf-8") + b"\0")
        if not os.path.lexists(path):
            digest.update(b"deleted\0")
            continue
        require(path.is_file() and path.stat().st_nlink == 1, "范围内存在子仓库或特殊文件，需单独核对")
        sha = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                sha.update(chunk)
        digest.update(str(path.stat().st_mode).encode() + b"\0" + sha.digest())
    return digest.hexdigest()


def transition(tasks, event, info):
    require(isinstance(event, dict), "需要一个 JSON 对象")
    key = task_id(event["id"])
    op = event["op"]
    fields = {"create": {"goal", "level", "acceptance", "depends"}, "start": {"owner", "scope"},
              "submit": {"revision", "evidence"}, "accept": {"reviewer", "revision", "review"},
              "reject": {"reviewer", "revision", "review"}, "block": set(), "wait": set(),
              "pause": set(), "cancel": set(), "archive": {"history"},
              "recover": {"checkout", "evidence"}}
    if op != "create":
        item = tasks[key]
        require(item["repo"] == info["repository"], "请回到任务所属仓库操作")
        if op in {"start", "claim"} and any("orca" in tasks[d] for d in item["depends"]):
            import aos_orca_gate as gate
            gate.can_start(tasks, item, info)
        if op == "claim" or ("orca" in item and op != "archive"):
            import aos_orca_gate as gate
            gate.advance(item, event, info)
            item.update(next=text(event["next"]), updated=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
            validate(tasks)
            return key
    require(op in fields and set(event) == fields[op] | {"op", "id", "next"}, "操作或字段不符，见任务技能")
    if op == "create":
        require(not any(k.casefold() == key.casefold() for k in tasks), "任务 ID 已使用")
        tasks[key] = {field: event[field] for field in fields[op]}
        t = tasks[key]
        t.update(state="planned", repo=info["repository"])
    else:
        t = tasks[key]
        require(t["repo"] == info["repository"], "请回到任务所属仓库操作")
        state = t["state"]
        if state in HELD and op != "recover":
            require(t["checkout"] == checkout(info), "工作树或分支已变化，停止推进")
        if op == "recover":
            require(state in HELD and info["primary"] and event["checkout"] == t["checkout"]
                    and checkout(info) != t["checkout"], "仅可从所属主仓核实后恢复失联的工作树任务")
            t.update(state="paused", recovery=text(event["evidence"]))
        elif op == "start":
            require(state in {"planned", "paused", "blocked", "waiting", "rework"}, "不能重复认领或跳步")
            if state in HELD:
                require(t["owner"] == event["owner"] and t["scope"] == event["scope"],
                        "变更负责人或范围前须核实原工作已停并暂停任务")
            owner = text(event["owner"], 80)
            authors = t.setdefault("owners", [])
            if owner not in authors:
                authors.append(owner)
            t.update(state="active", owner=owner, scope=event["scope"], checkout=checkout(info))
        elif op in {"wait", "block", "pause", "cancel"}:
            require(state in HELD | {"planned", "paused"} and
                    (op == "cancel" or (op == "pause" and state in HELD) or state == "active"),
                    "当前状态无法执行该操作")
            t["state"] = {"wait": "waiting", "block": "blocked", "pause": "paused", "cancel": "cancelled"}[op]
        elif op == "submit":
            require(state == "active", "仅执行中的任务可以提交验收")
            t.update(state="review", revision=text(event["revision"], 160),
                     evidence=text(event["evidence"]), head=head(info), snapshot=snapshot(info, t["scope"]))
        elif op in {"accept", "reject"}:
            require(state == "review" and t["revision"] == event["revision"], "未进入验收或验证版本不符")
            reviewer = text(event["reviewer"], 80)
            if op == "accept":
                require(head(info) == t["head"] and snapshot(info, t["scope"]) == t["snapshot"],
                        "提交或范围内文件已改变，原验收失效，需重新提交验收")
            t.update(state="done" if op == "accept" else "rework", reviewer=reviewer,
                     review=text(event["review"]))
        else:
            require(state == "done", "仅已验收的任务可以归档")
            history = "06_LOGS/" + info["project"] + "/memory_history.md"
            require(event["history"] == history and identity.local_file(history).stat().st_size,
                    "请先在本项目的历史文件中归档并核实")
            t.update(state="archived", history=text(event["history"]))
        if t["state"] in {"active", "paused", "cancelled"}:
            for field in SUBMITTED | REVIEWED:
                t.pop(field, None)
    t.update(next=text(event["next"]), updated=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
    validate(tasks)
    return key


def main():
    parser = argparse.ArgumentParser(description="本项目任务接力，默认不写入、不启动 Agent", allow_abbrev=False)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    cmds.add_parser("list", help="本项目的任务 ID、状态与卡版本")
    cmds.add_parser("show", help="读取指定任务，仅用于本机交接").add_argument("id")
    apply = cmds.add_parser("apply", allow_abbrev=False, help="协调者从标准输入读取单个 UTF-8 JSON 操作")
    apply.add_argument("--coordinator", action="store_true", required=True)
    apply.add_argument("--expected", required=True)
    apply.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        info = aos_context.context()
        require(info["matched"] and info["ready"] and info["rules_and_memory"].get("protocol"),
                "项目上下文未就绪，不读取任务")
        path = memory.card()
        require(str(path) == info["rules_and_memory"].get("project_memory"), "项目卡指针已变化")
        raw = path.read_bytes()
        token = memory.version(path, raw)
        before, tasks, after = parse_card(raw)
        allowed = {r["id"] for r in identity.repositories().values() if r["project"] == info["project"]}
        require(all(t["repo"] in allowed for t in tasks.values()), "任务区含未登记或不属于本项目的仓库")
        result = {"version": token}
        if args.cmd == "list":
            result["tasks"] = [{"id": k, "repo": t["repo"], "state": t["state"],
                                **({"phase": t["orca"]["phase"]} if "orca" in t else {})}
                               for k, t in tasks.items()]
        elif args.cmd == "show":
            result["task"] = tasks[task_id(args.id)]
        else:
            require(args.expected == token, "项目卡版本已变化，先重读并核实")
            text(args.reason, 200)
            data = sys.stdin.buffer.read(memory.LIMIT + 1)
            require(len(data) <= memory.LIMIT, "操作过大")
            event = json.loads(data.decode("utf-8-sig"), object_pairs_hook=distinct)
            key = transition(tasks, event, info)
            body = render(before, tasks, after)
            require(aos_context.context() == info, "工作区或上下文已变化，先重读并核实")
            task = tasks[key]
            if task["state"] in HELD or event["op"] == "accept":
                require(checkout(info) == task["checkout"], "写入前工作树或分支已变化")
            if event["op"] in {"accept", "submit"}:
                require(head(info) == task["head"], "写入前提交已变化")
            if "orca" in task and event["op"] not in {"archive", "resolve"}:
                import aos_orca_gate as gate
                gate.before_publish(task, info)
            result.update(version=memory.publish(path, token, body, args.reason, task_update=True),
                          id=key, state=tasks[key]["state"])
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (*identity.ERRORS, KeyError, TypeError, IndexError) as exc:
        print("STOP", str(exc) if isinstance(exc, identity.CheckError) else "任务输入、任务区或本机资源无效",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
