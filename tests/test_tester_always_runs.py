"""Run A: the Tester now runs after every passing Reviewer, for every target and mode."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.support import needs_host
from tests.test_pipeline import init_mini_repo
from tests.test_project_run import small_js_repo
from tests.test_self_change import git, small_repo
from tools.pipeline import run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter

OK = {"passed": True, "summary": "ok", "issues": []}
FAIL = {
    "passed": False,
    "summary": "no",
    "issues": [{"kind": "missed-requirement", "message": "m", "location": "x"}],
}


def non_web_data_edit(work: Path, call: int, resume: bool) -> dict[str, Any]:
    data_py = work / "mini_roll" / "data.py"
    data_py.write_text(data_py.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    return {"text": "done"}


def non_web_repo_edit(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "tools" / "note.py").write_text("X = 1\n", encoding="utf-8")
    return {"text": "done"}


def patch_lib(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "lib.js").write_text("exports.add = (a, b) => a + b;\n// patched\n", encoding="utf-8")
    return {"text": "done"}


class TesterRunsForEveryTargetTests(unittest.TestCase):
    def test_tester_runs_for_practice_target_lite_no_ui_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            adapter = FakeRuntimeAdapter(
                developer_fn=non_web_data_edit, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                repo_root=repo, adapter=adapter, goal="Tweak a knowledge topic.", lite=True
            )
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            self.assertEqual(
                [c["role"] for c in adapter.calls], ["developer", "reviewer", "tester"]
            )

    def test_tester_runs_for_repo_target_lite_no_ui_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            adapter = FakeRuntimeAdapter(
                developer_fn=non_web_repo_edit, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                repo_root=repo,
                adapter=adapter,
                goal="Add a note.",
                lite=True,
                target="repo",
            )
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            self.assertEqual(
                [c["role"] for c in adapter.calls], ["developer", "reviewer", "tester"]
            )

    @needs_host
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_tester_runs_for_project_target_lite_no_ui_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            adapter = FakeRuntimeAdapter(
                developer_fn=patch_lib, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                repo,
                adapter,
                goal="Add a comment to lib.js.",
                lite=True,
                target="project",
                runs_root=Path(tmp) / "runs",
            )
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            self.assertEqual(
                [c["role"] for c in adapter.calls], ["developer", "reviewer", "tester"]
            )


class TesterFailureRoutingTests(unittest.TestCase):
    def test_a_failing_tester_verdict_goes_back_to_the_developer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            adapter = FakeRuntimeAdapter(
                developer_fn=non_web_repo_edit,
                reviewer_outputs=[OK, OK],
                tester_outputs=[FAIL, OK],
            )
            state = run_pipeline_start(
                repo_root=repo,
                adapter=adapter,
                goal="Add a note.",
                lite=True,
                target="repo",
            )
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            self.assertEqual(
                [c["role"] for c in adapter.calls],
                ["developer", "reviewer", "tester", "developer", "reviewer", "tester"],
            )
            tester_findings = [f for f in state["findings"] if f["source"] == "tester"]
            self.assertEqual(len(tester_findings), 1)
            self.assertEqual(tester_findings[0]["kind"], "missed-requirement")


class TesterThirdTryExhaustionTests(unittest.TestCase):
    def test_tester_still_failing_on_third_try_ends_stopped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            adapter = FakeRuntimeAdapter(
                developer_fn=non_web_repo_edit,
                reviewer_outputs=[OK, OK, OK],
                tester_outputs=[FAIL, FAIL, FAIL],
            )
            state = run_pipeline_start(
                repo_root=repo,
                adapter=adapter,
                goal="Add a note.",
                lite=True,
                target="repo",
            )
            self.assertEqual(state["status"], "STOPPED")
            self.assertIn("max_fix_tries_exhausted", state["stop_reason"])
            self.assertNotEqual(state["status"], "DONE")
            tester_calls = [c for c in adapter.calls if c["role"] == "tester"]
            self.assertEqual(len(tester_calls), 3)


class TesterIsolationTests(unittest.TestCase):
    def test_a_tester_edit_in_its_throwaway_copy_never_reaches_the_delivered_branch(self) -> None:
        def tester_touches_workspace(work: Path, call: int, resume: bool) -> dict[str, Any]:
            (work / "tools" / "tester_left_this.py").write_text("LEFT = 1\n", encoding="utf-8")
            return {}

        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            adapter = FakeRuntimeAdapter(
                developer_fn=non_web_repo_edit,
                reviewer_outputs=[OK],
                tester_outputs=[OK],
                tester_fn=tester_touches_workspace,
            )
            state = run_pipeline_start(
                repo_root=repo,
                adapter=adapter,
                goal="Add a note.",
                lite=True,
                target="repo",
            )
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            branch = state["branch"]
            names = git(repo, "ls-tree", "-r", "--name-only", branch).split()
            self.assertNotIn("tools/tester_left_this.py", names)


if __name__ == "__main__":
    unittest.main()
