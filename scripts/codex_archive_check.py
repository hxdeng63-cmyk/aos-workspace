"""Read-only preflight for one local Codex chat. Never archives a chat.

The scheduler must separately check the live desktop state and pinned list.
The stdio server can see durable metadata but not another process's live state.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
import tomllib
import uuid


AGE = 15 * 86400
SOURCES = ["cli", "vscode", "exec", "appServer", "subAgent", "subAgentReview",
           "subAgentCompact", "subAgentThreadSpawn", "subAgentOther", "unknown"]


class Skip(Exception):
    """Only fixed reason codes may leave the preflight."""


def require(ok, reason):
    if not ok:
        raise Skip(reason)


def codex_binary():
    # Avoid invoking a shell, or resolving a project-local codex.cmd shim.
    if os.name == "nt":
        npm = Path(os.environ["APPDATA"]) / "npm/node_modules/@openai/codex"
        paths = list(npm.glob("node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe"))
        if len(paths) == 1:
            return str(paths[0])
    exe = shutil.which("codex.exe" if os.name == "nt" else "codex")
    require(exe and Path(exe).is_absolute() and Path(exe).parent != Path.cwd(), "missing_cli")
    return exe


class Metadata:
    """Short-lived Codex App Server. Only allow metadata queries."""

    def __enter__(self):
        self.proc = subprocess.Popen([codex_binary(), "app-server", "--stdio"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)
        self.timer = threading.Timer(30, self.proc.kill)
        self.timer.start()
        self.seq = 0
        try:
            self.ask("initialize", clientInfo={"name": "aos_archive_check", "version": "1"},
                     capabilities={"experimentalApi": True})
            self.send({"method": "initialized"})
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self.ask

    def __exit__(self, *_):
        self.timer.cancel()
        self.proc.stdin.close()
        try:
            self.proc.wait(3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def send(self, obj):
        self.proc.stdin.write(json.dumps(obj).encode("utf-8") + b"\n")
        self.proc.stdin.flush()

    def ask(self, method, **params):
        require(method in {"initialize", "thread/list", "thread/queue/list", "thread/goal/get",
                           "thread/attachment/list", "thread/turns/list"}, "unknown_method")
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params})
        for line in self.proc.stdout:
            msg = json.loads(line)
            if msg.get("id") == self.seq and "method" not in msg:
                require("result" in msg and "error" not in msg, "unsupported_metadata")
                return msg["result"]
        raise Skip("metadata_unavailable")


def present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    require(path.resolve(strict=True) == path, "ambiguous_path")
    return True


def optional_text(path):
    return path.read_text(encoding="utf-8-sig") if present(path) else None


def children(path):
    return list(path.iterdir()) if present(path) else []


def plain_directory(path):
    require(path.is_absolute() and not path.drive.startswith("\\\\") and
            present(path) and path.is_dir(), "unknown_directory")


def check_owner(gitdir, tid, required=False):
    plain_directory(gitdir)
    data = optional_text(gitdir / "codex-thread.json")
    if data is None:
        require(not required, "unknown_worktree")
        return
    owner = json.loads(data)
    require(owner["version"] == 1 and str(uuid.UUID(owner["ownerThreadId"])) != tid,
            "worktree_owner")


def unrelated_orca_checkout(linked, roots):
    # Orca shares the main Git repo. Accept an unowned sibling only when its
    # checkout and Git metadata point back to each other outside managed roots.
    marker = optional_text(linked / "gitdir")
    if not marker:
        return False
    gitfile = Path(marker.strip())
    if (gitfile.name != ".git" or not gitfile.is_relative_to(Path.home() / "orca/workspaces")
            or any(gitfile.is_relative_to(root) for root in roots)):
        return False
    link = optional_text(gitfile)
    return bool(link and link.startswith("gitdir: ") and Path(link[8:].strip()) == linked)


def check_paths(home, cwd, tid):
    plain_directory(home)
    plain_directory(cwd)
    require(not cwd.is_relative_to(Path.home() / "orca/workspaces"), "orca_checkout")
    config = tomllib.loads(optional_text(home / "config.toml") or "")
    custom = config.get("desktop", {}).get("git-worktree-root", "").strip()
    roots = {home / "worktrees"}
    if custom:
        roots.add(Path(custom))
    for root in roots:
        require(root.is_absolute() and not root.drive.startswith("\\\\")
                and not cwd.is_relative_to(root), "managed_worktree")
        # Managed roots use <allocation>/<checkout>/.git. Skip unfamiliar layouts.
        for allocation in children(root):
            plain_directory(allocation)
            for checkout in children(allocation):
                plain_directory(checkout)
                link = optional_text(checkout / ".git")
                require(link and link.startswith("gitdir: "), "unknown_worktree")
                gitdir = checkout / link[8:].strip()
                check_owner(gitdir, tid, required=True)
    for directory in (cwd, *cwd.parents):
        dotgit = directory / ".git"
        if present(dotgit):
            require(dotgit.is_dir(), "linked_checkout")
            check_owner(dotgit, tid)
            for linked in children(dotgit / "worktrees"):
                plain_directory(linked)
                check_owner(linked, tid, required=not unrelated_orca_checkout(linked, roots))
    for task in children(home / "automations"):
        if task.is_dir():
            text = (task / "automation.toml").read_text(encoding="utf-8-sig")
            require(tid not in text.lower(), "scheduled_thread")


def check(ask, tid, updated, now, home):
    require(str(uuid.UUID(tid)) == tid, "invalid_id")
    cutoff = now - AGE
    require(0 < updated <= cutoff, "recent")
    options = dict(archived=False, useStateDbOnly=True, sourceKinds=SOURCES, limit=1)
    page = ask("thread/list", includedThreadIds=[tid], **options)
    require(len(page["data"]) == 1 and page["nextCursor"] is None, "missing_or_archived")
    chat = page["data"][0]
    require(chat["id"] == tid and chat["updatedAt"] == updated, "changed")
    require(chat["originator"] in {"Codex Desktop", "codex_cli_rs", "codex_vscode"}
            and chat["source"] in {"cli", "vscode", "appServer"}
            and chat["threadSource"] is None, "other_source")
    require(chat["parentThreadId"] is None and chat["attachedToThreadId"] is None
            and chat["ephemeral"] is False, "not_top_level")
    require(chat["status"]["type"] in {"idle", "notLoaded"}, "busy_or_error")
    require(page["readStates"][tid]["firstUnread"] is None, "unread")
    require(chat["recencyAt"] is None or 0 < chat["recencyAt"] <= cutoff, "recent")
    for field in ("ancestorThreadId", "attachedToThreadId"):
        related = ask("thread/list", **options, **{field: tid})
        require(related["data"] == [] and related["nextCursor"] is None, "related_threads")
    for method, reason in [("thread/attachment/list", "attachments"), ("thread/queue/list", "queued")]:
        data = ask(method, threadId=tid, limit=1)
        require(data["data"] == [] and data["nextCursor"] is None, reason)
    goal = ask("thread/goal/get", threadId=tid)["goal"]
    require(goal is None or goal["status"] == "complete", "unfinished_goal")
    turns = ask("thread/turns/list", threadId=tid, itemsView="notLoaded",
                limit=1, sortDirection="desc")["data"]
    require(len(turns) == 1 and turns[0]["status"] == "completed"
            and 0 < (turns[0]["completedAt"] or 0) <= cutoff, "unfinished_or_recent_turn")
    check_paths(home, Path(chat["cwd"]), tid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("thread_id")
    parser.add_argument("updated_at", type=int, help="Live desktop updatedAt in Unix seconds")
    args = parser.parse_args()
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        with Metadata() as ask:
            check(ask, args.thread_id, args.updated_at, int(time.time()), home)
    except Skip as exc:
        print("SKIP", exc)
        return 1
    except Exception:
        print("SKIP metadata_unverified")
        return 2
    print("PASS preflight_only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
