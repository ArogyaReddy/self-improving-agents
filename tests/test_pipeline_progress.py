"""A run must say what it is doing, and an interrupted `--continue` must be repeatable."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_pipeline import init_mini_repo
from tools.pipeline import run_pipeline_continue, run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter

FLAT_PLAN = {
    "title": "Add a note",
    "goal": "Add a note to the knowledge data.",
    "acceptance_criteria": ["mini_roll/data.py carries the note."],
    "ui_check_required": False,
    "scope_paths": ["mini_roll/data.py"],
    "expected_test_changes": [],
    "assumptions": [],
    "plan_steps": ["Add the note."],
}

PLAN = {
    "title": FLAT_PLAN["title"],
    "requirement": FLAT_PLAN["goal"],
    "features": [
        {
            "name": FLAT_PLAN["title"],
            "stories": [
                {
                    "name": FLAT_PLAN["title"],
                    "acceptance_criteria": FLAT_PLAN["acceptance_criteria"],
                    "tasks": [{**FLAT_PLAN, "order": 1}],
                }
            ],
        }
    ],
}


def add_note(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
    data = work_dir / "mini_roll" / "data.py"
    data.write_text(data.read_text(encoding="utf-8") + "\n# note\n", encoding="utf-8")
    return {"text": "added"}


def adapter() -> FakeRuntimeAdapter:
    ok = {"passed": True, "summary": "ok", "issues": []}
    return FakeRuntimeAdapter(
        planner_outputs=[PLAN],
        analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
        developer_fn=add_note,
        reviewer_outputs=[ok],
        tester_outputs=[ok],
    )


class ProgressTests(unittest.TestCase):
    def test_each_step_is_announced_as_it_starts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = adapter()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="note")["run_id"]
                done = run_pipeline_continue(repo, fake, run_id, decision_yes=True)
            self.assertEqual(done["status"], "DONE")
            lines = err.getvalue().splitlines()
            steps = [line.split()[2].lower() for line in lines if "▶ started" in line]
            expected = ["planner", "analyzer", "developer", "checks", "reviewer", "tester"]
            self.assertEqual(steps, expected)

    def test_interrupted_continue_keeps_the_cost_and_can_be_run_again(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = adapter()
            run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="note")["run_id"]
            state_file = repo / "pipeline-runs" / "developer" / run_id / "state.json"

            stop = mock.patch("tools.pipeline.run_script_checks", side_effect=KeyboardInterrupt)
            with stop, self.assertRaises(KeyboardInterrupt):
                run_pipeline_continue(repo, fake, run_id, decision_yes=True)

            saved = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "WAITING_FOR_GO")
            self.assertEqual(saved["calls"][-1]["role"], "developer")

            done = run_pipeline_continue(repo, fake, run_id, decision_yes=True)
            self.assertEqual(done["status"], "DONE")


if __name__ == "__main__":
    unittest.main()
