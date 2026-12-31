#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读的 AOS 框架一致性审计。

该脚本只读取框架入口、.dsh/skills、.dsh/skill-manifest.json、README 和 docs。
它不会遍历 01_PROJECTS、04_MEMORY、05_CACHE、06_LOGS、07_EXPORTS、08_INBOX
或 09_REFERENCE，也不会写入任何文件。

用法：python -B -X utf8 scripts/aos_audit.py [--root DIR] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path
from urllib.parse import unquote


DEFAULT_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_REL = Path(".dsh") / "skill-manifest.json"
SKILLS_REL = Path(".dsh") / "skills"
PRIVATE_TOP_LEVEL = {
    "01_PROJECTS",
    "04_MEMORY",
    "05_CACHE",
    "06_LOGS",
    "07_EXPORTS",
    "08_INBOX",
    "09_REFERENCE",
    "99_ARCHIVE",
}
CORE_DOC_ROOTS = ("docs", ".dsh")
CORE_ENTRY_FILES = ("AGENTS.md", "README.md", "README.zh-CN.md")
FENCE_START = re.compile(r"^\s*(```+|~~~+)")
INLINE_CODE = re.compile(r"`[^`\n]*`")
LINK_RE = re.compile(r"\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))", re.UNICODE)
REFERENCE_RE = re.compile(r"^\s*\[[^\]]+\]:\s*(?:<([^>]+)>|([^\s]+))", re.MULTILINE)
WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
MISSING = object()


