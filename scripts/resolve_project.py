#!/usr/bin/env python3
"""Identify a mapped Git checkout without reading project memory or changing Git."""
import argparse
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*")


class CheckError(Exception):
    """A diagnostic suitable for a caller that has no access to private context."""


def require(condition, message):
    if not condition:
        raise CheckError(message)


def local_file(relative):
    """Only allow canonical files, never follow redirects to another resource."""
    path = ROOT / relative
    require(path.is_relative_to(ROOT) and ".." not in path.parts and path.resolve(strict=True) == path
            and path.is_file() and path.stat().st_nlink == 1, "文件缺失、路径重定向或存在硬链接")
    return path


def read_json(relative):
    def distinct(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "JSON 键重复")
        return obj

    try:
        return json.loads(local_file(relative).read_text(encoding="utf-8-sig"),
                          object_pairs_hook=distinct)
    except (OSError, ValueError, RuntimeError, CheckError) as exc:
        raise CheckError(f"{relative} 缺失、重定向或格式错误") from exc


def repositories():
    data = read_json(".dsh/project-map.json")
    require(isinstance(data, dict) and set(data) == {"version", "repositories"}
            and type(data["version"]) is int and data["version"] == 1
            and isinstance(data["repositories"], list), "项目映射版本或格式错误")
    repos, ids, projects = {}, set(), {}
    for row in data["repositories"]:
        require(isinstance(row, dict) and set(row) == {"id", "project", "path"}
                and all(isinstance(v, str) for v in row.values()), "仓库记录格式错误")
        name, project, rel = row["id"], row["project"], row["path"]
        require(NAME.fullmatch(name) and NAME.fullmatch(project), "项目或仓库标识非法")
        if rel == ".":
            require(project == "aos", "根目录只能对应 aos")
        else:
            parts = rel.split("/")
            require(project.casefold() != "aos" and parts[:2] == ["01_PROJECTS", project]
                    and parts[-1] == name and all(NAME.fullmatch(p) for p in parts),
                    "仓库相对路径与项目或仓库标识不一致")
        main = ROOT / rel
        require(main.resolve() == main and main not in repos and name.casefold() not in ids,
                "仓库映射重复或路径重定向")
        key = project.casefold().replace("-", "_")
        require(projects.setdefault(key, project) == project, "不同项目指向同一项目卡")
        repos[main] = row
        ids.add(name.casefold())
    require(ROOT in repos, "缺少 AOS 根目录记录")
    return repos


@lru_cache(maxsize=1)
def git_executable():
    """Avoid the implicit current-directory executable search on Windows."""
    name = "git.exe" if os.name == "nt" else "git"
    cwd = Path.cwd().resolve()
    for entry in os.get_exec_path():
        folder = Path(entry.strip('"'))
        if not folder.is_absolute() or folder.resolve() == cwd:
            continue
        binary = folder / name
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary.resolve(strict=True))
    raise CheckError("未在 PATH 的绝对目录中找到 Git")


def git(directory, *args):
    # The caller may itself be running from a different Git worktree or a hook.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1")
    try:
        proc = subprocess.run([git_executable(), "--no-pager", "-c", "core.fsmonitor=false",
                               "-C", str(directory), *args], env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=10, check=True)
        return proc.stdout.decode("utf-8")
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise CheckError("Git 元数据不可用，请检查 Git、仓库或工作树登记") from exc


def regular_metadata(path, directory=False):
    require(path.resolve(strict=True) == path and (path.is_dir() if directory else path.is_file()),
            "Git 登记文件或目录缺失、无效或被重定向")


