#!/usr/bin/env python3
"""Offline enrollment tests using isolated Git repositories and a read-only Orca stub."""
import codecs
from contextlib import contextmanager, ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_orca_integration as fixtures
sys.path.insert(0, str(fixtures.SCRIPTS))
import aos_orca_enroll as tool


@contextmanager
def chdir(path):
    original = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(original)


class EnrollmentTests(unittest.TestCase):
    git = classmethod(fixtures.IntegrationTest.git.__func__)

    @classmethod
    def setUpClass(cls):
        fixtures.IntegrationTest.setUpClass.__func__(cls)
        for script in ("orca_setup.py", "aos_context.py"):
            shutil.copyfile(fixtures.SCRIPTS / script, cls.root / "scripts" / script)
        cls.policy = cls.root / tool.POLICY
        cls.lock = cls.policy.with_suffix(".json.aos-lock")

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(chdir(self.root))
        stack.enter_context(patch.dict(os.environ, self.env, clear=True))
        for module, key in ((tool.launch, "PRIMARY"), (tool.identity, "ROOT"), (tool.entries, "ROOT")):
            stack.enter_context(patch.object(module, key, self.root))
        stack.enter_context(patch.object(tool, "PYTHON", Path(sys.executable).resolve(strict=True)))
        self.initial = {"primary": self.root.as_posix(), "approved": ["sample-root", "one"]}
        fixtures.write(self.policy, self.initial)
        self.before = self.policy.read_bytes()
        repo_id = str(uuid4())
        self.hooks = {"mode": "auto", "setupRunPolicy": "run-by-default",
                      "setupAgentStartupPolicy": "wait-for-setup",
                      "scripts": {"setup": tool.entries.commands()[1], "archive": "NEVER_EXECUTE"}}
        self.repo = {"id": repo_id, "path": self.web.as_posix(), "kind": "git", "hookSettings": self.hooks}
        self.repos = [self.repo]
        self.tree = {"id": repo_id + "::" + self.web.as_posix(), "path": self.web.as_posix(),
                     "repoId": repo_id, "hostId": "local", "isMainWorktree": True}
        self.orca = stack.enter_context(patch.object(tool.launch, "orca", side_effect=self.fake_orca))

    def fake_orca(self, *args):
        if args == ("repo", "list"):
            return {"repos": self.repos}
        self.assertEqual(args, ("worktree", "show", "--worktree", f"path:{self.web}"))
        return {"worktree": self.tree}

    def invoke(self, repo="sample-web", *, apply=True, success=False):
        stream = StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            code = tool.main(["--repo", repo] + (["--apply"] if apply else []))
        result = stream.getvalue()
        self.assertEqual(code, 0 if success else 2, result)
        self.assertNotIn("NEVER_EXECUTE", result)
        self.assertNotIn(str(self.root), result)
        if not success:
            self.assertIn("STOP", result)
        return result

    def assert_intact(self):
        self.assertEqual(self.policy.read_bytes(), self.before)
        self.assertFalse(self.lock.exists())
        self.assertEqual(list(self.policy.parent.glob(".aos-enroll-*")), [])

    def test_preview_apply_and_repeat(self):
        snapshot = lambda: {p: p.stat().st_mtime_ns for p in self.base.rglob("*")}
        initial = snapshot()
        self.assertEqual(self.invoke(apply=False, success=True), "WOULD APPROVE sample-web\n")
        self.assertEqual(snapshot(), initial)
        self.assert_intact()
        self.assertEqual(self.invoke(success=True), "APPROVED sample-web\n")
        content = self.policy.read_bytes()
        self.assertTrue(content.startswith(codecs.BOM_UTF8))
        self.assertEqual(json.loads(content.decode("utf-8-sig")),
                         {**self.initial, "approved": [*self.initial["approved"], "sample-web"]})
        self.assertEqual(tool.launch.approved_mapping()[self.web], self.rows[1])
        after = snapshot()
        self.assertEqual(self.invoke(success=True), "ALREADY APPROVED sample-web\n")
        self.assertEqual(snapshot(), after)
        self.assertFalse(self.lock.exists())

    def test_refuse_other_directory_or_nonproject(self):
        for folder in (self.web, self.linked, self.root / "scripts"):
            with self.subTest(folder=folder), chdir(folder):
                self.invoke()
        for repo in ("sample-root", "unknown", "sample", "SAMPLE-WEB"):
            with self.subTest(repo=repo):
                self.invoke(repo)
        with patch.object(tool, "PYTHON", self.root / "python.exe"):
            self.invoke()
        self.orca.assert_not_called()
        self.assert_intact()

    def test_invalid_or_missing_policy_never_initialized(self):
        for value in (None, {**self.initial, "primary": str(self.web)},
                      {**self.initial, "approved": ["one", "one"]},
                      {**self.initial, "approved": ["unmapped"]}, {**self.initial, "extra": True}):
            with self.subTest(value=value), fixtures.substitute(self.policy, value):
                self.invoke()
                self.assertEqual(self.policy.exists(), value is not None)
        self.orca.assert_not_called()
        self.assert_intact()

    def test_missing_or_ambiguous_orca_registration(self):
        for rows in ([], [self.repo, {**self.repo, "id": str(uuid4())}],
                     [self.repo, {**self.repo, "path": str(self.linked)}],
                     [{**self.repo, "path": str(self.linked)}], [{**self.repo, "kind": "folder"}]):
            self.repos = rows
            self.invoke()
        for key, value in (("repoId", str(uuid4())), ("isMainWorktree", False),
                           ("hostId", "ssh:other"), ("path", str(self.linked))):
            self.repos = [self.repo]
            with self.subTest(key=key), patch.dict(self.tree, {key: value}):
                self.invoke()
        self.assert_intact()

    def test_hook_must_match_exactly(self):
        setup = self.hooks["scripts"]["setup"]
        for key, value in (("mode", "manual"), ("scripts", None),
                           ("scripts", {"setup": setup + " & NEVER_EXECUTE"}),
                           ("scripts", {"setup": setup.replace("-I -S ", "")}),
                           ("scripts", {"setup": setup.replace(str(self.root), str(self.linked))}),
                           ("setupRunPolicy", "skip"), ("setupAgentStartupPolicy", "start-now")):
            with self.subTest(key=key), patch.dict(self.hooks, {key: value}):
                self.invoke()
        self.assert_intact()

    def test_block_degraded_context_and_failed_or_wrong_setup(self):
        with fixtures.substitute(self.root / "04_MEMORY/project/proj_sample.md"):
            self.invoke()
        for text in ("print('AOS READY sample-web -> sample skills 1')\nraise SystemExit(2)\n",
                     "print('AOS READY another -> sample skills 1')\n"):
            with fixtures.substitute(self.root / "scripts/orca_setup.py", text):
                self.invoke()
        self.assert_intact()

    def test_timeout_never_retried(self):
        self.orca.side_effect = subprocess.TimeoutExpired("repo list", 1)
        self.invoke()
        self.orca.assert_called_once_with("repo", "list")
        self.assert_intact()

    def test_busy_lock_preserved(self):
        fixtures.write(self.lock, "other owner")
        self.addCleanup(self.lock.unlink, missing_ok=True)
        self.invoke()
        self.assertEqual(self.lock.read_text(), "other owner")
        self.assertEqual(self.policy.read_bytes(), self.before)

    def test_concurrent_change_is_never_overwritten(self):
        for path in (self.mapping, self.policy):
            with self.subTest(path=path), fixtures.substitute(path, json.loads(path.read_text(encoding="utf-8-sig"))):
                changed = path.read_bytes() + b"\n"
                with patch.object(tool.os, "fsync", side_effect=lambda _: path.write_bytes(changed)):
                    self.invoke()
                self.assertEqual(path.read_bytes(), changed)
            self.assert_intact()

    def test_failed_replace_leaves_no_residue(self):
        with patch.object(tool.os, "replace", side_effect=PermissionError) as replace:
            self.invoke()
            replace.assert_called_once()
        self.assert_intact()


if __name__ == "__main__":
    unittest.main()
