"""A desktop ping fires exactly once whenever main() reaches DONE, STOPPED or a pause."""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_report_miss import note_dev
from tests.test_self_change import small_repo
from tools import pipeline
from tools.runtimes import FakeRuntimeAdapter

OK = {"passed": True, "summary": "ok", "issues": []}

NOTE_TREE_PLAN = {
    "title": "Add a note",
    "requirement": "Add a note.",
    "features": [
        {
            "name": "Add a note",
            "stories": [
                {
                    "name": "Add a note",
                    "acceptance_criteria": ["tools/note.py carries the note."],
                    "tasks": [
                        {
                            "title": "Add a note",
                            "goal": "Add a note.",
                            "acceptance_criteria": ["tools/note.py carries the note."],
                            "ui_check_required": False,
                            "scope_paths": ["tools/note.py"],
                            "expected_test_changes": [],
                            "assumptions": [],
                            "plan_steps": ["Add the note."],
                            "order": 1,
                        }
                    ],
                }
            ],
        }
    ],
}


def protected_dev(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "conftest.py").write_text("X = 1\n", encoding="utf-8")
    return {"text": "done"}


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


class NotificationsOffTests(unittest.TestCase):
    def test_the_test_suite_runs_with_notifications_off(self) -> None:
        self.assertEqual(os.environ.get("PIPELINE_NOTIFY"), "0")

    def test_the_off_switch_sends_nothing(self) -> None:
        with mock.patch.dict(os.environ, {"PIPELINE_NOTIFY": "0"}), mock.patch.object(
            pipeline.shutil, "which", return_value="/usr/bin/osascript"
        ), mock.patch.object(pipeline.subprocess, "run") as run:
            pipeline._notify_desktop("run-123", "DONE")
        run.assert_not_called()


@mock.patch.dict(os.environ, {"PIPELINE_NOTIFY": "1"})
class NotifyDesktopHelperTests(unittest.TestCase):
    def test_fires_osascript_naming_run_id_and_status_when_available(self) -> None:
        with mock.patch.object(
            pipeline.shutil, "which", return_value="/usr/bin/osascript"
        ), mock.patch.object(pipeline.subprocess, "run") as run:
            pipeline._notify_desktop("run-123", "DONE")
        run.assert_called_once()
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "osascript")
        self.assertIn("run-123", cmd[2])
        self.assertIn("DONE", cmd[2])
        self.assertFalse(run.call_args.kwargs.get("check", True))

    def test_does_nothing_without_osascript_on_path(self) -> None:
        with mock.patch.object(
            pipeline.shutil, "which", return_value=None
        ), mock.patch.object(pipeline.subprocess, "run") as run:
            pipeline._notify_desktop("run-123", "STOPPED")
        run.assert_not_called()

    def test_swallows_a_raising_osascript_call(self) -> None:
        with mock.patch.object(
            pipeline.shutil, "which", return_value="/usr/bin/osascript"
        ), mock.patch.object(
            pipeline.subprocess, "run", side_effect=subprocess.TimeoutExpired("osascript", 5)
        ):
            pipeline._notify_desktop("run-123", "WAITING_FOR_GO")  # must not raise


class MainNotifiesOncePerOutcomeTests(unittest.TestCase):
    def test_notifies_once_for_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                developer_fn=note_dev, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            with mock.patch.object(pipeline, "_notify_desktop") as notify:
                code, printed = _run_main(
                    repo, fake, ["--goal", "Add a note.", "--target", "repo"]
                )
            run_id = _run_id_from(printed)
            self.assertEqual(code, 0)
            notify.assert_called_once_with(run_id, "DONE")

    def test_notifies_once_for_stopped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(developer_fn=protected_dev)
            with mock.patch.object(pipeline, "_notify_desktop") as notify:
                code, printed = _run_main(
                    repo, fake, ["--goal", "Touch a protected file.", "--target", "repo"]
                )
            run_id = _run_id_from(printed)
            self.assertEqual(code, 1)
            notify.assert_called_once_with(run_id, "STOPPED")

    def test_notifies_once_for_a_waiting_for_go_pause(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                planner_outputs=[NOTE_TREE_PLAN],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
            )
            with mock.patch.object(pipeline, "_notify_desktop") as notify:
                code, printed = _run_main(
                    repo, fake, ["--full", "--goal", "note", "--target", "repo"]
                )
            run_id = _run_id_from(printed)
            self.assertEqual(code, 0)
            notify.assert_called_once_with(run_id, "WAITING_FOR_GO")


class MissingOrFailingOsascriptNeverChangesTheOutcomeTests(unittest.TestCase):
    """`subprocess.run` is wrapped, not replaced, so the run's own git/file calls still work."""

    def test_a_machine_with_no_osascript_still_reaches_done_with_no_notify_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(
                developer_fn=note_dev, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            real_run = subprocess.run
            calls: list[list[str]] = []

            def spy(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
                calls.append(cmd)
                return real_run(cmd, *args, **kwargs)

            with mock.patch.object(
                pipeline.shutil, "which", return_value=None
            ), mock.patch.object(pipeline.subprocess, "run", side_effect=spy):
                code, printed = _run_main(
                    repo, fake, ["--goal", "Add a note.", "--target", "repo"]
                )
            self.assertEqual(code, 0)
            self.assertIn("Status:  DONE", printed)
            self.assertTrue(all(cmd[0] != "osascript" for cmd in calls))

    def test_osascript_raising_does_not_change_the_runs_own_stopped_outcome_or_exit_code(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(developer_fn=protected_dev)
            real_run = subprocess.run

            def raise_only_for_osascript(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
                if cmd[0] == "osascript":
                    raise OSError("no display")
                return real_run(cmd, *args, **kwargs)

            with mock.patch.object(
                pipeline.shutil, "which", return_value="/usr/bin/osascript"
            ), mock.patch.object(
                pipeline.subprocess, "run", side_effect=raise_only_for_osascript
            ):
                code, printed = _run_main(
                    repo, fake, ["--goal", "Touch a protected file.", "--target", "repo"]
                )
            self.assertEqual(code, 1)
            self.assertIn("Status:  STOPPED", printed)


class InterruptedBeforeAPauseOrEndNeverNotifiesTests(unittest.TestCase):
    def test_a_keyboardinterrupt_mid_run_fires_no_notification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            fake = FakeRuntimeAdapter(developer_fn=note_dev)
            with mock.patch.object(pipeline, "ROOT", repo), mock.patch.object(
                pipeline, "build_adapter", lambda *a, **k: fake
            ), mock.patch.object(
                pipeline, "run_pipeline_start", side_effect=KeyboardInterrupt
            ), mock.patch.object(pipeline, "_notify_desktop") as notify, mock.patch.object(
                sys, "argv", ["tools/pipeline.py", "--goal", "Add a note.", "--target", "repo"]
            ), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                with self.assertRaises(KeyboardInterrupt):
                    pipeline.main()
            notify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
