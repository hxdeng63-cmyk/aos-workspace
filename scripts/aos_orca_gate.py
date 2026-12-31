"""Opt-in Orca handoff protocol. No network, implicit send or native dependency chain."""
from hashlib import sha256
from pathlib import Path
import json
import os
import re

from aos_tasks import (checkout, head, snapshot, task_id, text, scope, sequence,
                       require, identity, SUBMITTED, REVIEWED)

EVENTS = {
    "claim": {"owner", "scope", "run", "dispatch", "budget", "reviewer", "recipient"},
    "unknown": {"dispatch"},
    "ack": {"dispatch", "owner", "checkout", "scope", "receipt"},
    "submit": {"dispatch", "revision", "evidence", "sha256"},
    "decision": {"dispatch", "revision", "head", "snapshot", "reviewer",
                 "review", "verdict", "checks"},
    "revise": {"dispatch"},
    "deliver": {"dispatch", "revision", "snapshot"},
    "confirm": {"dispatch", "receipt"},
    "resolve": {"dispatch", "checkout", "tree", "stopped", "handover", "delivery", "evidence"},
    "withdraw": {"dispatch", "stopped", "handover"},
    "invalidate": {"dispatch", "revision", "reason"},
}
HASH = re.compile(r"[a-f0-9]{64}")
COMMIT = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")


def tree_id(info):
    root = Path(info["workspace"]).resolve(strict=True)
    private = Path(identity.git(root, "rev-parse", "--absolute-git-dir").strip()).resolve(strict=True)
    # Paths alone are insufficient after a checkout was deleted and recreated.
    parts = []
    for p in (root, private):
        stat = p.stat()
        parts.extend((os.path.normcase(str(p)), str(stat.st_dev), str(stat.st_ino)))
    return sha256("\0".join(parts).encode()).hexdigest()


def valid_scope(paths):
    normalized = scope(paths)
    require(len(set(normalized)) == len(normalized), "修改范围重复")
    return normalized


def verify_checks(t, attempt):
    checks = sequence(attempt["checks"])
    require(len(checks) == len(t["acceptance"]), "验收证据不完整")
    for i, entry in enumerate(checks):
        require(isinstance(entry, dict) and set(entry) == {"criterion", "passed", "evidence"}
                and type(entry["criterion"]) is int and entry["criterion"] == i
                and type(entry["passed"]) is bool, "每个验收条件须按顺序提供一次明确结论")
        text(entry["evidence"], 200)
    require(attempt["verdict"] in {"pass", "reject"}
            and (attempt["verdict"] == "reject" or all(c["passed"] for c in checks)),
            "结论不明确或有验收条件未通过")
    require(task_id(attempt["reviewer"]).casefold() not in {x.casefold() for x in t["owners"]},
            "必须由未参与执行的独立审查者核验")
    text(attempt["review"])


def roles(owner, reviewer, recipient):
    people = (owner, reviewer, recipient)
    require(len({task_id(person).casefold() for person in people}) == 3,
            "执行、独审和接收身份须独立")


def check_record(info, task, event, kind, fields):
    """Compare the event with an independently produced local evidence record."""
    gate = task["orca"]
    run = task_id(gate["run"])
    dispatch = task_id(event["dispatch"])
    project = task_id(info["project"])
    path = f"06_LOGS/{project}/orca/{run}/{dispatch}/{kind}.json"
    source = identity.local_file(path)
    require(0 < source.stat().st_size <= 32768, "交接证据大小异常")
    proof = identity.read_json(path)
    expected = dict(task=event["id"], run=run, dispatch=dispatch, **fields)
    require(json.dumps(proof, sort_keys=True) == json.dumps(expected, sort_keys=True),
            "交接证据和当前派工、角色或实物不一致")


def version_fields(attempt):
    return {key: attempt[key] for key in ("revision", "head", "snapshot", "sha256")}


