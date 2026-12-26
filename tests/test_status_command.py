"""`--status` lets the Manager inspect any run's status/cost without starting a session."""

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

from tests.test_pipeline import init_mini_repo
from tests.test_pipeline_progress import add_note
from tools import pipeline
from tools.pipeline import run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter

OK = {"passed": True, "summary": "ok", "issues": []}


def _run_main(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()

    def _refuse_adapter(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("--status must never build a runtime adapter")

    with mock.patch.object(
        pipeline, "build_adapter", _refuse_adapter
    ), mock.patch.object(sys, "argv", ["tools/pipeline.py", *argv]), contextlib.redirect_stdout(
        out
    ), contextlib.redirect_stderr(io.StringIO()) as err:
        code = pipeline.main()
    return code, out.getvalue() + err.getvalue()


def _write_run(runs_dir: Path, run_id: str, **overrides: Any) -> None:
    state = {
        "run_id": run_id,
        "status": "DONE",
        "runtime": "claude",
        "model": "claude-sonnet-5",
        "total_cost_usd": 0.1234,
        "calls": [{"role": "developer"}, {"role": "reviewer"}],
        "branch": f"pipeline/{run_id}",
        "stop_reason": None,
    }
    state.update(overrides)
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


class ListingAllRunsTests(unittest.TestCase):
    def test_lists_every_run_with_status_and_cost_and_starts_no_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            runs_dir = repo / "pipeline-runs" / "developer"
            _write_run(runs_dir, "RUN-A", status="DONE", total_cost_usd=1.5)
            _write_run(runs_dir, "RUN-B", status="STOPPED", total_cost_usd=0.25)

            with mock.patch.object(pipeline, "ROOT", repo):
                code, printed = _run_main(["--status"])

            self.assertEqual(code, 0)
            self.assertIn("RUN-A", printed)
            self.assertIn("DONE", printed)
            self.assertIn("$1.5000", printed)
            self.assertIn("RUN-B", printed)
            self.assertIn("STOPPED", printed)
            self.assertIn("$0.2500", printed)


class DetailingOneRunTests(unittest.TestCase):
    def test_prints_one_runs_full_detail_and_starts_no_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            runs_dir = repo / "pipeline-runs" / "developer"
            _write_run(
                runs_dir,
                "RUN-DETAIL",
                status="DONE",
                total_cost_usd=2.5,
                branch="pipeline/RUN-DETAIL",
            )

            with mock.patch.object(pipeline, "ROOT", repo):
                code, printed = _run_main(["--status", "RUN-DETAIL"])

            self.assertEqual(code, 0)
            self.assertIn("Run ID:  RUN-DETAIL", printed)
            self.assertIn("Status:  DONE", printed)
            self.assertIn("Cost:    $2.5000", printed)
            self.assertIn("Calls: 2", printed)
            self.assertIn("Branch:  pipeline/RUN-DETAIL", printed)

    def test_a_stopped_run_shows_its_stop_reason_instead_of_a_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            runs_dir = repo / "pipeline-runs" / "developer"
            _write_run(
                runs_dir,
                "RUN-STOPPED",
                status="STOPPED",
                branch=None,
                stop_reason="task_budget_exceeded: $5.00 > $1.00",
            )

            with mock.patch.object(pipeline, "ROOT", repo):
                code, printed = _run_main(["--status", "RUN-STOPPED"])

            self.assertEqual(code, 0)
            self.assertIn("Reason:  task_budget_exceeded", printed)
            self.assertNotIn("Branch:", printed)


class UnknownRunFailureTests(unittest.TestCase):
    def test_an_unknown_run_id_prints_a_clear_message_and_exits_non_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))

            with mock.patch.object(pipeline, "ROOT", repo):
                code, printed = _run_main(["--status", "no-such-run"])

            self.assertEqual(code, 1)
            self.assertIn("Unknown run", printed)
            self.assertIn("no-such-run", printed)
            self.assertNotIn("Traceback", printed)


class EmptyOrMissingRunsDirTests(unittest.TestCase):
    def test_an_empty_runs_dir_exits_zero_with_an_empty_listing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))  # pipeline-runs/developer exists but is empty

            with mock.patch.object(pipeline, "ROOT", repo):
                code, printed = _run_main(["--status"])

            self.assertEqual(code, 0)
            self.assertEqual(printed.strip(), "")

    def test_a_missing_runs_dir_exits_zero_with_an_empty_listing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            runs_dir = repo / "pipeline-runs" / "developer"
            runs_dir.rmdir()

            with mock.patch.object(pipeline, "ROOT", repo):
                code, printed = _run_main(["--status"])

            self.assertEqual(code, 0)
            self.assertEqual(printed.strip(), "")


class SameFieldsLiveVsLaterTests(unittest.TestCase):
    def test_fields_match_between_a_live_finish_and_a_later_status_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = FakeRuntimeAdapter(
                developer_fn=add_note, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            live = run_pipeline_start(repo_root=repo, adapter=fake, goal="note", lite=True)
            self.assertEqual(live["status"], "DONE")

            with mock.patch.object(pipeline, "ROOT", repo):
                code, printed = _run_main(["--status", live["run_id"]])

            self.assertEqual(code, 0)
            self.assertIn(f"Status:  {live['status']}", printed)
            self.assertIn(f"Cost:    ${live['total_cost_usd']:.4f}", printed)
            self.assertIn(f"Calls: {len(live['calls'])}", printed)
            self.assertIn(f"Branch:  {live['branch']}", printed)


if __name__ == "__main__":
    unittest.main()
