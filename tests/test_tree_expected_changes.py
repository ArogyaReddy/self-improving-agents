"""A test change approved for one task stays approved for every later task of the tree."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.test_pipeline import init_mini_repo
from tests.test_plan_tree import OK, _append_note, _task
from tools.pipeline import run_pipeline_continue, run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter

OLD = "I don't have verified information on that topic."
NEW = "I have no verified information on that topic."


class LaterTaskKeepsEarlierExpectedChangeTests(unittest.TestCase):
    def test_second_story_passes_after_first_changed_an_existing_test(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))

            def dev_fn(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                if call_num == 1:
                    engine = work_dir / "mini_roll" / "engine.py"
                    engine.write_text(engine.read_text("utf-8").replace(OLD, NEW), "utf-8")
                    test = work_dir / "tests" / "test_mini_roll.py"
                    text = test.read_text("utf-8")
                    changed = text.replace("don't have verified", "have no verified")
                    test.write_text(changed, "utf-8")
                else:
                    _append_note(work_dir / "mini_roll" / "data.py", "task2")
                return {"text": "done"}

            task1 = _task(1, ["mini_roll/engine.py"])
            task1["scope_paths"].append("tests/test_mini_roll.py")
            task1["expected_test_changes"] = [
                {"test_name": "test_knowledge_and_unknown_topic_guardrail", "reason": "new wording"}
            ]
            task2 = _task(2, ["mini_roll/data.py"])
            stories = [
                {"name": n, "acceptance_criteria": t["acceptance_criteria"], "tasks": [t]}
                for n, t in (("Wording", task1), ("Note", task2))
            ]
            tree = {
                "title": "Two stories",
                "requirement": "New fallback wording and a note.",
                "features": [{"name": "Chat", "stories": stories}],
            }
            fake = FakeRuntimeAdapter(
                planner_outputs=[tree],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=dev_fn,
                reviewer_outputs=[OK, OK],
                tester_outputs=[OK, OK],
            )
            with contextlib.redirect_stderr(io.StringIO()):
                run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="g")["run_id"]
                done = run_pipeline_continue(repo, fake, run_id, decision_yes=True)

            self.assertEqual(done["status"], "DONE", done.get("findings"))
            # The second story's Reviewer must also know the change was approved.
            second_review = [c for c in fake.calls if c["role"] == "reviewer"][1]
            self.assertIn("test_knowledge_and_unknown_topic_guardrail", second_review["prompt"])


if __name__ == "__main__":
    unittest.main()