def check_review(info, task, event, attempt):
    fields = version_fields(attempt)
    for key in ("verdict", "checks", "reviewer", "review"):
        fields[key] = attempt[key]
    check_record(info, task, event, "review", fields)


def validate(tasks):
    dispatches, receipts = set(), set()

    def unique(collection, value):
        key = task_id(value).casefold()
        require(key not in collection, "派工或回执编号已使用")
        collection.add(key)

    for t in tasks.values():
        if "orca" not in t:
            continue
        g = t["orca"]
        require(isinstance(g, dict), "Orca 绑定格式错误")
        expected_keys = {"run", "tree", "budget", "attempts", "phase", "release"}
        if "recipient" in g:
            expected_keys.update(("auditor", "recipient"))
            roles(t["owner"], g["auditor"], g["recipient"])
        require(set(g) == expected_keys
                and t["level"] == "L3" and t["owners"] == [t["owner"]], "Orca 绑定不完整")
        task_id(g["run"])
        task_id(t["owner"])
        valid_scope(t["scope"])
        attempts = sequence(g["attempts"])
        require(HASH.fullmatch(g["tree"]) and type(g["budget"]) is int and
                1 <= g["budget"] <= 5 and len(attempts) <= g["budget"] + 1, "工作树或返工预算无效")
        phase = g["phase"]
        expected = {"claimed": "active", "unknown": "blocked", "acked": "active",
                    "submitted": "review", "rejected": "rework", "approved": "done",
                    "reserved": "done", "confirmed": "done", "withdrawn": "cancelled", "stale": "blocked"}
        require(phase in expected and (expected[phase] == t["state"] or
                phase == "confirmed" and t["state"] == "archived"), "任务和派工状态不一致")
        for index, a in enumerate(attempts):
            last = index == len(attempts) - 1
            require(isinstance(a, dict), "尝试记录无效")
            unique(dispatches, a["dispatch"])
            require(COMMIT.fullmatch(a["base"]), "认领版本无效")
            fields = {"base", "dispatch"}
            if not last or phase not in {"claimed", "unknown", "withdrawn"} or "receipt" in a:
                unique(receipts, a["receipt"])
                fields.add("receipt")
            closed = last and phase == "withdrawn"
            origin = (a["closed_from"] if closed else phase) if last else "rejected"
            if closed:
                fields |= {"handover", "closed_from"}
                text(a["handover"])
                require(origin in expected and origin not in {"confirmed", "withdrawn"}, "收尾来源不符")
                if "settlement" in a:
                    fields.add("settlement")
                    validate_settlement(a["settlement"], origin)
                else:
                    require(origin in {"claimed", "unknown", "acked", "rejected", "stale"},
                            "需先完成现场核查")
            if origin == "stale":
                fields.add("stale")
                text(a["stale"])
            if origin not in {"claimed", "unknown"}:
                require("receipt" in a, "缺少执行者回执")
            if origin in {"submitted", "rejected", "approved", "reserved", "confirmed", "stale"}:
                fields |= {"revision", "head", "snapshot"}
                if "recipient" in g:
                    fields.add("sha256")
                    require(HASH.fullmatch(a["sha256"]), "缺少实物摘要")
                    if "reviewer" in a:
                        require(a["reviewer"] == g["auditor"], "审查身份与认领不符")
                text(a["revision"], 160)
                require(COMMIT.fullmatch(a["head"]) and HASH.fullmatch(a["snapshot"]), "验收关联损坏")
                compare = last and not closed and origin != "stale"
                if compare:
                    require(all(a[k] == t[k] for k in ("revision", "head", "snapshot")), "提交关联损坏")
                if origin not in {"submitted", "stale"} or origin == "stale" and "verdict" in a:
                    fields |= {"review", "reviewer", "checks", "verdict"}
                    verify_checks(t, a)
                    require((a["verdict"] == "pass") == (origin != "rejected"), "审查结论与当前状态不符")
                    if compare:
                        require(all(a[k] == t[k] for k in REVIEWED), "审查关联损坏")
            require(set(a) == fields, "尝试记录含意外字段")
        if phase == "confirmed":
            unique(receipts, g["release"])
        else:
            require(g["release"] is None, "下游回执不匹配")


