#!/usr/bin/env python3
"""Create one local Orca checkout, verify it, then issue at most one launch."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_orca_integration as health
import resolve_project as identity
from resolve_project import CheckError, require


PRIMARY = identity.ROOT
ORCA = Path.home() / "AppData/Local/Programs/orca/resources/bin/orca.exe"


def approved_mapping(*, report_excluded=False):
    """Keep local launch approvals separate from repository discovery."""
    policy = identity.read_json(".dsh/orca-launch.local.json")
    require(isinstance(policy, dict) and set(policy) == {"primary", "approved"}
            and isinstance(policy["primary"], str) and Path(policy["primary"]) == PRIMARY
            and PRIMARY == identity.ROOT and PRIMARY.resolve(strict=True) == PRIMARY,
            "未核实本机主 AOS 路径或启动许可")
    approved = policy["approved"]
    require(isinstance(approved, list) and approved
            and all(isinstance(name, str) and identity.NAME.fullmatch(name) for name in approved)
            and len(approved) == len(set(approved)), "启动许可清单无效")
    mapping = identity.repositories()
    allowed = set(approved)
    require(allowed <= {row["id"] for row in mapping.values()}, "启动许可中存在未登记的仓库")
    if report_excluded:
        for row in mapping.values():
            if row["id"] not in allowed:
                print("CHECK EXCLUDED", row["id"], "已登记，未获启动许可")
    return {path: row for path, row in mapping.items() if row["id"] in allowed}


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith(("ORCA_", "GIT_", "PYTHON", "NODE_", "ELECTRON_"))}


def decode(text):
    def distinct(items):
        obj = dict(items)
        require(len(obj) == len(items), "返回的 JSON 有重复键")
        return obj

    result = json.loads(text, object_pairs_hook=distinct)
    require(isinstance(result, dict), "返回的 JSON 结构异常")
    return result


def orca(*args):
    """Never invoke a shell, trust a caller-selected host, or replay a request."""
    require(ORCA.is_file() and ORCA.resolve(strict=True) == ORCA, "本机 Orca CLI 路径异常")
    label = " ".join(args[:2])
    try:
        proc = subprocess.run([str(ORCA), *args, "--environment", "local", "--json"],
                              cwd=PRIMARY, env=clean_env(), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=180)
        data = decode(proc.stdout.decode("utf-8-sig"))
        require(proc.returncode == 0 and data.get("ok") is True
                and isinstance(data.get("result"), dict), f"Orca {label} 未确认成功")
        return data["result"]
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise CheckError(f"Orca {label} 超时、异常或回执不可读") from exc


def run_primary(script, main, workspace):
    path = identity.local_file("scripts/" + script)
    env = clean_env()
    env.update(ORCA_ROOT_PATH=str(main), ORCA_WORKTREE_PATH=str(workspace))
    proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(path)],
                          cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=60)
    require(proc.returncode == 0, f"{script} 未通过，退出码 {proc.returncode}")
    return proc.stdout.decode("utf-8-sig").strip()


def ready(main, workspace, row):
    data = decode(run_primary("aos_context.py", main, workspace))
    require(data.get("matched") is True and data.get("ready") is True
            and data.get("warnings") == []
            and data.get("primary") is (workspace == main)
            and data.get("repository") == row["id"] and data.get("project") == row["project"]
            and isinstance(data.get("workspace"), str) and Path(data["workspace"]) == workspace,
            "AOS 上下文未就绪或身份不一致")
    status = health.check({"project": row["project"]})
    require(status["ok"] and status["skills"], "规则、记忆或技能文件不可用")
    files = {key: str(PRIMARY / item["path"]) for key, item in status["files"].items()}
    skills = {key: str(PRIMARY / item["path"]) for key, item in status["skills"].items()}
    require(data.get("rules_and_memory") == files and data.get("skills") == skills
            and data.get("optional_missing") == status["optional_missing"],
            "规则、记忆或技能指针不完整或不匹配")
    return status["optional_missing"]


def find_repos(selected):
    mapping = approved_mapping(report_excluded=selected is None)
    identity.local_file("scripts/orca_setup.py")
    require(selected is None or any(row["id"] == selected for row in mapping.values()), "仓库未获批准")
    repos = orca("repo", "list").get("repos")
    require(isinstance(repos, list) and all(isinstance(r, dict) for r in repos),
            "无法确认 Orca 仓库清单")
    for main, row in mapping.items():
        if selected is not None and row["id"] != selected:
            continue
        matches = [r for r in repos if isinstance(r.get("path"), str) and Path(r["path"]) == main]
        require(len(matches) == 1 and matches[0].get("kind") == "git",
                f'{row["id"]} 在 Orca 中没有唯一的本地主仓库')
        repo_id = matches[0].get("id")
        require(isinstance(repo_id, str) and str(UUID(repo_id)) == repo_id
                and sum(r.get("id") == repo_id for r in repos) == 1, "Orca 仓库 ID 无效或重复")
        meta = orca("worktree", "show", "--worktree", f"path:{main}").get("worktree")
        check_tree(meta, repo_id, primary=True)
        require(Path(meta["path"]) == main and identity.resolve(main)["repository"] == row["id"],
                "Orca 主仓路径与 Git 登记不符")
        missing = ready(main, main, row)
        if missing:
            print("AOS OPTIONAL", row["id"], *missing, file=sys.stderr)
        yield main, row, repo_id


def check_tree(tree, repo_id, *, primary):
    require(isinstance(tree, dict) and tree.get("repoId") == repo_id
            and tree.get("hostId") == "local" and tree.get("isMainWorktree") is primary
            and isinstance(tree.get("path"), str)
            and tree.get("id") == repo_id + "::" + tree["path"], "工作树 ID、归属或主机不符")
    path = Path(tree["path"])
    require(path.is_absolute() and path.resolve(strict=True) == path, "工作树路径被重定向")
    return path


def verify_new(tree, main, row, repo_id, before):
    path = check_tree(tree, repo_id, primary=False)
    require(path not in before and path in identity.registered(main)[1:],
            "该路径并非本轮新登记的工作树")
    identity.identify(path, path, main, row)
    require(approved_mapping().get(main) == row
            and identity.git(path, "rev-parse", "--verify", "HEAD").strip() == tree.get("head"),
            "AOS 映射或工作树提交已变化")
    return path


def choose_agent(requested, main):
    agents = orca("agent", "installed", "--worktree", f"path:{main}").get("agents")
    require(isinstance(agents, list) and all(isinstance(a, dict) for a in agents),
            "无法确认本机 Agent")
    found = [a.get("id") for a in agents if (a.get("id") == requested if requested
                                             else a.get("default") is True)]
    require(len(found) == 1 and isinstance(found[0], str) and identity.NAME.fullmatch(found[0]),
            "未找到唯一可用的指定或默认 Agent")
    return found[0]


def launch(main, row, repo_id, name, requested, prompt):
    agent = choose_agent(requested, main)
    before = set(identity.registered(main))
    require(approved_mapping().get(main) == row, "启动许可或映射已变化")
    created = orca("worktree", "create", "--repo", "id:" + repo_id, "--name", name,
                   "--no-parent", "--setup", "skip")
    require(not created.get("launch") and not created.get("agentTerminalHandle"),
            "创建回执中已有 Agent")
    tree = created.get("worktree")
    path = verify_new(tree, main, row, repo_id, before)
    print("WORKTREE", tree["id"], flush=True)
    result = run_primary("orca_setup.py", main, path)
    expected = f'AOS READY {row["id"]} -> {row["project"]} skills '
    require(re.fullmatch(re.escape(expected) + "[1-9][0-9]*", result), "setup 缺少准确的 AOS READY 回执")
    ready(main, path, row)
    shown = orca("worktree", "show", "--worktree", "id:" + tree["id"]).get("worktree")
    verify_new(shown, main, row, repo_id, before)
    require(all(tree.get(k) == shown.get(k) for k in ("id", "instanceId", "head", "path"))
            and isinstance(shown.get("instanceId"), str) and str(UUID(shown["instanceId"])) == shown["instanceId"]
            and shown.get("displayName") == name,
            "新建工作树的实例、路径、名称或提交不一致")
    address = shown.get("address")
    require(isinstance(address, dict) and address.get("environment") == "local"
            and address.get("worktree") == "identity:wt2:local:" + shown["instanceId"],
            "未取得唯一的本机工作树地址")
    target = address["worktree"]
    listing = orca("agent", "list", "--worktree", target)
    scope = listing.get("hostScope")
    require(listing.get("agents") == [] and listing.get("truncated") is False
            and isinstance(scope, dict) and scope.get("hostIds") == ["local"]
            and scope.get("omittedHostIds") == [], "已有 Agent，或本机 Agent 清单不完整")
    args = ["agent", "launch", "--agent", agent, "--worktree", target]
    if prompt:
        args.extend(["--prompt", prompt])
    # Agent enumeration can block. Re-read the live checkout and resources after it.
    verify_new(shown, main, row, repo_id, before)
    ready(main, path, row)
    require(approved_mapping().get(main) == row, "启动许可或映射已变化")
    receipt = orca(*args)
    outcome = receipt.get("outcome")
    require(receipt.get("worktreeId") == tree["id"] and isinstance(outcome, dict)
            and outcome.get("kind") in ("structured", "terminal") and outcome.get("handle"),
            "启动回执不完整，请核查原工作树")
    print("LAUNCHED", agent, outcome["handle"])
    if prompt:
        delivery = receipt.get("prompt")
        require(isinstance(delivery, dict) and delivery.get("outcome") in ("journaled", "handed-to-terminal"),
                "Agent 已启动，任务送达未确认")


def main(argv=None):
    parser = argparse.ArgumentParser(description="本机 Orca 两步启动，失败时保留工作树，不重试",
                                     allow_abbrev=False)
    parser.add_argument("--check", action="store_true", help="仅核对已批准的主仓或 --repo 指定的主仓")
    parser.add_argument("--repo", help=".dsh/project-map.json 中的仓库 id")
    parser.add_argument("--name", help="新工作树名称")
    parser.add_argument("--agent", help="默认使用 Orca 为该仓库选择的 Agent")
    parser.add_argument("--prompt", help="可选的初始任务")
    args = parser.parse_args(argv)
    if args.check:
        if any(v is not None for v in (args.name, args.agent, args.prompt)):
            parser.error("--check 只可配合 --repo")
    elif not args.repo or not args.name:
        parser.error("启动必须指定 --repo 和 --name，核查请用 --check")
    for value in (args.name, args.agent, args.prompt):
        if value is not None and (not value.strip() or value.startswith("-") or "\0" in value):
            parser.error("参数值无效")
    try:
        for repo, row, repo_id in find_repos(args.repo):
            if args.check:
                print("CHECK OK", row["id"], repo_id)
            else:
                launch(repo, row, repo_id, args.name, args.agent, args.prompt)
        return 0
    except (*identity.ERRORS, subprocess.SubprocessError, TypeError, KeyError) as exc:
        error = identity.failure(exc)["error"] if isinstance(exc, CheckError) else "本地检查或命令回执异常"
        print("STOP", error, file=sys.stderr)
        if not args.check:
            print("未自动重试或清理。请先核对 Orca 工作树和 Agent 状态，避免重复启动。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
