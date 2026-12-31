"""Offline task handoff tests. Only synthetic project cards and repositories."""
import concurrent.futures
import json
import shutil
import subprocess
import sys
import unittest

import test_orca_integration as fixtures


class TaskTests(unittest.TestCase):
    git = classmethod(fixtures.IntegrationTest.git.__func__)

    @classmethod
    def setUpClass(cls):
        fixtures.IntegrationTest.setUpClass.__func__(cls)
        for name in ("aos_context.py", "aos_memory.py", "aos_tasks.py"):
            shutil.copyfile(fixtures.SCRIPTS / name, cls.root / "scripts" / name)
        cls.card = cls.root / "04_MEMORY/project/proj_sample.md"
        cls.model = cls.root / cls.rows[2]["path"]
        cls.tool = cls.root / "scripts/aos_tasks.py"

    def setUp(self):
        fixtures.write(self.card, "# PRIVATE_CANARY\r\n普通提及 aos-tasks 保留。\n")
        self.token = self.run_cli("list")["version"]

    def run_cli(self, *args, cwd=None, data=None, status=0):
        proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", self.tool, *args],
                              cwd=cwd or self.web, env=self.env, capture_output=True, timeout=45, input=data)
        out = (proc.stdout + proc.stderr).decode("utf-8")
        for unsafe in ("PRIVATE_CANARY", "Traceback", "04_MEMORY"):
            self.assertNotIn(unsafe, out)
        if status is None:
            return proc.returncode
        self.assertEqual(proc.returncode, status, out)
        if status:
            self.assertFalse(proc.stdout)
            return out
        return json.loads(out)

    @staticmethod
    def event(op, key="T1", **fields):
        return json.dumps(dict(op=op, id=key, next="核对实际结果", **fields), ensure_ascii=False).encode()

    def apply(self, op, key="T1", *, cwd=None, fail=False, **fields):
        before = self.card.read_bytes()
        value = self.run_cli("apply", "--expected", self.token, "--reason", "合成验证", "--coordinator",
                             data=self.event(op, key, **fields), cwd=cwd, status=2 if fail else 0)
        if fail:
            self.assertEqual(before, self.card.read_bytes())
            return value
        self.assertNotEqual(value["version"], self.token)
        self.token = value["version"]
        return value["state"]

    def create(self, key="T1", deps=(), level="L3", **kwargs):
        return self.apply("create", key, goal="导出所选数据", level=level,
                          acceptance=["3 条选中导出 3 条", "无勾选保留原行为"], depends=list(deps), **kwargs)

    def start(self, key="T1", folder="src", owner="worker", **kwargs):
        return self.apply("start", key, owner=owner, scope=[folder], **kwargs)

    def review(self, op="accept", revision="rev1", reviewer="auditor", **kwargs):
        return self.apply(op, reviewer=reviewer, revision=revision, review="独立核对输出", **kwargs)

    def test_handoff_and_archive_preserve_markdown(self):
        before = self.card.read_bytes()
        self.assertEqual(self.create(), "planned")
        self.assertEqual(self.start(), "active")
        self.apply("submit", revision="rev1", evidence="3 条通过，未勾选待测")
        self.review(reviewer="WORKER", fail=True)
        self.review(revision="stale", fail=True)
        self.assertEqual(self.review("reject"), "rework")
        self.start()
        self.apply("submit", revision="rev2", evidence="双场景通过")
        self.review(fail=True)
        self.assertEqual(self.review(revision="rev2"), "done")
        self.apply("archive", history="other", fail=True)
        fixtures.write(self.root / "06_LOGS/sample/memory_history.md", "合成归档 T1")
        self.assertEqual(self.apply("archive", history="06_LOGS/sample/memory_history.md"), "archived")
        after = self.card.read_bytes()
        self.assertTrue(after.startswith(before))
        self.assertEqual(after.count(b"<!-- aos-tasks:v1 -->"), 1)
        self.assertEqual(after.decode().count("变更依据"), 8)
        show = self.run_cli("show", "T1", cwd=self.linked)
        self.assertEqual(show["version"], self.token)
        self.assertEqual(show["task"]["reviewer"], "auditor")
        self.assertEqual(self.card.read_bytes(), after)

    def test_checkout_pause_and_scope(self):
        self.create()
        self.start()
        self.apply("wait")
        self.start(owner="other", fail=True)
        self.start(cwd=self.linked, fail=True)
        self.start()
        self.apply("block")
        self.create("T2")
        self.start("T2", "SRC/file.py", fail=True)
        self.apply("pause")
        self.start("T2", "src/file.py")
        self.start(folder="src", cwd=self.linked, fail=True)
        self.start(folder="src2", owner="new", cwd=self.linked)
        self.apply("cancel", fail=True)
        self.apply("cancel", cwd=self.linked)
        self.start(fail=True)

    def test_dependencies_and_repository_binding(self):
        self.create()
        self.create("t1", fail=True)
        self.create("T2", ["missing"], fail=True)
        self.create("T2", ["T2"], fail=True)
        self.create("T2", ["T1"], cwd=self.model)
        self.start("T2", cwd=self.model, fail=True)
        self.start(cwd=self.model, fail=True)
        self.review(fail=True)
        self.start()
        self.apply("submit", revision="rev1", evidence="对照通过")
        self.review()
        self.assertEqual(self.start("T2", cwd=self.model), "active")
        self.assertEqual(self.run_cli("list")["tasks"][1]["repo"], "sample-models")

    def test_invalid_operations_and_paths(self):
        self.create(level="L1", fail=True)
        self.create()
        self.apply("start", unexpected=True, fail=True)
        for name in ("../outside", "C:/temp", "src\\bad", "src/./file", ".GIT/config", "file*", "a/..", "/abs"):
            with self.subTest(name=name):
                self.start(folder=name, fail=True)
        self.apply("archive", history="too early", fail=True)
        self.apply("submit", revision="rev1", evidence="no", fail=True)

    def test_head_changed_since_submission(self):
        self.create(cwd=self.linked)
        self.start(cwd=self.linked)
        self.apply("submit", revision="rev1", evidence="合成", cwd=self.linked)
        self.git(self.linked, "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "new", "--allow-empty")
        self.review(cwd=self.linked, fail=True)
        self.review("reject", cwd=self.linked)

    def test_prior_author_and_stale_evidence_after_transfer(self):
        self.create()
        self.start()
        self.apply("submit", revision="rev1", evidence="旧证据")
        self.apply("pause")
        self.start(owner="worker2")
        task = self.run_cli("show", "T1")["task"]
        self.assertNotIn("evidence", task)
        self.assertEqual(task["owners"], ["worker", "worker2"])
        self.apply("submit", revision="rev1", evidence="新证据")
        self.review(reviewer="worker", fail=True)
        self.review()

    def test_scoped_changes_invalidate_review(self):
        self.create()
        self.start(folder="module")
        file = self.web / "module/check.txt"
        fixtures.write(file, "first")
        self.apply("submit", revision="rev1", evidence="合成")
        fixtures.write(file, "second")
        self.review(fail=True)
        fixtures.write(file, "first")
        self.git(self.web, "add", "--", "module/check.txt")
        self.review(fail=True)
        self.review("reject")
        self.start(folder="module")
        self.apply("submit", revision="rev2", evidence="已核对暂存区")
        fixtures.write(self.web / "outside.txt", "unrelated")
        self.review(revision="rev2")

    def test_no_identity_no_authority_and_stale_version(self):
        self.run_cli("list", cwd=self.root, status=2)
        self.run_cli("list", cwd=self.base, status=2)
        old = self.token
        self.create()
        before = self.card.read_bytes()
        for extra in ([], ["--co"], ["--coordinator"]):
            self.run_cli("apply", "--reason", "测试", "--expected", old if extra == ["--coordinator"]
                         else self.token, *extra, data=self.event("cancel"), status=2)
        self.assertEqual(self.card.read_bytes(), before)
        with fixtures.substitute(self.root / fixtures.SKILL):
            self.run_cli("list", status=2)

    def test_bad_payload_and_oversize_are_atomic(self):
        for invalid in (b'{"op":"x","op":"y"}', b'\xff', b'{}', b'[' * 1100, b' ' * 32769):
            before = self.card.read_bytes()
            self.run_cli("apply", "--coordinator", "--expected", self.token, "--reason", "合成",
                         data=invalid, status=2)
            self.assertEqual(before, self.card.read_bytes())
        fixtures.write(self.card, "x" * 32600)
        self.token = self.run_cli("list")["version"]
        self.create(fail=True)

    def test_damaged_or_future_section_refuses_rewrite(self):
        for marker in ("<!-- aos-tasks:v2 -->", "<!-- /aos-tasks -->", "<!-- aos-tasks:v1 -->"):
            fixtures.write(self.card, "PRIVATE_CANARY\n" + marker)
            self.run_cli("list", status=2)
        fixtures.write(self.card, "PRIVATE_CANARY\n")
        self.token = self.run_cli("list")["version"]
        self.create()
        lines = self.card.read_bytes().decode().splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith('{"T1"'))
        tasks = json.loads(lines[index])
        tasks["t1"] = tasks["T1"]
        lines[index] = json.dumps(tasks)
        fixtures.write(self.card, "\n".join(lines))
        self.run_cli("list", status=2)

    def test_concurrent_writers(self):
        self.create()
        def write(_):
            return self.run_cli("apply", "--expected", self.token, "--reason", "抢占", "--coordinator",
                                data=self.event("start", owner="A", scope=["src"]), status=None)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(write, range(2))), [0, 2])
        self.assertEqual(self.run_cli("show", "T1")["task"]["state"], "active")
        self.assertFalse(self.card.with_suffix(".md.aos-lock").exists())

    def test_general_card_edit_cannot_drop_or_mutate_active_tasks(self):
        self.create()
        before = self.card.read_bytes()
        for proposed, code in ((b"summary only", 2), (before.replace(b"planned", b"cancelled"), 2),
                               (before + b"\nother notes", 0)):
            proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8",
                                   self.tool.with_name("aos_memory.py"), "publish", "--coordinator",
                                   "--expected", self.token, "--reason", "update"],
                                  input=proposed, cwd=self.web, env=self.env, capture_output=True, timeout=45)
            self.assertEqual(proc.returncode, code, proc.stderr)
            if code:
                self.assertEqual(before, self.card.read_bytes())
        self.assertEqual(self.run_cli("show", "T1")["task"]["state"], "planned")

    def test_recover_requires_matching_checkout_and_primary(self):
        self.create()
        self.start(cwd=self.linked)
        old = self.run_cli("show", "T1")["task"]["checkout"]
        self.apply("recover", checkout="wrong", evidence="verified", fail=True)
        self.apply("recover", checkout=old, evidence="verified", cwd=self.linked, fail=True)
        self.assertEqual(self.apply("recover", checkout=old, evidence="已核实旧执行停止"), "paused")
        self.start(owner="new")
        self.assertEqual(self.run_cli("show", "T1")["task"]["owners"], ["worker", "new"])


if __name__ == "__main__":
    unittest.main()
