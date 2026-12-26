"""The pipeline itself proposes an Advisor rule for every stopped, failed or hand-fixed run."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_report_miss import advisor_fn, note_dev
from tests.test_self_change import small_repo
from tools import pipeline
from tools.pipeline import report_miss
from tools.runtimes import FakeRuntimeAdapter, RuntimeStoppedError

OK = {"passed": True, "summary": "ok", "issues": []}
BAD = {
    "passed": False,
    "summary": "no",
    "issues": [{"kind": "missed-requirement", "message": "needs more work", "location": "."}],
}

NOTE_TASK = {
    "title": "Add a note",
    "goal": "Add a note to tools/note.py.",
    "acceptance_criteria": ["tools/note.py carries the note."],
    "ui_check_required": False,
    "scope_paths": ["tools/note.py"],
    "expected_test_changes": [],
    "assumptions": [],
    "plan_steps": ["Add the note."],
}

NOTE_TREE_PLAN = {
    "title": NOTE_TASK["title"],
    "requirement": NOTE_TASK["goal"],
    "features": [
        {
            "name": NOTE_TASK["title"],
            "stories": [
                {
                    "name": NOTE_TASK["title"],
                    "acceptance_criteria": NOTE_TASK["acceptance_criteria"],
                    "tasks": [{**NOTE_TASK, "order": 1}],
                }
            ],
        }
    ],
}


def _run_main(repo: Path, fake: FakeRuntimeAdapter, argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch.object(pipeline, "ROOT", repo), mock.patch.object(
        pipeline, "build_adapter", lambda *a, **k: fake
    ), mock.patch.object(sys, "argv", ["tools/pipeline.py", *argv]), contextlib.redirect_stdout(
        out
    ), contextlib.redirect_stderr(io.StringIO()):
        code = pipeline.main()
    return code, out.getvalue()


def _run_id_from(printed: str) -> str:
    for line in printed.splitlines():
        if line.startswith("Run ID:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError(f"no 'Run ID:' line found in:\n{printed}")


def _state(repo: Path, run_id: str) -> dict[str, Any]:
    path = repo / "pipeline-runs" / "developer" / run_id / "state.json"
    return json.loads(path.read_text(encoding="utf-8"))


def protected_dev(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "conftest.py").write_text("X = 1\n", encoding="utf-8")
    return {"text": "done"}


def note_dev_and_extra(work: Path, call: int, resume: bool) -> dict[str, Any]:
    note_dev(work, call, resume)
    (work / "tools" / "extra.py").write_text("X = 1\n", encoding="utf-8")
    return {"text": "done"}


class StoppedRunAutoProposesTests(unittest.TestCase):
    def test_a_stopped_run_auto_proposes_a_rule_and_pauses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(developer_fn=protected_dev, advisor_fn=advisor_fn())
            code, printed = _run_main(
                repo, fake, ["--goal", "Touch a protected file.", "--target", "repo"]
            )
            run_id = _run_id_from(printed)
            state = _state(repo, run_id)

            self.assertEqual(state["status"], "WAITING_FOR_APPROVAL")
            self.assertEqual(state["rule_previous_status"], "STOPPED")
            self.assertEqual(state["rule_proposal"]["role"], "developer")
            self.assertIn("Role:", printed)
            self.assertIn("Next:", printed)
            self.assertEqual(code, 0)  # WAITING_FOR_APPROVAL, not STOPPED
            # never needed a manual --report-miss call
            self.assertNotIn("--report-miss", printed)


class DoneWithFindingAutoProposesTests(unittest.TestCase):
    def test_a_done_run_with_a_recorded_finding_auto_proposes_a_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                developer_fn=note_dev,
                reviewer_outputs=[BAD, OK],
                tester_outputs=[OK],
                advisor_fn=advisor_fn(role="tester"),
            )
            code, printed = _run_main(
                repo, fake, ["--goal", "Add a note.", "--target", "repo"]
            )
            run_id = _run_id_from(printed)
            state = _state(repo, run_id)

            self.assertEqual(state["status"], "WAITING_FOR_APPROVAL")
            self.assertEqual(state["rule_previous_status"], "DONE")
            self.assertTrue(state["findings"])
            self.assertEqual(state["rule_proposal"]["role"], "tester")
            self.assertEqual(code, 0)


class CleanDoneRunStaysDoneTests(unittest.TestCase):
    def test_a_clean_run_with_zero_findings_ends_done_with_no_proposal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                developer_fn=note_dev,
                reviewer_outputs=[OK],
                tester_outputs=[OK],
                advisor_fn=advisor_fn(),
            )
            code, printed = _run_main(
                repo, fake, ["--goal", "Add a note.", "--target", "repo"]
            )
            run_id = _run_id_from(printed)
            state = _state(repo, run_id)

            self.assertEqual(state["status"], "DONE")
            self.assertNotIn("rule_proposal", state)
            self.assertFalse(state["findings"])
            self.assertEqual(code, 0)
            self.assertEqual([c["role"] for c in fake.calls].count("advisor"), 0)


class ScopeExtendedRunAutoProposesTests(unittest.TestCase):
    def test_a_hand_extended_scope_auto_proposes_a_rule_even_with_a_clean_finish(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                planner_outputs=[NOTE_TREE_PLAN],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=note_dev_and_extra,
                reviewer_outputs=[OK],
                tester_outputs=[OK],
                advisor_fn=advisor_fn(role="planner"),
            )
            code, printed = _run_main(repo, fake, ["--full", "--goal", "note", "--target", "repo"])
            run_id = _run_id_from(printed)
            self.assertEqual(_state(repo, run_id)["status"], "WAITING_FOR_GO")

            _run_main(repo, fake, ["--continue", run_id, "--yes"])
            paused = _state(repo, run_id)
            self.assertEqual(paused["status"], "WAITING_FOR_SCOPE")

            code, printed = _run_main(repo, fake, ["--continue", run_id, "--yes"])
            state = _state(repo, run_id)

            self.assertEqual(state["status"], "WAITING_FOR_APPROVAL")
            self.assertEqual(state["rule_previous_status"], "DONE")
            self.assertFalse(state["findings"])
            self.assertTrue(state["scope_extended"])
            self.assertEqual(state["rule_proposal"]["role"], "planner")
            self.assertIn("Next:", printed)
            self.assertEqual(code, 0)


class AdvisorFailureKeepsResultTests(unittest.TestCase):
    def test_an_advisor_failure_leaves_the_original_status_and_findings_intact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)

            def failing_advisor(work_dir: Path) -> dict[str, Any]:
                raise RuntimeStoppedError("timeout: advisor exceeded its budget")

            fake = FakeRuntimeAdapter(
                developer_fn=note_dev,
                reviewer_outputs=[BAD, OK],
                tester_outputs=[OK],
                advisor_fn=failing_advisor,
            )
            code, printed = _run_main(
                repo, fake, ["--goal", "Add a note.", "--target", "repo"]
            )
            run_id = _run_id_from(printed)
            state = _state(repo, run_id)

            self.assertEqual(state["status"], "DONE")
            self.assertNotIn("rule_proposal", state)
            self.assertEqual(len(state["findings"]), 1)
            self.assertEqual(code, 0)


class ReportMissOnAutoHandledRunTests(unittest.TestCase):
    def test_report_miss_still_works_after_the_auto_proposal_is_resolved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                developer_fn=note_dev,
                reviewer_outputs=[BAD, OK],
                tester_outputs=[OK],
                advisor_fn=advisor_fn(role="tester"),
            )
            _, printed = _run_main(repo, fake, ["--goal", "Add a note.", "--target", "repo"])
            run_id = _run_id_from(printed)
            self.assertEqual(_state(repo, run_id)["status"], "WAITING_FOR_APPROVAL")

            _run_main(repo, fake, ["--continue", run_id, "--yes"])
            resolved = _state(repo, run_id)
            self.assertEqual(resolved["status"], "DONE")
            self.assertNotIn("rule_proposal", resolved)

            miss_adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn(role="planner"))
            result = report_miss(
                repo_root=repo,
                adapter=miss_adapter,
                run_id=run_id,
                kind="made-up-answer",
                goal="A second, separate miss the Manager noticed by hand.",
                pipeline_root=repo,
            )

            self.assertEqual(result["status"], "WAITING_FOR_APPROVAL")
            self.assertEqual(result["rule_proposal"]["role"], "planner")
            self.assertEqual(len(result["findings"]), 2)
            self.assertEqual(
                result["findings"][-1]["message"],
                "A second, separate miss the Manager noticed by hand.",
            )


class RepeatedContinueNeverDoublesTheProposalTests(unittest.TestCase):
    def test_continuing_twice_after_resolution_never_re_proposes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                planner_outputs=[NOTE_TREE_PLAN],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=note_dev,
                reviewer_outputs=[BAD, BAD, BAD],
                advisor_fn=advisor_fn(),
            )
            _, printed = _run_main(repo, fake, ["--full", "--goal", "note", "--target", "repo"])
            run_id = _run_id_from(printed)

            _run_main(repo, fake, ["--continue", run_id, "--yes"])
            stopped_once = _state(repo, run_id)
            self.assertEqual(stopped_once["status"], "WAITING_FOR_APPROVAL")
            self.assertEqual(stopped_once["rule_previous_status"], "STOPPED")

            _run_main(repo, fake, ["--continue", run_id, "--yes"])
            resolved = _state(repo, run_id)
            self.assertEqual(resolved["status"], "STOPPED")
            self.assertNotIn("rule_proposal", resolved)
            self.assertTrue(resolved["auto_rule_handled"])

            code, printed_again = _run_main(repo, fake, ["--continue", run_id, "--yes"])
            final = _state(repo, run_id)
            self.assertEqual(final["status"], "STOPPED")
            self.assertNotIn("rule_proposal", final)
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
