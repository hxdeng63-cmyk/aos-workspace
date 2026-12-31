#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AOS v2 文件落位校验器 — file-placement skill §2.4 四禁令 + 顶层路由检查
用法: python scripts/check_placement.py [--root DIR] [--project {name}]
只读检查，绝不移动/删除。退出码 0=无 error（warn 不影响） 1=有 error
功能：①根层/落位合规（仓库即项目：项目目录本身是 git 仓库根时，根层受 git 跟踪的文件视为仓库布局、不计散落）②04_MEMORY 乱码(U+FFFD)检查 ③05_CACHE 超期检查(按 st_ctime，绝不用 mtime)
④scripts 全量 ast 语法自检（含本脚本自身）
输出分级：每条违规带 [error]/[warn] 前缀，结尾汇总 error=N warn=M
ROOT 默认按脚本自身位置推导（scripts/ 的上级目录），不依赖任何绝对路径；--root 可覆盖。
"""
import argparse, ast, os, re, sys, time
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
ROOT = DEFAULT_ROOT
PROJECTS = ROOT / "01_PROJECTS"
MEDIA_EXT = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", ".ico"}
ARCHIVE_EXT = {".zip", ".7z", ".tar", ".gz"}
ROOT_ALLOWED_FILES = {"AGENTS.md", "README.md", "CHANGELOG.md", ".gitignore", "LICENSE",
                      "package.json", "package-lock.json", "tsconfig.json", "index.html", "requirements.txt",
                      "pyproject.toml", "setup.py", "Cargo.toml", "go.mod", "pnpm-lock.yaml", "yarn.lock",
                      "vite.config.ts", "vite.config.js", "electron-builder.yml", "Dockerfile", "docker-compose.yml"}
# v2 项目两件套：AGENTS.md + README.md；v1 的 STATUS.md/PROGRESS.md 已废除（状态入 AGENTS.md 头部摘要），不再入白名单
ROOT_ALLOWED_LOWER = {s.lower() for s in ROOT_ALLOWED_FILES}  # 白名单大小写不敏感（progress.md 误报教训）
DATE_OK = re.compile(r"^\d{8}(_[a-z0-9\-]+)?$")
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build", "unpacked", "backup", "99_ARCHIVE"}

violations = []
def v(rule, path, hint="", sev="error"):
    """sev: error=阻断级（exit 1）/ warn=提示级（不影响退出码）"""
    violations.append(f"[{sev}] [{rule}] {path}" + (f"  → {hint}" if hint else ""))

def iter_files(base: Path, max_depth=4):
    base_depth = len(base.parts)
    stack = [base]
    while stack:
        d = stack.pop()
        try:
            for e in d.iterdir():
                if len(e.parts) - base_depth >= max_depth:
                    continue
                if e.is_dir():
                    if e.name not in SKIP_DIRS:
                        stack.append(e)
                        yield e
                else:
                    yield e
        except (PermissionError, OSError):
            pass

def configure_root(root: Path):
    """更新检查根目录。导入脚本时不解析宿主 argv，便于离线测试和复用。"""
    global ROOT, PROJECTS
    ROOT = root.resolve()
    PROJECTS = ROOT / "01_PROJECTS"


def path_is_within(base: Path, candidate: Path) -> bool:
    """返回 candidate 是否位于 base 内（含 base 本身），处理 Windows 盘符和大小写。"""
    try:
        candidate.relative_to(base)
        return True
    except ValueError:
        return False


def resolve_project_arg(value: str):
    """把 --project 解析为 01_PROJECTS 下的现有目录，拒绝越界、文件和缺失路径。"""
    if not value or not value.strip():
        return None, "--project 需要项目名或项目相对路径"
    raw = Path(value).expanduser()
    if raw.is_absolute():
        candidate = raw.resolve(strict=False)
    else:
        normalized = value.replace("\\", "/").strip("/")
        if normalized.casefold().startswith("01_projects/"):
            candidate = (ROOT / normalized).resolve(strict=False)
        else:
            candidate = (PROJECTS / normalized).resolve(strict=False)
    if candidate == PROJECTS.resolve():
        return None, "--project 必须指向具体项目目录，不能指向 01_PROJECTS 本身"
    if not path_is_within(PROJECTS.resolve(), candidate):
        return None, f"项目路径越界：{value}"
    if not candidate.exists():
        return None, f"项目不存在：{value}"
    if not candidate.is_dir():
        return None, f"项目路径不是目录：{value}"
    return candidate, ""


def git_tracked_root_files(pdir: Path):
    """仓库即项目（项目目录本身是 git 仓库根，如 dyl / commerce-agent）：返回根层受 git 跟踪的文件名集合。
    根层被跟踪的文件属于仓库自身布局（由 git 评审把关），不计"散落"；只对未跟踪文件判定。
    git 不可用 / 失败时返回 None → 退回无豁免的原行为。只读（ls-files），不改动仓库。
    2026-12-25：commerce-agent（仓库即项目）根层 11 个仓库自带文件被误报"根层堆放"后加。"""
    if not (pdir / ".git").exists():
        return None
    try:
        import subprocess
        blocked_git_env = {
            "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_CEILING_DIRECTORIES",
        }
        env = {
            k: v for k, v in os.environ.items()
            if not k.startswith("GIT_CONFIG_") and k not in blocked_git_env
        }  # 只读检查不能继承外部仓库和坏的 GIT_CONFIG_COUNT
        env["GIT_OPTIONAL_LOCKS"] = "0"
        r = subprocess.run(["git", "-C", str(pdir), "ls-files", "-z"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=30)
        if r.returncode != 0:
            return None
        return {n.casefold() for n in r.stdout.split("\0") if n and "/" not in n}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None

def check_project(pdir: Path):
    tracked = git_tracked_root_files(pdir)
    if not pdir.is_dir():
        v("项目路径不是目录", pdir, "→ --project 只能检查现有项目目录")
        return
    ag = pdir / "AGENTS.md"
    readme = pdir / "README.md"
    if not ag.is_file():
        v("缺项目两件套", pdir, "→ 项目必须包含 AGENTS.md")
    if not readme.is_file():
        v("缺项目两件套", pdir, "→ 项目必须包含 README.md")
    tracked = tracked or set()
    loose = [f for f in pdir.iterdir() if f.is_file() and f.name.lower() not in ROOT_ALLOWED_LOWER
             and f.name.casefold() not in tracked]
    if len(loose) >= 3:
        v("根层堆放", pdir, f"{len(loose)} 个散落文件 → 按类型入 docs/scripts/config/assets")
    for f in loose:
        if f.suffix.lower() in {".py", ".ps1", ".sh", ".bat"}:
            v("根层脚本", f, "→ scripts/{dev|deploy|verify}/（代码文件归 src/）")
    for e in iter_files(pdir, max_depth=5):
        if not e.is_file():
            if re.match(r"^\d{4}", e.name) and not DATE_OK.match(e.name) and e.parent not in (pdir, pdir / "src"):
                v("非标日期命名", e, "→ YYYYMMDD[_slug]")
            continue
        try:
            rel = e.relative_to(pdir)
        except ValueError:
            continue
        in_src = bool(rel.parts) and rel.parts[0].casefold() == "src"
        if in_src and e.suffix.lower() == ".log":
            v("src混入日志", e, "→ 06_LOGS/{project}/")
        elif in_src and e.suffix.lower() in MEDIA_EXT:
            is_runtime = e.parent.name.lower() in {"icons", "icon", "assets", "images"} or e.name.lower().startswith("logo") or "favicon" in e.name.lower()
            site_bundle = any((e.parent / m).exists() for m in ("index.html", "manifest.json", "CNAME"))  # 部署站点目录（静态站点/PWA bundle）内图片=运行时资产，豁免
            rel_parts = rel.parts[1:]
            looks_doc = e.parent.name.lower() == "docs" or re.match(r"^(ui-|screen|shot)", e.stem, re.I) or rel_parts[:-1] == ()
            if not is_runtime and not site_bundle and looks_doc:
                v("src混入文档图", e, "→ docs/media/（运行时图标/logo 豁免）")
        elif in_src and e.suffix.lower() in ARCHIVE_EXT:
            v("src混入压缩包", e, "→ backup/ 或解压后归位")
    if ag.is_file():
        text = ag.read_text(encoding="utf-8", errors="ignore")
        if not re.search(r"(运行|启动|run).{0,40}(命令|`)", text, re.I):
            v("缺命令地图", ag, "→ AGENTS.md 应列 build/test/run 各一条命令")

def check_top():
    # AOS 根层唯一合法项（公开仓库根层标准文件：README/README.zh-CN/LICENSE/CHANGELOG/.git/.github）
    allowed = {".dsh", ".agents", ".uploads", ".git", ".github", "01_PROJECTS", "04_MEMORY", "05_CACHE", "06_LOGS", "07_EXPORTS",
               "08_INBOX", "09_REFERENCE", "99_ARCHIVE", "scripts", "docs",
               "AGENTS.md", "README.md", "README.zh-CN.md", "LICENSE", "CHANGELOG.md",
               ".gitignore"}  # 2026-12-25：AOS 根即仓库根（01_PROJECTS/缓存/导出等内容不入库），.gitignore 为根层合法项
    harness = {"thinking-effort-loaded.json"}  # DSH 宿主插件写入工作区根的运行时标记（@hytime/dsh-thinking-effort），非 AOS 内容、已 .gitignore；检查器豁免（2026-12-25）
    allowed_lower = {name.casefold() for name in allowed}
    harness_lower = {name.casefold() for name in harness}
    for f in ROOT.iterdir():
        if f.name.casefold() not in allowed_lower and f.name.casefold() not in harness_lower:
            v("顶层散落", f, "→ 按归属入对应目录（仓库工件不入本目录树）")
    cache = ROOT / "05_CACHE"
    if cache.exists():
        for f in cache.iterdir():
            if f.is_file() and f.name != "README.md":  # 目录自述文件豁免
                v("CACHE根层散放", f, "→ 05_CACHE/{project}/{YYYYMMDD}/")
    exports = ROOT / "07_EXPORTS"
    if exports.exists():
        for f in exports.iterdir():  # 只查根层散放（子目录=项目分层区，合法）
            if f.is_file() and f.suffix.lower() == ".md":
                ok = f.name == "README.md" or f.stem.lower().startswith("release_notes")
                if not ok:
                    v("07孤立MD", f, "→ 移项目 docs/ 或 07_EXPORTS/{project}/")
    agents = ROOT / ".agents"
    if os.path.lexists(agents):
        sys.dont_write_bytecode = True  # 只读检查不生成 __pycache__
        scripts_dir = Path(__file__).resolve().parent
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        from align_environment import is_link, skill_bridge
        if skill_bridge(ROOT) != 0:
            v("技能入口异常", agents, "→ 核对 .agents/skills 是否仅指向 .dsh/skills")
        elif any(item.name != "skills" for item in agents.iterdir()):
            v("技能入口散落", agents, "→ 此目录只放 skills 入口")
        # 只遍历真实源目录，不跟随错误入口到工作区以外。
        source = ROOT / ".dsh" / "skills"
        if source.is_dir() and not is_link(source.parent) and not is_link(source):
            for folder, dirs, files in os.walk(source, followlinks=False):
                if ".git" in dirs or ".git" in files:
                    v("agents含git克隆", Path(folder), "→ 第三方 skills 应装 ~/.agents/skills（用户级）")
                dirs[:] = [d for d in dirs if d != ".git" and not is_link(Path(folder) / d)]

def check_memory_encoding():
    """④ 04_MEMORY 乱码检查：递归扫全部 .md（含 INDEX.md），内容含 U+FFFD 替换符 → 每文件一条 [error]
    errors='replace' 使非 UTF-8 落盘的字节也折算为 U+FFFD，一并捕获（GBK 乱码坑）"""
    mem = ROOT / "04_MEMORY"
    if not mem.exists():
        return
    for f in sorted(mem.rglob("*.md")):
        if not f.is_file():
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except (PermissionError, OSError):
            continue
        n = text.count("\ufffd")
        if n:
            v("记忆乱码", f, f"含 {n} 处 U+FFFD → 编码已损坏，按源修复后重写落盘")

def check_cache_ttl():
    """⑤ 05_CACHE 超期检查：各顶层目录按 st_ctime（Windows=创建时间）统计创建超 90 天的文件数与总 MB
    ⚠ 绝不用 st_mtime——ROM/跨盘拷贝会保留源 mtime，实证误判事故
    跳过 _template（模板目录不计缓存）；只 [warn] 不 error——近期活跃数据不得误报"""
    cache = ROOT / "05_CACHE"
    if not cache.exists():
        return
    skip = {"_template"}
    cutoff = time.time() - 90 * 86400
    for d in sorted(cache.iterdir()):
        if not d.is_dir() or d.name in skip:
            continue
        stale, total = 0, 0
        stack = [str(d)]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:  # os.scandir 递归遍历，stat 免二次系统调用
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                st = os.stat(e.path, follow_symlinks=False)  # Windows: st_ctime=创建时间（非 mtime）；不能用 e.stat()——DirEntry.stat() 的 st_ctime 在 Windows 恒为 0.0（2026-12-25 实证误报）
                                if st.st_ctime < cutoff:
                                    stale += 1
                                    total += st.st_size
                        except OSError:
                            continue
            except OSError:
                continue
        if stale:
            v("CACHE超期", d, f"{stale} 个文件创建超 90 天，共 {total / 1048576:.1f} MB（按 st_ctime 判定）", sev="warn")

def check_scripts_smoke():
    """⑥ scripts 语法自检：每个 .py 过 ast.parse（含本脚本自身）
    脚本坏了机器当场报红，不等到调用时才炸"""
    sdir = ROOT / "scripts"
    if not sdir.exists():
        return
    for f in sorted(sdir.rglob("*.py")):
        try:
            relative_parts = f.relative_to(sdir).parts
        except ValueError:
            continue
        if any(part in SKIP_DIRS for part in relative_parts):
            continue
        try:
            ast.parse(f.read_text(encoding="utf-8-sig", errors="replace"), filename=str(f))
        except SyntaxError as ex:
            v("脚本语法坏", f, f"ast.parse 失败：第 {ex.lineno} 行 {ex.msg}")

def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="AOS 文件落位校验器")
    parser.add_argument("--root", help="AOS 根目录，默认按脚本位置推导")
    parser.add_argument("--project", help="只检查 01_PROJECTS 下的项目名或相对路径")
    return parser.parse_args(argv)


def main(argv=None):
    violations.clear()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # 修 GBK 控制台乱码
    except (AttributeError, OSError):
        pass
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    configure_root(Path(args.root).expanduser() if args.root else DEFAULT_ROOT)
    if not ROOT.is_dir():
        v("根目录缺失", ROOT, "→ --root 必须指向现有 AOS 根目录")
        n_err = 1
        print("检查 0 个项目")
        print(f"违规 1 项:\n  {violations[0]}")
        print(f"error={n_err} warn=0")
        return 1

    scoped_project = args.project is not None
    targets = []
    if scoped_project:
        target, error = resolve_project_arg(args.project)
        if error:
            v("项目参数", args.project, error)
        elif target is not None:
            targets = [target]
    else:
        targets = sorted((d for d in PROJECTS.iterdir() if d.is_dir()), key=lambda p: p.name.casefold()) if PROJECTS.exists() else []
        if not PROJECTS.exists():
            v("项目根缺失", PROJECTS, "→ 新克隆尚未初始化项目时跳过项目扫描", sev="warn")
    for p in targets:
        check_project(p)
    if not scoped_project:
        check_top()
        check_memory_encoding()
        check_cache_ttl()
        check_scripts_smoke()
    n_err = sum(1 for x in violations if x.startswith("[error]"))
    n_warn = len(violations) - n_err
    scope_label = " + 顶层" if not scoped_project else ""
    print(f"检查 {len(targets)} 个项目{scope_label}")
    if violations:
        print(f"违规 {len(violations)} 项:")
        for line in violations:
            print(" ", line)
    else:
        print("全部通过")
    print(f"error={n_err} warn={n_warn}")  # 结尾汇总行
    return 1 if n_err else 0  # 仅 error 触发退出码 1，warn 不影响

if __name__ == "__main__":
    sys.exit(main())
