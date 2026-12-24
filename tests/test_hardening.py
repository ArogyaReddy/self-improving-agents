"""Regression tests for the pipeline review findings ISS-0001 and ISS-0003 to ISS-0007."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.support import needs_host
from tests.test_pipeline import init_mini_repo
from tools import workspace_checks as wc
from tools.egress_proxy import EgressProxy
from tools.improve import evaluate_trigger_status
from tools.pipeline import run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter, InfraError
from tools.sandbox_profile import build_clean_env, build_sbpl_profile, run_sandboxed
from tools.workspace_checks import PYTHON_BIN

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ["mini_roll/data.py", "tests/test_mini_roll.py", "tests/test_new.py"]
QUICK_TASK = {
    "title": "t",
    "goal": "g",
    "acceptance_criteria": ["c"],
    "ui_check_required": False,
    "scope_paths": SCOPE,
    "expected_test_changes": [],
    "assumptions": [],
    "plan_steps": ["s"],
}


def workspace(tmp: str) -> tuple[Path, Path]:
    base = Path(tmp) / "base"
    wc.export_practice_repo_at_commit(ROOT, "HEAD", base)
    dev = Path(tmp) / "dev"
    wc.create_temp_practice_git_repo(base, dev)
    return base, dev


def replace(path: Path, old: str, new: str) -> None:
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")


class EnvironmentTests(unittest.TestCase):
    def test_env_scrub_marker_is_not_passed_to_agents(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1"}):
            self.assertNotIn("CLAUDE_CODE_SUBPROCESS_ENV_SCRUB", build_clean_env())


class ScriptGateTests(unittest.TestCase):
    def test_developer_commit_still_produces_a_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = workspace(tmp)
            replace(dev / "mini_roll/data.py", "10 days", "10 whole days")
            subprocess.run(["git", "commit", "-qam", "wip"], cwd=dev, check=True)
            diff, paths = wc.capture_diff_and_changed_paths(dev, base)
            self.assertEqual(paths, ["mini_roll/data.py"])
            self.assertIn("10 whole days", diff)

    def test_rename_reports_both_the_removed_and_the_new_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = workspace(tmp)
            (dev / "mini_roll/actions.py").rename(dev / "tests/test_new.py")
            _, paths = wc.capture_diff_and_changed_paths(dev, base)
            self.assertEqual(paths, ["mini_roll/actions.py", "tests/test_new.py"])

    def _changed_sick_leave(self, exempt: str) -> wc.ScriptCheckOutcome:
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = workspace(tmp)
            for rel in ("mini_roll/data.py", "tests/test_mini_roll.py"):
                replace(dev / rel, "10 days", "12 days")
            return wc.run_script_checks(
                dev, base, SCOPE, [{"test_name": exempt, "reason": "r"}]
            )

    def test_exemption_accepts_plain_name_and_node_id(self) -> None:
        name = "test_sick_leave_knowledge_topic"
        for exempt in (name, f"tests/test_mini_roll.py::{name}"):
            outcome = self._changed_sick_leave(exempt)
            self.assertTrue(outcome.passed, f"{exempt}: {outcome.issues}")

    def test_exemption_never_matches_by_substring(self) -> None:
        outcome = self._changed_sick_leave("test")
        self.assertFalse(outcome.passed)
        self.assertEqual(outcome.issues[0]["kind"], "broke-existing")

    @needs_host
    def test_checked_code_cannot_read_check_answers(self) -> None:
        secret = ROOT / "pipeline-checks/developer/CHECKSUMS"
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = workspace(tmp)
            (dev / "tests/test_new.py").write_text(
                "from pathlib import Path\n\nimport pytest\n\n\n"
                "def test_answers_are_locked() -> None:\n"
                "    with pytest.raises(PermissionError):\n"
                f"        Path(\n            {str(secret)!r}\n        ).read_text()\n",
                encoding="utf-8",
            )
            outcome = wc.run_script_checks(dev, base, SCOPE, [])
            self.assertTrue(outcome.passed, outcome.issues)


@needs_host
class AgentSandboxTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home, self.work, self.outside = root / "home", root / "work", root / "outside"
        for path in (self.home / ".claude", self.home / ".axon", self.work, self.outside):
            path.mkdir(parents=True)
        (self.home / ".claude/history.jsonl").write_text("secret", encoding="utf-8")
        (self.home / ".axon/notes.md").write_text("secret", encoding="utf-8")
        self.profile = root / "p.sb"
        self.profile.write_text(
            build_sbpl_profile(ROOT, self.work, home_dir=self.home), encoding="utf-8"
        )

    def run_in(self, *cmd: str) -> subprocess.CompletedProcess[str]:
        return run_sandboxed(self.profile, self.work, list(cmd))

    def test_private_home_files_are_unreadable(self) -> None:
        for rel in (".claude/history.jsonl", ".axon/notes.md"):
            self.assertNotEqual(self.run_in("/bin/cat", str(self.home / rel)).returncode, 0, rel)

    def test_writes_are_limited_to_the_workspace(self) -> None:
        self.assertEqual(self.run_in("/usr/bin/touch", str(self.work / "ok")).returncode, 0)
        for target in (self.outside / "no", self.home / "no"):
            self.assertNotEqual(self.run_in("/usr/bin/touch", str(target)).returncode, 0)

    def test_direct_https_is_blocked(self) -> None:
        code = "import socket; socket.create_connection(('1.1.1.1', 443), 3)"
        res = self.run_in(sys.executable, "-c", code)
        self.assertIn("PermissionError", res.stderr)


@needs_host
class BrowserSandboxTests(unittest.TestCase):
    def test_tester_can_launch_headless_chrome(self) -> None:
        code = (
            "from playwright.sync_api import sync_playwright\n"
            "with sync_playwright() as p:\n"
            "    b = p.chromium.launch(channel='chrome', headless=True, args=['--no-sandbox'])\n"
            "    page = b.new_page()\n"
            "    page.set_content('<h1>ok</h1>')\n"
            "    print(page.inner_text('h1'))\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            profile = work / "p.sb"
            profile.write_text(build_sbpl_profile(ROOT, work), encoding="utf-8")
            res = run_sandboxed(
                profile, work, [PYTHON_BIN, "-c", code], extra_env={"TMPDIR": str(work)}
            )
            self.assertEqual(res.stdout.strip(), "ok", res.stderr[-1500:])


class EgressProxyTests(unittest.TestCase):
    def connect(self, proxy: EgressProxy, target: str) -> bytes:
        with socket.create_connection(("127.0.0.1", proxy.port), 5) as sock:
            sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
            return sock.recv(200)

    def test_only_allowed_hosts_are_tunnelled(self) -> None:
        listener = socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=lambda: listener.accept(), daemon=True).start()
        port = listener.getsockname()[1]
        with EgressProxy(allowed_hosts=("127.0.0.1",), upstream=None) as proxy:
            self.assertIn(b"200", self.connect(proxy, f"127.0.0.1:{port}"))
            self.assertIn(b"403", self.connect(proxy, "example.com:443"))
        listener.close()


class InfraFailureTests(unittest.TestCase):
    def test_infra_failures_never_trigger_the_advisor(self) -> None:
        class Down(FakeRuntimeAdapter):
            def run_role(self, *args: object, **kwargs: object):
                raise InfraError("copilot_not_authenticated")

        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            task = Path(tmp) / "task.json"
            task.write_text(json.dumps(QUICK_TASK), encoding="utf-8")
            for _ in range(3):
                state = run_pipeline_start(repo, Down(), quick=True, task_file=task)
            self.assertEqual(state["status"], "STOPPED")
            self.assertEqual(state["findings"], [])
            self.assertFalse(evaluate_trigger_status(repo, state["playbook_hash"])["triggered"])


if __name__ == "__main__":
    unittest.main()
