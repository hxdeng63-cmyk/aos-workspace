#!/usr/bin/env python3
"""Offline C/D regression in separate Git repositories. No live IDE configuration."""
import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import test_orca_integration as fixtures

FLAGS = ["-I", "-S", "-B", "-X", "utf8"]
CONTEXT, SETUP, MEMORY = "aos_context.py", "orca_setup.py", "aos_memory.py"


class WorkspaceTests(unittest.TestCase):
    # Reuse only the sandbox builder. Do not inherit or duplicate the A/B test cases.
    git = classmethod(fixtures.IntegrationTest.git.__func__)

    @classmethod
    def setUpClass(cls):
        fixtures.IntegrationTest.setUpClass.__func__(cls)
        for name in (CONTEXT, SETUP, MEMORY, "render_aos_entries.py"):
            shutil.copyfile(fixtures.SCRIPTS / name, cls.root / "scripts" / name)
        fixtures.write(cls.root / ".dsh/workspace-entry.md", "合成协作约定")
        fixtures.write(cls.linked / "AGENTS.md", "PRIVATE_BRANCH_CANARY")
        fixtures.write(cls.linked / "src/AGENTS.override.md", "PRIVATE_NESTED_CANARY")
        cls.card = cls.root / "04_MEMORY/project/proj_sample.md"
        cls.model = cls.root / cls.rows[2]["path"]
        cls.other = cls.base / "sample-web"
        cls.git(cls.base, "init", "-q", "--template=", str(cls.other))
        fixtures.write(cls.root / "04_MEMORY/user/user_profile.md", "PRIVATE_PROFILE_CANARY")
        fixtures.write(cls.card, "PRIVATE_SAMPLE_CANARY")
        fixtures.write(cls.root / "04_MEMORY/credentials.json", {"id": "FORBIDDEN_CANARY"})

    def invoke(self, folder, script, *args, data=None, extra=None, code=0):
        proc = subprocess.run([sys.executable, *FLAGS, self.root / "scripts" / script, *args],
                              cwd=folder, env={**self.env, **(extra or {})}, timeout=20,
                              input=data, capture_output=True)
        out = (proc.stdout + proc.stderr).decode("utf-8")
        if code is not None:
            self.assertEqual(proc.returncode, code, out)
        self.assertNotIn("CANARY", out)
        self.assertNotIn("Traceback", out)
        return proc.returncode, out

    def select(self, folder, **kwargs):
        return json.loads(self.invoke(folder, CONTEXT, **kwargs)[1])

    def test_scope_and_branch_precedence(self):
        info = self.select(self.linked / "src")
        self.assertEqual((info["project"], info["repository"]), ("sample", "sample-web"))
        self.assertTrue(info["ready"])
        self.assertEqual(info["shared_state"], "read_only_by_default")
        self.assertEqual(info["workspace_rule_candidates"], [
            str(self.linked / "AGENTS.md"), str(self.linked / "src/AGENTS.override.md")])
        self.assertEqual(info["rules_and_memory"]["project_rules"], str(self.web.parent / "AGENTS.md"))
        self.assertEqual(info["rules_and_memory"]["project_memory"], str(self.card))
        self.assertEqual(info["skills"], {"foo": str(self.root / fixtures.SKILL)})
        self.assertNotIn("project_memory", self.select(self.root)["rules_and_memory"])
        other = self.select(self.root / self.rows[3]["path"])
        self.assertNotIn("proj_sample", json.dumps(other))
        self.assertNotEqual(info["rules_and_memory"]["project_memory"],
                            other["rules_and_memory"]["project_memory"])

    def test_unknown_cwd_cannot_borrow_identity(self):
        spoof = {"ORCA_ROOT_PATH": str(self.web), "ORCA_WORKTREE_PATH": str(self.linked),
                 "GIT_DIR": str(self.web / ".git"), "GIT_WORK_TREE": str(self.web)}
        for name in (CONTEXT, SETUP, MEMORY):
            args = ["version"] if name == MEMORY else []
            _, text = self.invoke(self.other, name, *args, extra=spoof, code=2)
            self.assertNotIn("04_MEMORY", text)
            self.assertNotIn(str(self.root), text)
        for name in (CONTEXT, SETUP):
            self.invoke(self.other, name, str(self.web), code=2)
        self.assertFalse(self.select(self.web.parent, code=2)["matched"])

    def test_setup_binds_root_and_checkout(self):
        expected = {"ORCA_ROOT_PATH": str(self.web), "ORCA_WORKTREE_PATH": str(self.linked)}
        self.assertIn("READY", self.invoke(self.linked, SETUP, extra=expected)[1])
        self.invoke(self.linked / "src", SETUP, code=2)
        for key in expected:
            self.invoke(self.linked, SETUP, extra={**expected, key: str(self.model)}, code=2)

    def test_optional_skill_preserves_ready_without_extra_pointers(self):
        path = self.root / fixtures.OPTIONAL_SKILL
        path.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(path.unlink, missing_ok=True)
        with fixtures.substitute(self.root / ".dsh/skill-manifest.json", fixtures.skill_manifest()):
            for state in ("missing", "empty", "linked", "available"):
                path.unlink(missing_ok=True)
                if state == "linked":
                    os.link(self.root / "04_MEMORY/credentials.json", path)
                elif state != "missing":
                    fixtures.write(path, "" if state == "empty" else "# extra")
                with self.subTest(state=state):
                    info = self.select(self.linked)
                    self.assertTrue(info["ready"])
                    self.assertEqual(info["warnings"], [])
                    self.assertEqual(info["optional_missing"], [] if state == "available" else ["extra"])
                    self.assertEqual("extra" in info["skills"], state == "available")
                    if state != "available":
                        self.assertNotIn(str(path), info["skills"].values())
            path.unlink()
            proc = subprocess.run([sys.executable, *FLAGS, self.root / "scripts" / SETUP],
                                  cwd=self.linked, env=self.env, capture_output=True, timeout=20, check=True)
            self.assertEqual(proc.stdout.decode().strip(), "AOS READY sample-web -> sample skills 1")
            self.assertEqual(proc.stderr.decode().strip(), "AOS OPTIONAL extra")

    def test_missing_or_redirected_files_are_not_returned(self):
        for key, path in (("project_memory", self.card), ("protocol", self.root / ".dsh/workspace-entry.md"),
                          ("global_rules", self.root / "AGENTS.md")):
            with fixtures.substitute(path):
                info = self.select(self.linked)
                self.assertFalse(info["ready"])
                self.assertNotIn(key, info["rules_and_memory"])
                self.assertIn("DEGRADED", self.invoke(self.linked, SETUP, code=2)[1])
        with fixtures.substitute(self.root / fixtures.SKILL):
            self.assertEqual(self.select(self.linked)["skills"], {})
            self.assertIn("DEGRADED", self.invoke(self.linked, SETUP, code=2)[1])
        with fixtures.substitute(self.linked / "AGENTS.md"):
            try:
                (self.linked / "AGENTS.md").symlink_to(self.card)
            except OSError as exc:
                self.skipTest(str(exc))
            info = self.select(self.linked)
            self.assertFalse(info["ready"])
            self.assertEqual(info["workspace_rule_candidates"], [])

    def test_read_only_and_ignores_workspace_python(self):
        for file in ("resolve_project.py", "sitecustomize.py", "aos_context.py"):
            fixtures.write(self.linked / file, "raise RuntimeError('DO_NOT_IMPORT')")
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.base.rglob("*")}
        before = snapshot()
        for name in (CONTEXT, SETUP):
            self.invoke(self.linked, name, extra={"PYTHONPATH": str(self.linked)})
        self.assertEqual(snapshot(), before)

    def test_hard_links_never_become_pointers(self):
        source = self.root / "04_MEMORY/credentials.json"
        for dest in (self.linked / "AGENTS.md", self.root / fixtures.SKILL, self.card,
                     self.root / ".dsh/skill-manifest.json", self.root / ".dsh/project-map.json"):
            with self.subTest(file=dest.name), fixtures.substitute(dest):
                os.link(source, dest)
                code = 2 if dest == self.mapping else 0
                response = self.select(self.linked, code=code)
                self.assertFalse(response["ready"])
                self.assertNotIn(str(dest), response.get("rules_and_memory", {}).values())
                self.assertNotIn(str(dest), response.get("workspace_rule_candidates", []))
                self.assertNotIn(str(dest), response.get("skills", {}).values())

    def test_identical_templates_cannot_share_versions_across_projects(self):
        other = self.root / "01_PROJECTS/one/one"
        second = self.root / "04_MEMORY/project/proj_one.md"
        with fixtures.substitute(second, self.card.read_text(encoding="utf-8")):
            self.assertEqual(second.read_bytes(), self.card.read_bytes())
            token = self.invoke(self.linked, MEMORY, "version")[1].strip()
            self.assertNotEqual(token, self.invoke(other, MEMORY, "version")[1].strip())
            self.invoke(other, MEMORY, "publish", "--expected", token, "--reason", "误投",
                        "--coordinator", data=b"incorrect", code=2)
            self.assertEqual(second.read_bytes(), self.card.read_bytes())

    def test_cleanup_warning_preserves_commit_result(self):
        # Inject cleanup failures only into the disposable child, never the real AOS.
        script = self.root / "scripts" / "test_cleanup.py"
        fixtures.write(script, """
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import aos_memory as memory
from unittest.mock import patch
def fail(path, *args, **kwargs):
    print('CLEANUP', path.suffix)
    raise PermissionError('fixture')
path = memory.card()
version = memory.version(path)
with patch.object(Path, 'unlink', fail):
    if len(sys.argv) == 1:
        token = memory.publish(path, version, b'updated', 'ok')
        assert memory.version(path) == token
        print('COMMITTED')
    else:
        with patch.object(memory.os, 'replace', side_effect=PermissionError('failed')):
            try:
                memory.publish(path, version, b'not committed', 'failed')
            except PermissionError:
                assert memory.version(path) == version
                print('UNCHANGED')
""")
        with fixtures.substitute(self.card, "before"):
            for args, wanted, count in (([], "COMMITTED", 1), (["fail"], "UNCHANGED", 2)):
                _, out = self.invoke(self.linked, script.name, *args)
                self.assertIn(wanted, out)
                self.assertEqual(out.count("AOS WARN"), count)
                self.assertEqual(out.count("CLEANUP"), count)
                self.card.with_suffix(".md.aos-lock").unlink()
                for temp in self.card.parent.glob(".aos-card-*"):
                    temp.unlink()

    def test_coordinator_only_and_limits(self):
        before = self.card.read_bytes()
        baseline = self.invoke(self.linked, MEMORY, "version")[1].strip()
        args = ["publish", "--expected", baseline, "--reason", "合成变更"]
        self.invoke(self.linked, MEMORY, *args, data=b"no", code=2)
        self.invoke(self.linked, MEMORY, *args, "--co", data=b"no", code=2)
        self.invoke(self.root, MEMORY, "version", code=2)
        for body in (b"", b"\xff", b"X" * 32768):
            self.invoke(self.linked, MEMORY, *args, "--coordinator", data=body, code=2)
        lock = self.card.with_suffix(".md.aos-lock")
        fixtures.write(lock, "other writer")
        try:
            self.invoke(self.web, MEMORY, *args, "--coordinator", data=b"a", code=2)
            self.assertEqual(lock.read_bytes(), b"other writer")
        finally:
            lock.unlink()
        self.assertEqual(before, self.card.read_bytes())

    def test_two_processes_cannot_overwrite_same_card(self):
        with fixtures.substitute(self.card, "共同基线"):
            baseline = self.invoke(self.linked, MEMORY, "version")[1].strip()
            self.assertEqual(baseline, self.invoke(self.model, MEMORY, "version")[1].strip())
            def update(folder, text):
                return self.invoke(folder, MEMORY, "publish", "--expected", baseline,
                                   "--reason", "合成并发", "--coordinator", data=text.encode(), code=None)
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(update, folder, text) for folder, text in
                           [(self.linked, "网页建议"), (self.model, "模型建议")]]
                results = [f.result() for f in futures]
            self.assertCountEqual([r[0] for r in results], [0, 2])
            winner = next(i for i, (code, _) in enumerate(results) if not code)
            actual = self.card.read_text(encoding="utf-8")
            self.assertEqual(actual, ["网页建议", "模型建议"][winner] + "\n\n<!-- 变更依据 合成并发 -->\n")
            self.assertEqual(results[winner][1].strip(), self.invoke(self.web, MEMORY, "version")[1].strip())
            self.assertEqual(update(self.web, "过时建议")[0], 2)
            self.assertEqual(self.card.read_text(encoding="utf-8"), actual)
            self.assertFalse(self.card.with_suffix(".md.aos-lock").exists())
            self.assertFalse(list(self.card.parent.glob(".aos-card-*")))

    def test_bundle_and_windows_setup_command(self):
        name = "20261228_test"
        self.invoke(self.other, "render_aos_entries.py", name)
        out = self.root / "07_EXPORTS/aos_system" / name
        rule = (out / "codex/AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual((out / "dsh/AGENTS.md").read_text(encoding="utf-8"), rule)
        agy = (out / "antigravity/aos-workspace.md").read_text(encoding="utf-8")
        self.assertTrue(agy.startswith("---\ntrigger: always_on\n"))
        self.assertTrue(agy.endswith(rule))
        self.assertIn("matched 和 ready 均为 true", rule)
        self.assertIn("rules_and_memory.protocol", rule)
        self.assertIn("未就绪", rule)
        self.assertLess(len(agy.encode()), 24000)
        self.assertNotIn("04_MEMORY", rule)
        self.assertIn(str(self.root / "scripts" / CONTEXT), rule)
        setup = (out / "orca/setup-command.txt").read_text(encoding="utf-8").strip()
        self.assertEqual((out / "orca/orca.example.yaml").read_text(encoding="utf-8-sig"),
                         f"scripts:\n  setup: |\n    {setup}\nsetupAgentStartupPolicy: wait-for-setup\n")
        if os.name != "nt":
            self.skipTest("Windows cmd.exe required")
        # Match Windows CALL and propagate the actual exit code to the setup caller.
        runner = self.base / "setup.cmd"
        runner.write_text("@echo off\nchcp 65001 >nul\ncall " + setup + "\nexit /b %errorlevel%\n",
                          encoding="utf-8", newline="\r\n")
        for target, expected in ((self.linked, 0), (self.other, 2)):
            proc = subprocess.run([self.env["COMSPEC"], "/d", "/v:off", "/c", str(runner)],
                                  cwd=target, env=self.env, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode, expected, (proc.stdout, proc.stderr))
            self.assertIn(b"AOS READY" if not expected else b"AOS STOP", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
