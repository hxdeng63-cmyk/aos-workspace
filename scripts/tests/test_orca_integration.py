#!/usr/bin/env python3
"""离线黑盒回归。运行 python -B -X utf8 scripts/tests/test_orca_integration.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from datetime import date
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
RESOLVE = "resolve_project.py"
CHECK = "check_orca_integration.py"
SKILL = ".dsh/skills/foo/SKILL.md"
OPTIONAL_SKILL = ".dsh/skills/extra/SKILL.md"


def skill_manifest():
    return {"components": [
        {"name": "foo", "kind": "project-skill", "detect": SKILL},
        {"name": "extra", "kind": "project-skill", "detect": OPTIONAL_SKILL, "required": False}]}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    path.write_text(value, encoding="utf-8-sig" if path.suffix == ".json" else "utf-8")


@contextmanager
def substitute(path, value=None):
    original = path.with_name(path.name + ".saved")
    path.rename(original)
    try:
        if value is not None:
            write(path, value)
        yield
    finally:
        path.unlink(missing_ok=True)
        original.rename(path)


class IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = SCRIPTS.parent / "05_CACHE" / "aos_system" / date.today().strftime("%Y%m%d")
        if cache.resolve() != cache:
            raise RuntimeError(f"缓存目录重定向 {cache}")
        cache.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=cache, prefix="orca-ab-")
        cls.base = Path(tmp.name)
        if cls.base.resolve().parent != cache:
            raise RuntimeError(f"临时目录越界 {cls.base}")
        cls.addClassCleanup(tmp.cleanup)
        cls.root = cls.base / "合成 AOS"
        home = str(cls.base)
        cls.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATHEXT", "COMSPEC") if k in os.environ}
        # Pin the fixture builder too, independent of the command under test.
        binary = "git.exe" if os.name == "nt" else "git"
        folders = (Path(p.strip('"')) for p in os.get_exec_path())
        cls.git_binary = next((p / binary).resolve(strict=True) for p in folders
                              if p.is_absolute() and p.resolve() != Path.cwd().resolve()
                              and (p / binary).is_file() and os.access(p / binary, os.X_OK))
        cls.env.update(PATH=str(cls.git_binary.parent), HOME=home, USERPROFILE=home,
                       TMP=home, TEMP=home, TMPDIR=home, GIT_CEILING_DIRECTORIES=home,
                       GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                       GIT_ALLOW_PROTOCOL="file")
        # 即使被测脚本清除了 GIT_*，也不得上溯到缓存目录外的真实仓库。
        write(cls.base / ".git", "gitdir: ./no-such-repo\n")
        for script in (RESOLVE, CHECK):
            dest = cls.root / "scripts" / script
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SCRIPTS / script, dest)

        cls.rows = [{"id": "sample-root", "project": "aos", "path": "."}]
        for repo, project in (("sample-web", "sample"), ("sample-models", "sample"), ("one", "one"),
                              ("two", "two"), ("demo-app", "demo-app")):
            cls.rows.append({"id": repo, "project": project, "path": f"01_PROJECTS/{project}/{repo}"})
            write(cls.root / "01_PROJECTS" / project / "AGENTS.md", "# 项目规则\n运行命令 `python -V`")
            write(cls.root / "04_MEMORY/project" / f"proj_{project.replace('-', '_')}.md", "# 项目卡")
        cls.mapping = cls.root / ".dsh/project-map.json"
        write(cls.mapping, {"version": 1, "repositories": cls.rows})
        write(cls.root / "AGENTS.md", "# AOS")
        write(cls.root / ".dsh/workspace-entry.md", "# fixture")
        write(cls.root / "04_MEMORY/user/user_profile.md", "# 合成用户")
        write(cls.root / SKILL, "# foo")
        write(cls.root / ".dsh/skill-manifest.json", {"components": [
            {"name": "foo", "kind": "project-skill", "detect": SKILL}]})
        for row in cls.rows:
            cls.git(cls.base, "init", "-q", "--template=", "-b", "main", str(cls.root / row["path"]))
        cls.web = cls.root / cls.rows[1]["path"]
        cls.git(cls.web, "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                "commit", "-qm", "fixture", "--allow-empty")
        cls.linked = cls.base / "外部 worktree"
        cls.git(cls.web, "worktree", "add", "-q", "--detach", str(cls.linked), "HEAD")
        (cls.linked / "src").mkdir()

    @classmethod
    def git(cls, cwd, *args):
        subprocess.run([cls.git_binary, *args], cwd=cwd, env=cls.env, check=True, timeout=20)

    def cli(self, script, target, *, success=True, **env):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", self.root / "scripts" / script,
                                 "--json", target], cwd=self.base, env={**self.env, **env},
                                capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode == 0, success, result.stderr or result.stdout)
        self.assertTrue(result.stdout, result.stderr)
        return json.loads(result.stdout)

    def reject(self, target):
        for script in (RESOLVE, CHECK):
            with self.subTest(script=script, target=target):
                data = self.cli(script, target, success=False)
                self.assertFalse(data["ok"])
                self.assertIsNone(data.get("project"))
                self.assertFalse({"repository", "files", "skills", "workspace"} & data.keys())
                self.assertNotIn("04_MEMORY", json.dumps(data))

    def test_six_repositories_five_projects(self):
        for row in self.rows:
            with self.subTest(repo=row["id"]):
                target = self.root / row["path"]
                data = self.cli(RESOLVE, target)
                self.assertEqual((data["repository"], data["project"]), (row["id"], row["project"]))
                self.assertEqual(Path(data["workspace"]), target)
                self.assertIs(data["primary"], True)

    def test_all_workspaces_and_shared_project_card(self):
        items = self.cli(CHECK, "--all")["workspaces"]
        self.assertCountEqual([Path(item["workspace"]) for item in items],
                              [self.root / row["path"] for row in self.rows] + [self.linked])
        self.assertEqual(sum(item["primary"] for item in items), 6)
        sample = [item for item in items if item["project"] == "sample"]
        self.assertCountEqual([item["repository"] for item in sample], ["sample-web", "sample-web", "sample-models"])
        for item in sample:
            self.assertEqual(item["files"]["project_memory"], {"ok": True, "path": "04_MEMORY/project/proj_sample.md"})
        for item in items:
            self.assertEqual((item["context_loading"], item["native_discovery"]), ("not_tested", "not_tested"))
            if item["project"] == "aos":
                self.assertNotIn("project_memory", item["files"])

    def test_linked_subdirectory_ignores_inherited_git_context(self):
        for script in (RESOLVE, CHECK):
            data = self.cli(script, self.linked / "src", GIT_DIR=str(self.root / ".git"),
                            GIT_COMMON_DIR=str(self.root / ".git"), GIT_WORK_TREE=str(self.root),
                            GIT_CONFIG_COUNT="1", GIT_CONFIG_VALUE_0="invalid")
            self.assertEqual((data["repository"], data["project"]), ("sample-web", "sample"))
            self.assertEqual(Path(data["workspace"]), self.linked)
            self.assertIs(data["primary"], False)

    def test_git_comes_from_path_even_with_cwd_placeholder(self):
        placeholder = self.base / "git.exe"
        placeholder.touch(exist_ok=False)
        self.addCleanup(placeholder.unlink)
        self.assertEqual(self.cli(RESOLVE, self.web)["repository"], "sample-web")

    def test_redirected_worktree_backpointer(self):
        pointer = (self.linked / ".git").read_text(encoding="utf-8").strip()
        admin = Path(pointer.removeprefix("gitdir: ")).resolve(strict=True)
        self.assertEqual(admin.parent, self.web / ".git/worktrees")
        back = admin / "gitdir"
        with substitute(back):
            try:
                back.symlink_to("gitdir.saved")
            except (NotImplementedError, OSError) as exc:
                self.skipTest(f"无法创建合成文件符号链接 {exc}")
            self.reject(self.linked)

    def test_unregistered_and_non_repository_targets(self):
        clone = self.base / "sample-web"
        self.git(self.base, "clone", "-q", "--local", "--no-hardlinks", str(self.web), str(clone))
        nested = self.web / "nested"
        self.git(self.web, "init", "-q", str(nested))
        forged = self.base / "forged"
        write(forged / ".git", (self.linked / ".git").read_text(encoding="utf-8"))
        for target in (clone, nested, forged, self.base, self.root / "01_PROJECTS/sample",
                       self.root / "AGENTS.md", self.base / "absent"):
            self.reject(target)

    def test_missing_or_broken_inner_git_never_falls_back_to_aos(self):
        for replacement in (None, "gitdir: ./missing\n"):
            with substitute(self.web / ".git", replacement):
                self.reject(self.web)

    def test_swapped_registered_worktree_pointers(self):
        other = self.base / "second"
        self.git(self.web, "worktree", "add", "-q", "--detach", str(other), "HEAD")
        self.addCleanup(self.git, self.web, "worktree", "remove", str(other))
        first, second = self.linked / ".git", other / ".git"
        a, b = first.read_text(encoding="utf-8"), second.read_text(encoding="utf-8")
        with substitute(first, b), substitute(second, a):
            self.reject(self.linked)
            self.reject(other)
            self.cli(CHECK, "--all", success=False)

    def test_invalid_mapping(self):
        for extra in ({"id": "duplicate-path", "project": "sample", "path": self.rows[1]["path"]},
                      {"id": "sample-web", "project": "sample", "path": "another"},
                      {"id": "escape", "project": "sample", "path": "../sample-web"}):
            with substitute(self.mapping, {"version": 1, "repositories": self.rows + [extra]}):
                self.reject(self.web)
        with substitute(self.mapping, '{"version":1,"version":1,"repositories":' + json.dumps(self.rows) + '}'):
            self.reject(self.web)

    def test_broken_resources_fail_check_only(self):
        for relative in ("AGENTS.md", ".dsh/workspace-entry.md", "01_PROJECTS/sample/AGENTS.md", "04_MEMORY/project/proj_sample.md",
                         "04_MEMORY/user/user_profile.md", ".dsh/skill-manifest.json", SKILL):
            with self.subTest(resource=relative), substitute(self.root / relative):
                self.assertEqual(self.cli(RESOLVE, self.linked)["project"], "sample")
                self.cli(CHECK, self.linked, success=False)
        with substitute(self.root / SKILL, ""):
            self.cli(CHECK, "--all", success=False)
        write(self.base / "external.md", "# unrelated")
        unsafe = {"name": "foo", "kind": "project-skill", "detect": "../external.md"}
        with substitute(self.root / ".dsh/skill-manifest.json", {"components": [unsafe]}):
            self.cli(CHECK, self.linked, success=False)

    def test_optional_skill_and_required_skill_are_independent(self):
        with substitute(self.root / ".dsh/skill-manifest.json", skill_manifest()):
            data = self.cli(CHECK, self.linked)
            self.assertEqual(data["optional_missing"], ["extra"])
            self.assertEqual(set(data["skills"]), {"foo"})
            self.assertEqual(data["issues"], [])
            self.assertNotIn(OPTIONAL_SKILL, json.dumps(data))
            with substitute(self.root / SKILL):
                data = self.cli(CHECK, self.linked, success=False)
                self.assertFalse(data["skills_ok"])
                self.assertEqual(data["optional_missing"], ["extra"])
                self.assertEqual(data["skills"], {})

    def test_malformed_optional_declarations_fail_closed(self):
        for change in ({"required": "false"}, {"required": 0}, {"required": None},
                       {"detect": "../outside"}, {"name": "FOO", "detect": ".dsh/skills/FOO/SKILL.md"}):
            manifest = skill_manifest()
            manifest["components"][1].update(change)
            with self.subTest(change=change), substitute(self.root / ".dsh/skill-manifest.json", manifest):
                data = self.cli(CHECK, self.linked, success=False)
                self.assertEqual(data["skills"], {})
                self.assertEqual(data["optional_missing"], [])
        with substitute(self.root / ".dsh/skill-manifest.json", {"components": []}):
            self.cli(CHECK, self.linked, success=False)

    def test_read_only(self):
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.base.rglob("*")}

        before = snapshot()
        self.cli(RESOLVE, self.linked)
        self.cli(CHECK, "--all")
        self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