def can_start(tasks, task, info):
    for dep in task["depends"]:
        parent = tasks[dep]
        if "orca" in parent:
            gate = parent["orca"]
            require(gate["phase"] == "confirmed" and "recipient" in gate,
                    "下游尚无可核实的独立放行和接收回执")
            attempt = gate["attempts"][-1]
            event = dict(id=dep, dispatch=attempt["dispatch"])
            check_review(info, parent, event, attempt)
            check_record(info, parent, event, "receipt",
                         dict(version_fields(attempt), recipient=gate["recipient"], receipt=gate["release"]))


def check_binding(t, info):
    require(t["repo"] == info["repository"] and t["checkout"] == checkout(info)
            and t["orca"]["tree"] == tree_id(info), "工作树身份、仓库或分支已变化")


def current(t, info):
    check_binding(t, info)
    require(t["head"] == head(info) and t["snapshot"] == snapshot(info, t["scope"]),
            "版本过期，不能沿用原证据")


def before_publish(t, info):
    g = t["orca"]
    check_binding(t, info)
    if g["phase"] in {"approved", "reserved", "confirmed", "submitted"}:
        current(t, info)
    if g["phase"] in {"claimed", "acked"}:
        require(g["attempts"][-1]["base"] == head(info), "接单前提交已变化")


def stop_reason(g):
    attempts = g["attempts"]
    if len(attempts) >= 3:
        # An initial miss plus two failed corrections of that same example.
        for row in zip(*(a["checks"] for a in attempts[-3:])):
            if all(not c["passed"] for c in row):
                return "同一反例两次修复失败，停止该分支并建议新会话"
    if len(attempts) > g["budget"]:
        return "修复预算已耗尽，暂停该分支"
    return ""


def validate_settlement(record, phase):
    require(isinstance(record, dict) and set(record) == {"delivery", "evidence"},
            "交接核查不完整")
    text(record["evidence"])
    allowed = {"not_sent", "cancelled_and_contained"} if phase == "reserved" else {"not_sent"}
    require(record["delivery"] in allowed, "结果不明不得撤回或重派")


def withdraw(t, event):
    g = t["orca"]
    a = g["attempts"][-1]
    require(event["stopped"] is True and g["phase"] not in {"confirmed", "withdrawn"},
            "必须核实旧执行停止、未提交工作已交接")
    a.update(closed_from=g["phase"], handover=text(event["handover"]))
    for field in SUBMITTED | REVIEWED:
        t.pop(field, None)
    g["phase"], t["state"] = "withdrawn", "cancelled"


