#!/usr/bin/env python3
"""Offline two-step launch regressions. Orca is mocked, Git and both checks are real."""
from contextlib import redirect_stderr, redirect_stdout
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
import orca_checked_launch as tool


class CheckedLaunchTests(unittest.TestCase):
    git = classmethod(fixtures.IntegrationTest.git.__func__)

    @classmethod
    def setUpClass(cls):
        fixtures.IntegrationTest.setUpClass.__func__(cls)
        for script in ("orca_setup.py", "aos_context.py"):
            shutil.copyfile(fixtures.SCRIPTS / script, cls.root / "scripts" / script)
        fixtures.write(cls.root / ".dsh/workspace-entry.md", "# fixture")
        cls.policy = cls.root / ".dsh/orca-launch.local.json"
        fixtures.write(cls.policy, {"primary": str(cls.root), "approved": [r["id"] for r in cls.rows]})
        cls.repos = [{"id": str(uuid4()), "path": (cls.root / row["path"]).as_posix(),
                      "kind": "git"} for row in cls.rows]

    def setUp(self):
        for change in (patch.object(tool, "PRIMARY", self.root),
                       patch.object(tool.identity, "ROOT", self.root),
                       patch.dict(os.environ, self.env, clear=True)):
            change.start()
            self.addCleanup(change.stop)
        self.calls = []
        self.tree = None
        self.fault = None
        self.workspace = self.base / ("new tree " + uuid4().hex)
        self.params = ["--repo", "sample-web", "--name", "demo", "--prompt", "PRIVATE_TASK"]

    def record(self, repo, path, primary):
        return {"id": repo["id"] + "::" + path.as_posix(), "repoId": repo["id"],
                "hostId": "local", "isMainWorktree": primary, "path": path.as_posix(),
                "instanceId": str(uuid4()), "displayName": "demo"}

    def fake_orca(self, *args):
        command = args[:2]
        self.calls.append(command)
        if command == ("repo", "list"):
            return {"repos": self.repos}
        if command == ("worktree", "show"):
            if args[3].startswith("path:"):
                path = Path(args[3][5:])
                repo = next(r for r in self.repos if Path(r["path"]) == path)
                meta = self.record(repo, path, True)
                if self.fault == "repo":
                    meta["repoId"] = str(uuid4())
                return {"worktree": meta}
            self.assertEqual(args[3], "id:" + self.tree["id"])
            meta = dict(self.tree)
            if self.fault == "swap":
                meta["instanceId"] = str(uuid4())
            if self.fault == "rename":
                meta["displayName"] = "other"
            meta["address"] = {"environment": "local",
                               "worktree": "identity:wt2:local:" + meta["instanceId"]}
            if self.fault == "address":
                meta["address"]["worktree"] = "identity:wt2:local:" + str(uuid4())
            return {"worktree": meta}
        if command == ("agent", "installed"):
            return {"agents": [{"id": "codex", "default": True}]}
        if command == ("worktree", "create"):
            self.assertEqual(args[2:], ("--repo", "id:" + self.repos[1]["id"], "--name", "demo",
                                        "--no-parent", "--setup", "skip"))
            if self.fault == "create_timeout":
                raise subprocess.TimeoutExpired("create", 1)
            if self.fault == "old":
                self.workspace = self.linked
            else:
                self.git(self.web, "worktree", "add", "-q", "--detach", str(self.workspace), "HEAD")
            self.tree = self.record(self.repos[1], self.workspace, False)
            self.tree["head"] = tool.identity.git(self.workspace, "rev-parse", "HEAD").strip()
            if self.fault == "degraded":
                fixtures.write(self.workspace / "AGENTS.md", "")
            if self.fault == "head":
                self.tree["head"] = "0" * 40
            if self.fault == "remote":
                self.tree["hostId"] = "ssh:other"
            if self.fault == "id":
                self.tree["id"] += "-other"
            return {"worktree": self.tree}
        target = "identity:wt2:local:" + self.tree["instanceId"]
        if command == ("agent", "list"):
            self.assertEqual(args[2:], ("--worktree", target))
            if self.fault == "late_degraded":
                fixtures.write(self.workspace / "AGENTS.md", "")
            if self.fault == "late_head":
                self.git(self.workspace, "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                         "commit", "-qm", "changed while waiting", "--allow-empty")
            hosts = {"mixed": ["local", "remote"], "malformed": "local"}.get(self.fault, ["local"])
            return {"agents": [{"id": "busy"}] if self.fault == "busy" else [],
                    "truncated": self.fault == "truncated",
                    "hostScope": {"hostIds": hosts, "omittedHostIds": []}}
        self.assertEqual(command, ("agent", "launch"))
        self.assertEqual(args[2:], ("--agent", "codex", "--worktree", target, "--prompt", "PRIVATE_TASK"))
        if self.fault == "launch_timeout":
            raise subprocess.TimeoutExpired("launch", 1)
        return {"worktreeId": self.tree["id"], "outcome": {"kind": "structured", "handle": "fixture"},
                "prompt": {"outcome": "journaled"}}

    def invoke(self, args=None, *, success=False):
        stream = StringIO()
        with patch.object(tool, "orca", side_effect=self.fake_orca), redirect_stdout(stream), redirect_stderr(stream):
            code = tool.main(self.params if args is None else args)
        result = stream.getvalue()
        self.assertNotIn("PRIVATE_TASK", result)
        self.assertEqual(code, 0 if success else 2, result)
        return result

    def test_check_all_read_only(self):
        snapshot = lambda: {p: p.stat().st_mtime_ns for p in self.base.rglob("*")}
        before = snapshot()
        self.assertEqual(self.invoke(["--check"], success=True).count("CHECK OK"), 6)
        self.assertEqual(self.calls, [("repo", "list")] + [("worktree", "show")] * 6)
        self.assertEqual(snapshot(), before)

    def test_create_then_setup_and_launch(self):
        os.environ.update(ORCA_ENVIRONMENT="other", ORCA_ROOT_PATH=str(self.root),
                          ORCA_WORKTREE_PATH=str(self.linked), GIT_DIR=str(self.root / ".git"))
        with patch.object(tool, "run_primary", wraps=tool.run_primary) as run:
            self.assertIn("LAUNCHED codex fixture", self.invoke(success=True))
        self.assertEqual([c.args for c in run.call_args_list],
                         [("aos_context.py", self.web, self.web), ("orca_setup.py", self.web, self.workspace),
                          ("aos_context.py", self.web, self.workspace),
                          ("aos_context.py", self.web, self.workspace)])
        self.assertEqual(self.calls[-2:], [("agent", "list"), ("agent", "launch")])
        self.assertTrue(self.workspace.is_dir())

    def test_invalid_repo_never_creates(self):
        self.invoke(["--repo", "other", "--name", "demo"])
        self.fault = "repo"
        self.invoke()
        self.assertNotIn(("worktree", "create"), self.calls)

    def test_mapping_is_not_launch_permission(self):
        ids = [row["id"] for row in self.rows]
        for policy in (None, {"primary": str(self.web), "approved": ids},
                       {"primary": str(self.root), "approved": []},
                       {"primary": str(self.root), "approved": "sample-web"},
                       {"primary": str(self.root), "approved": ids, "extra": True},
                       {"primary": str(self.root), "approved": [i for i in ids if i != "sample-web"]},
                       {"primary": str(self.root), "approved": ids + ids[:1]},
                       {"primary": str(self.root), "approved": ids + ["extra"]}):
            with self.subTest(policy=policy), fixtures.substitute(self.policy, policy):
                self.invoke()
                self.assertEqual(self.calls, [])

    def test_valid_mapping_superset_does_not_grant_launch(self):
        extra = {"id": "unapproved", "project": "unapproved", "path": "01_PROJECTS/unapproved"}
        with fixtures.substitute(self.mapping, {"version": 1, "repositories": self.rows + [extra]}):
            report = self.invoke(["--check"], success=True)
            self.assertEqual(report.count("CHECK OK"), 6)
            self.assertIn("CHECK EXCLUDED unapproved", report)
            self.assertEqual(self.calls, [("repo", "list")] + [("worktree", "show")] * 6)
            self.calls.clear()
            self.invoke(["--check", "--repo", "unapproved"])
            self.invoke(["--repo", "unapproved", "--name", "demo"])
            self.assertEqual(self.calls, [])
            self.assertIn("LAUNCHED", self.invoke(success=True))
            self.assertEqual(self.calls.count(("worktree", "create")), 1)

    def test_revoked_approval_before_launch(self):
        current = tool.ready
        def revoke(main, workspace, row):
            result = current(main, workspace, row)
            if self.calls[-1] == ("agent", "list"):
                fixtures.write(self.policy, {"primary": str(self.root), "approved": ["sample-root"]})
            return result
        policy = json.loads(self.policy.read_text(encoding="utf-8-sig"))
        with fixtures.substitute(self.policy, policy), patch.object(tool, "ready", side_effect=revoke):
            self.invoke()
        self.assertEqual(self.calls[-1], ("agent", "list"))
        self.assertNotIn(("agent", "launch"), self.calls)

    def test_optional_skill_does_not_block_launch(self):
        with fixtures.substitute(self.root / ".dsh/skill-manifest.json", fixtures.skill_manifest()):
            outcome = self.invoke(success=True)
            self.assertIn("AOS OPTIONAL sample-web extra", outcome)
            self.assertIn("LAUNCHED", outcome)
            self.assertEqual(self.calls.count(("agent", "launch")), 1)
            self.calls.clear()
            with fixtures.substitute(self.root / fixtures.SKILL):
                self.invoke()
                self.assertNotIn(("worktree", "create"), self.calls)

    def test_failures_do_not_launch_or_cleanup(self):
        for fault in ("create_timeout", "old", "id", "remote", "head", "degraded", "swap", "rename",
                      "address", "busy", "truncated", "mixed", "malformed", "late_head", "late_degraded"):
            with self.subTest(fault=fault):
                self.calls.clear()
                self.workspace = self.base / ("new tree " + uuid4().hex)
                self.fault = fault
                self.invoke()
                self.assertEqual(self.calls.count(("worktree", "create")), 1)
                self.assertNotIn(("agent", "launch"), self.calls)
                if fault != "create_timeout":
                    self.assertTrue(self.workspace.is_dir())

    def test_ready_rejects_incomplete_or_spoofed_context(self):
        baseline = tool.run_primary("aos_context.py", self.web, self.linked)
        for field in ("protocol", "global_rules", "preferences", "project_rules", "project_memory",
                      "empty_skills", "wrong_skill", "warning", "missing_warnings", "optional_missing",
                      "wrong_optional"):
            with self.subTest(field=field):
                data = json.loads(baseline)
                if field == "empty_skills":
                    data["skills"] = {}
                elif field == "wrong_skill":
                    data["skills"]["foo"] = str(self.linked / "SKILL.md")
                elif field == "warning":
                    data["warnings"] = ["degraded"]
                elif field == "missing_warnings":
                    del data["warnings"]
                elif field == "optional_missing":
                    del data["optional_missing"]
                elif field == "wrong_optional":
                    data["optional_missing"] = ["foo"]
                else:
                    del data["rules_and_memory"][field]
                with patch.object(tool, "run_primary", return_value=json.dumps(data)):
                    with self.assertRaises(tool.CheckError):
                        tool.ready(self.web, self.linked, self.rows[1])

    def test_nonzero_exit_rejects_even_ready_text(self):
        with fixtures.substitute(self.root / "scripts/orca_setup.py",
                                 "print('AOS READY sample-web -> sample skills 1')\nraise SystemExit(2)\n"):
            self.assertIn("退出码 2", self.invoke())
        self.assertNotIn(("agent", "launch"), self.calls)

    def test_lost_launch_receipt_never_retries(self):
        self.fault = "launch_timeout"
        self.invoke()
        self.assertEqual(self.calls.count(("agent", "launch")), 1)
        self.assertTrue(self.workspace.is_dir())

    def test_binary_host_and_environment_pinned(self):
        os.environ.update(ORCA_PAIRING_CODE="private", ORCA_ENVIRONMENT="other", NODE_OPTIONS="ignored")
        response = subprocess.CompletedProcess([], 0, json.dumps({"ok": True, "result": {}}).encode())
        with patch.object(tool, "ORCA", self.git_binary), patch.object(subprocess, "run", return_value=response) as run:
            tool.orca("repo", "list")
        self.assertEqual(run.call_args.args[0], [str(self.git_binary), "repo", "list",
                                                "--environment", "local", "--json"])
        env = run.call_args.kwargs["env"]
        self.assertFalse({"ORCA_PAIRING_CODE", "ORCA_ENVIRONMENT", "NODE_OPTIONS"} & env.keys())


if __name__ == "__main__":
    unittest.main()
