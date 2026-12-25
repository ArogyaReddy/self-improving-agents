"""A plan that missed a file pauses for the Manager and keeps the work, instead of retrying."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.test_pipeline import init_mini_repo
from tests.test_pipeline_progress import FLAT_PLAN, PLAN, add_note
from tools.pipeline import run_pipeline_continue, run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter, RuntimeStoppedError

OK = {"passed": True, "summary": "ok", "issues": []}


def add_note_and_extra(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "EXTRA.md").write_text("needed\n", encoding="utf-8")
    return add_note(work, call, resume)


def adapter() -> FakeRuntimeAdapter:
    return FakeRuntimeAdapter(
        planner_outputs=[PLAN],
        analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
        developer_fn=add_note_and_extra,
        reviewer_outputs=[OK],
        tester_outputs=[OK],
    )


def paused_run(repo: Path, fake: FakeRuntimeAdapter) -> dict[str, Any]:
    run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="note")["run_id"]
    return run_pipeline_continue(repo, fake, run_id, decision_yes=True)


def roles(fake: FakeRuntimeAdapter) -> list[str]:
    return [c["role"] for c in fake.calls]


class ScopeCheckpointTests(unittest.TestCase):
    def setUp(self) -> None:
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_a_file_outside_the_plan_pauses_after_one_developer_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = adapter()
            state = paused_run(init_mini_repo(Path(tmp)), fake)
            self.assertEqual(state["status"], "WAITING_FOR_SCOPE", state.get("findings"))
            self.assertEqual(state["out_of_scope"], ["EXTRA.md"])
            self.assertEqual(roles(fake).count("developer"), 1)

    def test_yes_finishes_the_saved_work_without_a_new_developer_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = adapter()
            state = paused_run(repo, fake)
            done = run_pipeline_continue(repo, fake, state["run_id"], decision_yes=True)
            self.assertEqual(done["status"], "DONE", done.get("findings"))
            self.assertEqual(roles(fake).count("developer"), 1)
            self.assertEqual(roles(fake)[-2:], ["reviewer", "tester"])

    def test_no_stops_the_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = adapter()
            state = paused_run(repo, fake)
            stopped = run_pipeline_continue(repo, fake, state["run_id"], decision_yes=False)
            self.assertEqual(stopped["status"], "STOPPED")
            self.assertEqual(stopped["stop_reason"], "manager_refused_scope")


class ProtectedPathTests(unittest.TestCase):
    def test_a_task_naming_a_protected_file_stops_before_any_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            task = Path(tmp) / "task.json"
            plan = {**FLAT_PLAN, "scope_paths": ["tools/a.py", ".claude/agents/x.md"]}
            task.write_text(json.dumps(plan), encoding="utf-8")
            fake = FakeRuntimeAdapter()
            state = run_pipeline_start(
                repo_root=repo, adapter=fake, quick=True, task_file=task, target="repo"
            )
            self.assertEqual(state["status"], "STOPPED")
            self.assertIn(".claude/agents/x.md", state["stop_reason"])
            self.assertEqual(fake.calls, [])

    def test_a_refused_retry_keeps_the_last_good_patch(self) -> None:
        def then_protected(work: Path, call: int, resume: bool) -> dict[str, Any]:
            add_note(work, call, resume)
            if resume:
                (work / "conftest.py").write_text("x = 1\n", encoding="utf-8")
            return {"text": "done"}

        bad = {"passed": False, "summary": "no", "issues": [
            {"kind": "missed-requirement", "message": "more", "location": "."}]}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            fake = FakeRuntimeAdapter(developer_fn=then_protected, reviewer_outputs=[bad])
            state = run_pipeline_start(repo_root=repo, adapter=fake, goal="note", lite=True)
            self.assertEqual(state["status"], "STOPPED")
            patch = repo / "pipeline-runs" / "developer" / state["run_id"] / "diff.patch"
            self.assertIn("# note", patch.read_text(encoding="utf-8"))


class StoppedSessionTests(unittest.TestCase):
    def test_a_developer_stopped_by_its_cap_leaves_its_work_behind(self) -> None:
        def half_done(work: Path, call: int, resume: bool) -> dict[str, Any]:
            add_note(work, call, resume)
            raise RuntimeStoppedError("agent_error (developer): error_max_budget_usd")

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            fake = FakeRuntimeAdapter(developer_fn=half_done)
            state = run_pipeline_start(repo_root=repo, adapter=fake, goal="note", lite=True)
            self.assertEqual(state["status"], "STOPPED")
            patch = repo / "pipeline-runs" / "developer" / state["run_id"] / "diff.patch"
            self.assertIn("# note", patch.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
