"""A session hitting its own budget cap auto-resumes; the total-spend cap is opt-in only."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_pipeline import init_mini_repo
from tests.test_pipeline_progress import PLAN, add_note
from tools import pipeline
from tools.pipeline import MAX_BUDGET_RESUMES, run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter, SessionBudgetExceeded

OK = {"passed": True, "summary": "ok", "issues": []}


class CostlyFakeRuntimeAdapter(FakeRuntimeAdapter):
    """A FakeRuntimeAdapter whose every successful call reports a fixed, configurable cost."""

    def __init__(self, cost_usd: float, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._cost_usd = cost_usd

    def run_role(self, **kwargs: Any) -> Any:
        res = super().run_role(**kwargs)
        res.cost_usd = self._cost_usd
        return res


def raise_once_then_add_note(work: Path, call: int, resume: bool) -> dict[str, Any]:
    if call == 1:
        error = SessionBudgetExceeded("agent_error (developer): error_max_budget_usd")
        error.cost_usd = 0.4
        raise error
    return add_note(work, call, resume)


def always_raises(work: Path, call: int, resume: bool) -> dict[str, Any]:
    add_note(work, call, resume)
    error = SessionBudgetExceeded("agent_error (developer): error_max_budget_usd")
    error.cost_usd = 0.1
    raise error


class AutoResumeOnBudgetCapTests(unittest.TestCase):
    def test_a_session_that_hits_its_cap_once_resumes_and_the_run_finishes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            fake = FakeRuntimeAdapter(
                developer_fn=raise_once_then_add_note,
                reviewer_outputs=[OK],
                tester_outputs=[OK],
            )
            state = run_pipeline_start(repo_root=repo, adapter=fake, goal="note", lite=True)
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            self.assertEqual([c["role"] for c in fake.calls].count("developer"), 2)
            # the failed session's spend (0.4) plus the successful dev/reviewer/tester calls
            self.assertAlmostEqual(state["total_cost_usd"], 0.4 + 0.01 * 3)

    def test_a_session_stuck_past_max_budget_resumes_still_stops_with_partial_work(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            fake = FakeRuntimeAdapter(developer_fn=always_raises)
            state = run_pipeline_start(repo_root=repo, adapter=fake, goal="note", lite=True)
            self.assertEqual(state["status"], "STOPPED")
            self.assertEqual(
                [c["role"] for c in fake.calls].count("developer"), MAX_BUDGET_RESUMES + 1
            )
            patch = repo / "pipeline-runs" / "developer" / state["run_id"] / "diff.patch"
            self.assertIn("# note", patch.read_text(encoding="utf-8"))


class TaskSpendCapOptInTests(unittest.TestCase):
    def test_no_explicit_cap_never_stops_on_total_spend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            fake = CostlyFakeRuntimeAdapter(
                cost_usd=50.0, developer_fn=add_note, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(repo_root=repo, adapter=fake, goal="note", lite=True)
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            self.assertGreater(state["total_cost_usd"], 100.0)

    def test_an_explicit_cap_stops_a_run_even_though_each_call_stays_under_its_own_cap(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            fake = CostlyFakeRuntimeAdapter(
                cost_usd=1.0, developer_fn=add_note, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                repo_root=repo, adapter=fake, goal="note", lite=True, max_task_usd=1.5
            )
            self.assertEqual(state["status"], "STOPPED")
            self.assertIn("task_budget_exceeded", state["stop_reason"])


class MainGoSummaryTests(unittest.TestCase):
    def _run_main(
        self, repo: Path, fake: FakeRuntimeAdapter, extra_argv: list[str]
    ) -> tuple[int, str]:
        argv = ["tools/pipeline.py", "--full", "--goal", "note", *extra_argv]
        out = io.StringIO()
        with mock.patch.object(pipeline, "ROOT", repo), mock.patch.object(
            pipeline, "build_adapter", lambda *a, **k: fake
        ), mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(io.StringIO()):
            code = pipeline.main()
        return code, out.getvalue()

    def _tree_adapter(self) -> FakeRuntimeAdapter:
        return FakeRuntimeAdapter(
            planner_outputs=[PLAN],
            analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
        )

    def test_a_full_run_with_no_explicit_cap_prints_no_cap_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            code, printed = self._run_main(repo, self._tree_adapter(), [])
        self.assertEqual(code, 0)
        self.assertIn("no cap set", printed)

    def test_a_full_run_with_an_explicit_cap_prints_the_dollar_amount(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            code, printed = self._run_main(repo, self._tree_adapter(), ["--max-task-usd", "12.5"])
        self.assertEqual(code, 0)
        self.assertIn("$12.50", printed)


if __name__ == "__main__":
    unittest.main()
