"""Lite path: fewer and cheaper agents by default, stronger ones only when needed."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.test_self_change import OK, git, small_repo
from tools.pipeline import LITE_DEVELOPER_MODEL, run_pipeline_start
from tools.runtimes import ClaudeAdapter, FakeRuntimeAdapter

ROOT = Path(__file__).resolve().parents[1]
FAIL = {
    "passed": False,
    "summary": "no",
    "issues": [{"kind": "missed-requirement", "message": "m", "location": "x"}],
}


def lite(
    repo: Path, edit: Any, goal: str = "Change the greeting.", reviews: tuple = (OK,)
) -> tuple[dict[str, Any], FakeRuntimeAdapter, list[str]]:
    seen: list[str] = []

    def developer(work: Path, call: int, resume: bool) -> dict[str, Any]:
        seen.extend(p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file())
        edit(work)
        return {"text": "done"}

    adapter = FakeRuntimeAdapter(
        developer_fn=developer, reviewer_outputs=list(reviews), tester_outputs=[OK]
    )
    state = run_pipeline_start(repo, adapter, goal=goal, lite=True, target="repo")
    return state, adapter, seen


def note(work: Path, rel: str = "tools/note.py") -> None:
    (work / rel).write_text("X = 1\n", encoding="utf-8")


class LiteTests(unittest.TestCase):
    def test_developer_reviewer_and_tester_run_and_nothing_waits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            state, adapter, _ = lite(repo, note)
            self.assertEqual(state["status"], "DONE", state["findings"])
            self.assertEqual(
                [c["role"] for c in adapter.calls], ["developer", "reviewer", "tester"]
            )
            self.assertEqual(adapter.calls[0]["model"], LITE_DEVELOPER_MODEL)
            self.assertEqual(adapter.calls[0]["effort"], "low")
            self.assertEqual(adapter.calls[1]["effort"], "low")
            task = json.loads(
                (repo / "pipeline-runs/developer" / state["run_id"] / "task.json").read_text()
            )
            self.assertEqual(task["scope_paths"], ["tools/note.py"])

    def test_a_failed_check_moves_up_to_the_stronger_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state, adapter, _ = lite(small_repo(tmp), note, reviews=(FAIL, OK))
            self.assertEqual(state["status"], "DONE")
            developers = [c for c in adapter.calls if c["role"] == "developer"]
            self.assertIsNone(developers[1]["model"])
            self.assertIsNone(developers[1]["effort"])

    def test_protected_paths_stay_refused_without_a_scope_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state, _, _ = lite(small_repo(tmp), lambda w: note(w, "conftest.py"))
            self.assertEqual(state["status"], "STOPPED")

    def test_risky_code_gets_a_full_strength_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, adapter, _ = lite(small_repo(tmp), lambda w: note(w, "tools/runtimes.py"))
            self.assertIsNone(adapter.calls[1]["effort"])

    def test_tester_runs_even_when_no_web_page_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, adapter, _ = lite(small_repo(tmp), note)
            self.assertIn("tester", [c["role"] for c in adapter.calls])

    def test_tester_runs_when_a_web_page_changes_too(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:

            def page(work: Path) -> None:
                (work / "tools/page.html").write_text("<p>x</p>\n")

            _, adapter, _ = lite(small_repo(tmp), page)
            self.assertIn("tester", [c["role"] for c in adapter.calls])

    def test_docs_are_hidden_unless_the_goal_is_about_them(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            (repo / "docs").mkdir()
            (repo / "docs/plan.md").write_text("long\n")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "docs")
            _, _, hidden = lite(repo, note)
            self.assertNotIn("docs/plan.md", hidden)
            _, _, shown = lite(repo, note, goal="Fix a typo in docs/plan.md")
            self.assertIn("docs/plan.md", shown)


class ModelChoiceTests(unittest.TestCase):
    def test_model_and_effort_reach_the_command_line(self) -> None:
        adapter = ClaudeAdapter(project_root=ROOT)
        cmd = adapter.build_command(
            "developer", "p", "0" * 36, False, None, None, model="m-small", effort="low"
        )
        self.assertEqual(cmd[cmd.index("--model") + 1], "m-small")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "low")



class LitePromptTests(unittest.TestCase):
    def test_no_agent_is_told_that_no_file_may_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, adapter, _ = lite(small_repo(tmp), note)
            for call in adapter.calls:
                self.assertNotIn('"scope_paths": []', call["prompt"], call["role"])
            self.assertIn(".claude/", adapter.calls[0]["prompt"])


if __name__ == "__main__":
    unittest.main()