def link_kind(path: Path) -> str | None:
    """Return a link/reparse classification without following the entry."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        return "unreadable"
    if stat.S_ISLNK(info.st_mode) or path.is_symlink():
        return "symlink"
    if getattr(info, "st_file_attributes", 0) & REPARSE_POINT:
        return "reparse point"
    return None


def linked_component(root: Path, path: Path) -> tuple[Path, str] | None:
    """Find a linked/reparse component on an unresolved path below root."""
    root = root.resolve(strict=False)
    try:
        relative = path.relative_to(root)
    except ValueError:
        return None
    current = root
    for part in relative.parts:
        current /= part
        kind = link_kind(current)
        if kind:
            return current, kind
    return None


def has_multiple_links(path: Path) -> bool:
    """Hard-linked files are not trusted as unique framework sources."""
    try:
        return path.stat().st_nlink > 1
    except OSError:
        return False


def parse_required(item: dict, index: int, errors: list[str]) -> bool:
    """Mirror the manifest default and reject stringly-typed booleans."""
    raw = item.get("required", MISSING)
    if raw is MISSING:
        return True
    if isinstance(raw, bool):
        return raw
    errors.append(f"[manifest] components[{index}] required must be a boolean")
    return True


def relative_path(root: Path, path: Path) -> str:
    """返回稳定的正斜杠相对路径，避免报告暴露无关绝对路径。"""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def within(root: Path, path: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def is_private_or_external_reference(target: str) -> bool:
    """过滤 URL、环境变量、模板占位符和本地绝对路径。"""
    text = target.strip()
    if not text or text.startswith("#"):
        return True
    if text.startswith(("/", "\\", "~")) or WINDOWS_ABSOLUTE.match(text):
        return True
    if text.startswith("//") or SCHEME.match(text):
        return True
    if any(token in text for token in ("{{", "}}", "${", "%USERPROFILE%", "%APPDATA%", "<project>")):
        return True
    return False


def normalise_link_target(raw: str) -> str | None:
    text = unquote(raw.strip()).strip("<>")
    if is_private_or_external_reference(text):
        return None
    # Markdown fragments and query strings do not change the target file.
    text = text.split("#", 1)[0].split("?", 1)[0].strip()
    if not text or is_private_or_external_reference(text):
        return None
    return text.replace("\\", "/")


def strip_fenced_code(text: str) -> str:
    """移除 fenced code block，避免把命令示例误当成链接。"""
    output: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        match = FENCE_START.match(line)
        if match:
            marker = match.group(1)[0]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            continue
        if fence is None:
            output.append(line)
    return "\n".join(output)


def iter_core_docs(root: Path, warnings: list[str] | None = None):
    seen: set[Path] = set()
    for name in CORE_ENTRY_FILES:
        path = root / name
        linked = linked_component(root, path)
        if linked:
            if warnings is not None:
                warnings.append(
                    f"[docs] skipping linked framework document: {relative_path(root, linked[0])}"
                )
            continue
        if path.is_file() and not has_multiple_links(path):
            seen.add(path.resolve())
            yield path
    for directory_name in CORE_DOC_ROOTS:
        directory = root / directory_name
        linked = linked_component(root, directory)
        if linked:
            if warnings is not None:
                warnings.append(
                    f"[docs] skipping linked framework directory: {relative_path(root, linked[0])}"
                )
            continue
        if not directory.is_dir():
            continue
        for folder, dirs, files in os.walk(directory, followlinks=False):
            dirs[:] = sorted(name for name in dirs if name not in {".git", "99_ARCHIVE", "__pycache__"}
                             and link_kind(Path(folder) / name) is None)
            for name in sorted(files):
                path = Path(folder) / name
                if (path.suffix.lower() != ".md" or link_kind(path) or not path.is_file()
                        or has_multiple_links(path) or path in seen):
                    continue
                seen.add(path)
                yield path


def distinct(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def load_manifest(root: Path, errors: list[str], warnings: list[str]):
    path = root / MANIFEST_REL
    linked = linked_component(root, path)
    if linked:
        errors.append(
            f"[manifest] linked/reparse path is not allowed: {relative_path(root, linked[0])}"
        )
        return None
    if not path.is_file():
        errors.append(f"[manifest] missing {MANIFEST_REL.as_posix()}")
        return None
    if has_multiple_links(path):
        errors.append(f"[manifest] hard-linked file is not allowed: {MANIFEST_REL.as_posix()}")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct)
    except (OSError, ValueError, RecursionError) as exc:
        errors.append(f"[manifest] invalid {MANIFEST_REL.as_posix()}: {exc.__class__.__name__}")
        return None
    if not isinstance(data, dict):
        errors.append("[manifest] root must be an object")
        return None
    components = data.get("components", [])
    if not isinstance(components, list):
        errors.append("[manifest] components must be an array")
        return None
    if not components:
        errors.append("[manifest] components must not be empty")
    return data


def audit_manifest(root: Path, data, errors: list[str], warnings: list[str], optional: set[Path]) -> dict:
    source_dir = root / SKILLS_REL
    source_names: set[str] = set()
    source_paths: set[str] = set()
    source_link = linked_component(root, source_dir)
    if source_link:
        errors.append(
            f"[skills] linked/reparse source path is not allowed: {relative_path(root, source_link[0])}"
        )
    elif source_dir.is_dir():
        for directory in sorted(source_dir.iterdir(), key=lambda item: item.name.casefold()):
            if directory.name.startswith("."):
                continue
            directory_link = linked_component(root, directory)
            if directory_link:
                errors.append(
                    f"[skills] linked/reparse source directory is not allowed: {relative_path(root, directory_link[0])}"
                )
                continue
            if not directory.is_dir():
                continue
            skill_file = directory / "SKILL.md"
            skill_link = linked_component(root, skill_file)
            if skill_link:
                errors.append(
                    f"[skills] linked/reparse skill file is not allowed: {relative_path(root, skill_link[0])}"
                )
                continue
            if not skill_file.is_file():
                if skill_file not in optional:
                    errors.append(f"[skills] source directory missing SKILL.md: {relative_path(root, directory)}")
                continue
            if has_multiple_links(skill_file):
                errors.append(
                    f"[skills] hard-linked skill file is not allowed: {relative_path(root, skill_file)}"
                )
                continue
            try:
                if not skill_file.read_text(encoding="utf-8-sig").strip():
                    errors.append(f"[skills] empty SKILL.md: {relative_path(root, skill_file)}")
                    continue
            except (OSError, UnicodeError):
                errors.append(f"[skills] unreadable SKILL.md: {relative_path(root, skill_file)}")
                continue
            source_names.add(directory.name)
            source_paths.add((SKILLS_REL / directory.name / "SKILL.md").as_posix())
    elif not source_dir.exists():
        errors.append(f"[skills] missing source directory: {SKILLS_REL.as_posix()}")
    else:
        errors.append(f"[skills] source path is not a directory: {SKILLS_REL.as_posix()}")

    components = data.get("components", []) if isinstance(data, dict) else []
    manifest_names: set[str] = set()
    manifest_paths: set[str] = set()
    seen_names: dict[str, int] = {}
    seen_detects: dict[str, int] = {}
    project_entries = 0
    required_entries = 0
    for index, item in enumerate(components):
        if not isinstance(item, dict):
            errors.append(f"[manifest] components[{index}] must be an object")
            continue
        name = item.get("name")
        kind = item.get("kind")
        detect = item.get("detect")
        if not isinstance(kind, str) or not kind:
            errors.append(f"[manifest] components[{index}] missing kind")
            continue
        if not isinstance(name, str) or not name.strip():
            errors.append(f"[manifest] components[{index}] missing name")
            continue
        required = parse_required(item, index, errors)
        folded_name = name.casefold()
        if folded_name in seen_names:
            errors.append(f"[manifest] duplicate component name: {name}")
        else:
            seen_names[folded_name] = index
        if not isinstance(detect, str) or not detect.strip():
            errors.append(f"[manifest] {name} missing detect path")
            continue
        detect_text = detect.replace("\\", "/")
        folded_detect = detect_text.casefold()
        if folded_detect in seen_detects:
            errors.append(f"[manifest] duplicate detect path: {detect_text}")
        else:
            seen_detects[folded_detect] = index

        if kind != "project-skill":
            # User skills and plugins intentionally point outside the AOS root.
            continue
        project_entries += 1
        required_entries += int(required)
        manifest_names.add(name)
        if detect_text.startswith("/") or WINDOWS_ABSOLUTE.match(detect_text) or ".." in Path(detect_text).parts:
            errors.append(f"[manifest] unsafe project-skill path: {detect_text}")
            continue
        if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name)
                or detect != f".dsh/skills/{name}/SKILL.md"):
            errors.append(f"[manifest] project-skill path does not match name: {name} -> {detect_text}")
            continue
        manifest_paths.add(detect_text)
        detected = root / Path(detect_text)
        detected_link = linked_component(root, detected)
        if detected_link:
            errors.append(
                f"[manifest] linked/reparse project-skill path is not allowed: {relative_path(root, detected_link[0])}"
            )
            continue
        if not detected.is_file():
            if required:
                errors.append(f"[manifest] required skill missing: {detect_text}")
            else:
                warnings.append(f"[manifest] optional skill missing: {detect_text}")

    if not required_entries:
        errors.append("[manifest] at least one required project skill must be declared")
    for name in sorted(source_names - manifest_names, key=str.casefold):
        errors.append(f"[skills] source skill is not registered: {(SKILLS_REL / name / 'SKILL.md').as_posix()}")
    for name in sorted(manifest_names - source_names, key=str.casefold):
        detect = f".dsh/skills/{name}/SKILL.md"
        if detect in manifest_paths and not (root / detect).is_file():
            # Missing-path diagnostics above are more specific; avoid duplicating them.
            continue
        errors.append(f"[skills] manifest skill has no source directory: {name}")
    for path in sorted(source_paths - manifest_paths, key=str.casefold):
        errors.append(f"[skills] source path is not registered: {path}")

    return {
        "manifest_project_skills": project_entries,
        "source_skills": len(source_names),
        "manifest_paths": sorted(manifest_paths),
    }


def audit_links(root: Path, errors: list[str], warnings: list[str], optional: set[Path]) -> int:
    scanned = 0
    for document in iter_core_docs(root, warnings):
        try:
            text = document.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            warnings.append(f"[docs] unreadable framework document: {relative_path(root, document)}")
            continue
        scanned += 1
        clean = INLINE_CODE.sub("", strip_fenced_code(text))
        targets = [match.group(1) or match.group(2) for match in LINK_RE.finditer(clean)]
        targets.extend(match.group(1) or match.group(2) for match in REFERENCE_RE.finditer(clean))
        for raw_target in targets:
            target = normalise_link_target(raw_target)
            if target is None:
                continue
            candidate = (document.parent / target).resolve(strict=False)
            if not within(root.resolve(), candidate):
                # Core docs may intentionally point to a local private checkout.
                continue
            relative = candidate.relative_to(root.resolve())
            if relative.parts and relative.parts[0] in PRIVATE_TOP_LEVEL:
                continue
            if candidate not in optional and not candidate.exists():
                errors.append(
                    f"[docs] dead relative link: {relative_path(root, document)} -> {target}"
                )
    return scanned


def audit(root: Path) -> dict:
    root = root.resolve()
    errors: list[str] = []
    warnings: list[str] = []
    data = load_manifest(root, errors, warnings)
    manifest_summary = {"manifest_project_skills": 0, "source_skills": 0, "manifest_paths": []}
    optional = set()
    if data is not None:
        optional = {root / item["detect"] for item in data.get("components", [])
                    if isinstance(item, dict) and item.get("kind") == "project-skill"
                    and item.get("required") is False and isinstance(item.get("name"), str)
                    and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", item["name"])
                    and item.get("detect") == f".dsh/skills/{item['name']}/SKILL.md"}
        manifest_summary = audit_manifest(root, data, errors, warnings, optional)
    documents_scanned = audit_links(root, errors, warnings, optional)
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "root": ".",
        "manifest": MANIFEST_REL.as_posix(),
        "documents_scanned": documents_scanned,
        **manifest_summary,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AOS 框架一致性审计（只读）")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="AOS 根目录")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(argv)
    result = audit(Path(args.root).expanduser())
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"AOS audit: {'ok' if result['ok'] else 'failed'}")
        for message in result["errors"] + result["warnings"]:
            print(message)
        print(f"errors={len(result['errors'])} warnings={len(result['warnings'])}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