def registered(main):
    """Use Git's registry, not folder names, remotes or branch names."""
    common = main / ".git"
    regular_metadata(common, directory=True)
    require(not os.path.lexists(common / "commondir"), "主仓库的共同目录异常")
    # Git reads these back-pointers itself, so reject redirects before enumeration.
    registry = common / "worktrees"
    if os.path.lexists(registry):
        regular_metadata(registry, directory=True)
        for entry in registry.iterdir():
            regular_metadata(entry, directory=True)
            regular_metadata(entry / "gitdir")
            regular_metadata(entry / "commondir")
    listing = git(main, "worktree", "list", "--porcelain", "-z")
    paths = [Path(field[9:]) for field in listing.split("\0") if field.startswith("worktree ")]
    require(paths and paths[0] == main and len(paths) == len(set(paths))
            and all(p.is_absolute() for p in paths), "Git 工作树登记异常")
    return paths


def nearest(target):
    path = Path(target).resolve(strict=True)
    require(path.is_dir(), "请输入工作目录，不能传入文件")
    for parent in (path, *path.parents):
        require(parent.name.casefold() != ".git", "Git 内部目录不是工作区")
        try:
            (parent / ".git").lstat()
        except FileNotFoundError:
            continue
        return path, parent
    raise CheckError("目标不属于 Git 工作区")


def identify(path, workspace, main, row):
    """Caller has checked that workspace is registered under main."""
    primary = workspace == main
    if row["project"] == "aos":
        rel = path.relative_to(workspace)
        require(not rel.parts or rel.parts[0].casefold() != "01_projects",
                "项目资料目录或缺失独立仓库，不能按 AOS 根目录识别")
    marker = workspace / ".git"
    require(workspace.resolve(strict=True) == workspace and marker.resolve(strict=True) == marker
            and (marker.is_dir() if primary else marker.is_file()), "工作树入口异常")
    lines = git(path, "rev-parse", "--path-format=absolute", "--show-toplevel",
                "--git-common-dir", "--absolute-git-dir").splitlines()
    require(len(lines) == 3, "Git 路径信息不完整")
    top, common, private = map(Path, lines)
    require(top == workspace and common == main / ".git" and private.is_dir()
            and private.resolve(strict=True) == private, "Git 根目录或共同目录不匹配")
    if primary:
        require(private == common, "主仓库 Git 目录不匹配")
    else:
        require(private.parent == common / "worktrees", "工作树专属目录不匹配")
        regular_metadata(private / "gitdir")
        back = (private / "gitdir").read_text(encoding="utf-8").rstrip("\r\n")
        require((private / back).resolve(strict=True) == marker, "工作树反向登记不匹配")
    return {"repository": row["id"], "project": row["project"],
            "workspace": str(workspace), "primary": primary}


def resolve(target):
    repos = repositories()
    path, workspace = nearest(target)
    if workspace in repos:
        main = workspace
        registered(main)  # Also checks that this is the primary, not a linked checkout.
    else:
        marker = workspace / ".git"
        require(marker.is_file() and marker.resolve(strict=True) == marker,
                "独立仓库未登记，跳过 AOS 识别")
        # Start from known primary repositories. Never run Git inside an unknown clone.
        matches = []
        for candidate in repos:
            try:
                if workspace in registered(candidate)[1:]:
                    matches.append(candidate)
            except (CheckError, OSError, RuntimeError):
                continue  # A missing sibling project must not disable the others.
        require(len(matches) == 1, "未找到唯一、有效的工作树登记")
        main = matches[0]
    return identify(path, workspace, main, repos[main])


def failure(exc):
    return {"ok": False, "error": str(exc) if isinstance(exc, CheckError)
            else "目录或文件不存在、不可读或路径异常"}


ERRORS = (CheckError, OSError, ValueError, RuntimeError)


def describe(data):
    if "repository" not in data:
        return data["error"]
    kind = "主仓库" if data["primary"] else "关联工作树"
    return f"{data['repository']} → {data['project']}  [{kind}]  {data['workspace']}"


def main():
    parser = argparse.ArgumentParser(description="只读识别 AOS 仓库或已登记的关联工作树")
    parser.add_argument("directory", nargs="?", default=".", help="默认使用当前工作目录")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        data = {"ok": True, **resolve(args.directory)}
    except ERRORS as exc:
        data = failure(exc)
    print(json.dumps(data, ensure_ascii=False) if args.json else describe(data))
    return 0 if data["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