def advance(t, event, info):
    op = event["op"]
    require(op in EVENTS and set(event) == EVENTS[op] | {"op", "id", "next"},
            "受控任务须使用匹配的派工、复验或交付事件")
    dispatch = task_id(event["dispatch"])
    if op == "claim":
        require("orca" not in t and t["state"] == "planned" and t["level"] == "L3",
                "仅可认领全新 L3 任务")
        owner = task_id(event["owner"])
        roles(owner, event["reviewer"], event["recipient"])
        valid_scope(event["scope"])
        t.update(owner=owner, owners=[owner], scope=event["scope"], checkout=checkout(info),
                 state="active", orca=dict(run=task_id(event["run"]), tree=tree_id(info),
                 phase="claimed", attempts=[dict(dispatch=dispatch, base=head(info))],
                 budget=event["budget"], release=None,
                 auditor=event["reviewer"], recipient=event["recipient"]))
        return
    g = t["orca"]
    if op == "resolve":
        # Primary-only exceptional closure, never a delivery, resume or reassignment.
        a = g["attempts"][-1]
        require(info["primary"] and t["repo"] == info["repository"]
                and event["tree"] == g["tree"] and event["checkout"] == t["checkout"]
                and a["dispatch"] == dispatch, "请从所属主仓核对原工作树和本次派工")
        a["settlement"] = {k: event[k] for k in ("delivery", "evidence")}
        validate_settlement(a["settlement"], g["phase"])
        withdraw(t, event)
        return
    check_binding(t, info)
    phase = g["phase"]
    a = g["attempts"][-1]
    if op not in {"withdraw", "invalidate"}:
        require("recipient" in g, "旧试点缺少证据绑定，请先完成交接")
    if op == "revise":
        require(phase == "rejected", "未退回，不得重新派发")
        reason = stop_reason(g)
        require(not reason, reason)
        g["attempts"].append(dict(dispatch=dispatch, base=head(info)))
        g["phase"], t["state"] = "claimed", "active"
        for field in SUBMITTED | REVIEWED:
            del t[field]
        return
    require(dispatch == a["dispatch"], "回执不属于当前派工")
    if op == "unknown":
        require(phase == "claimed", "此状态不允许重复挂起")
        g["phase"], t["state"] = "unknown", "blocked"
    elif op == "ack":
        require(phase in {"claimed", "unknown"} and event["owner"] == t["owner"] and
                event["checkout"] == t["checkout"] and event["scope"] == t["scope"]
                and a["base"] == head(info), "任务、工作树、执行者或范围不一致")
        check_record(info, t, event, "ack", {k: event[k] for k in
                                            ("owner", "checkout", "scope", "receipt")})
        a["receipt"] = task_id(event["receipt"])
        g["phase"], t["state"] = "acked", "active"
    elif op == "submit":
        require(phase == "acked", "必须先核实执行者接单")
        require(HASH.fullmatch(event["sha256"]), "必须登记实物 SHA-256")
        a.update(revision=text(event["revision"], 160), head=head(info),
                 snapshot=snapshot(info, t["scope"]), sha256=event["sha256"])
        t.update({k:a[k] for k in ("revision","head","snapshot")})
        t.update(evidence=text(event["evidence"]), state="review")
        g["phase"] = "submitted"
    elif op == "decision":
        require(phase == "submitted" and all(event[k] == a[k] for k in ("revision","head","snapshot")),
                "审查未绑定到本次提交")
        current(t, info)
        a.update({k:event[k] for k in ("review","reviewer","checks","verdict")})
        verify_checks(t, a)
        require(a["reviewer"] == g["auditor"], "独审者与认领记录不符")
        check_review(info, t, event, a)
        t.update({k:a[k] for k in REVIEWED})
        g["phase"], t["state"] = ("approved","done") if a["verdict"] == "pass" else ("rejected","rework")
    elif op == "deliver":
        require(phase == "approved" and event["revision"] == a["revision"] and
                event["snapshot"] == a["snapshot"], "必须先独立验收同一版本，禁止重复放行")
        current(t, info)
        check_review(info, t, event, a)
        g["phase"] = "reserved"
    elif op == "confirm":
        require(phase == "reserved", "须先核对放行记录")
        current(t, info)
        check_review(info, t, event, a)
        check_record(info, t, event, "receipt",
                     dict(version_fields(a), recipient=g["recipient"], receipt=task_id(event["receipt"])))
        g.update(phase="confirmed", release=event["receipt"])
    elif op == "invalidate":
        require(phase in {"submitted","approved"} and event["revision"] == a["revision"]
                and (head(info) != a["head"] or snapshot(info,t["scope"]) != a["snapshot"]),
                "只可使已变化且未派发的版本失效")
        # Preserve any existing report. Do not invent an independent business rejection.
        g["phase"], t["state"] = "stale", "blocked"
        a["stale"] = text(event["reason"])
        for field in SUBMITTED | REVIEWED:
            t.pop(field,None)
    elif op == "withdraw":
        require(phase in {"claimed","unknown","acked","stale","rejected"},
                "先核实原执行停止并完成交接")
        withdraw(t, event)
