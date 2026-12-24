"""ISS-0002, ISS-0008 and ISS-0009: the improvement loop and the replay rules."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_improve import ROOT, setup_improve_repo, write_fake_run
from tools import improve, replay
from tools.pipeline import run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter
from tools.schemas import validate_past_task_tests

HIDDEN = (
    "from mini_roll.engine import MiniRollApp\n\n\n"
    "def test_jury_duty() -> None:\n"
    '    reply = MiniRollApp().handle_message("c", "jury duty")["reply"]\n'
    '    assert "Paid jury duty leave." in reply\n'
)
TASK = {
    "title": "Add jury duty topic",
    "goal": "Answer jury duty questions.",
    "acceptance_criteria": ["'jury duty' returns 'Paid jury duty leave.'"],
    "ui_check_required": False,
    "scope_paths": ["mini_roll/data.py"],
    "expected_test_changes": [],
    "assumptions": [],
    "plan_steps": ["Add the topic."],
}


class Planner(FakeRuntimeAdapter):
    """Returns queued hidden-test drafts for the planner role."""

    def __init__(self, *drafts: str) -> None:
        super().__init__(
            planner_outputs=[
                {"test_filename": "tests/test_hidden.py", "test_code": code, "summary": "s"}
                for code in drafts
            ]
        )


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def triggered_repo(tmp: str) -> tuple[Path, str]:
    """A repo where three Done tasks reported the same kind of issue."""
    repo, pb_hash = setup_improve_repo(Path(tmp))
    shutil.copytree(
        ROOT / "tools", repo / "tools", ignore=shutil.ignore_patterns("node_modules", "__pycache__")
    )
    base = git(repo, "rev-parse", "HEAD").strip()
    data = repo / "practice-repo/mini_roll/data.py"
    original = data.read_text(encoding="utf-8")
    data.write_text(
        original.replace('"pay schedule": (', '"jury duty": "Paid jury duty leave.",\n'
                         '    "pay schedule": ('),
        encoding="utf-8",
    )
    diff = git(repo, "diff", "--relative=practice-repo", "--", "practice-repo")
    data.write_text(original, encoding="utf-8")
    for idx in range(1, 4):
        rdir = write_fake_run(repo, f"run-{idx}", pb_hash, ["made-up-answer"])
        state = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
        state["base_commit"] = base
        (rdir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        (rdir / "task.json").write_text(json.dumps(TASK), encoding="utf-8")
        (rdir / "diff.patch").write_text(diff, encoding="utf-8")
    return repo, pb_hash


class DraftTests(unittest.TestCase):
    def test_tests_prefix_in_filename_is_accepted(self) -> None:
        out = validate_past_task_tests(
            {"test_filename": "tests/test_hidden.py", "test_code": HIDDEN, "summary": "s"}
        )
        self.assertEqual(out["test_filename"], "test_hidden.py")

    def test_draft_that_passes_on_base_is_retried_then_validated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = triggered_repo(tmp)
            vacuous = "def test_nothing() -> None:\n    assert True\n"
            planner = Planner(vacuous, HIDDEN)
            draft = improve.draft_past_task_hidden_tests(
                repo, planner, "run-1", "made-up-answer"
            )
            self.assertEqual((draft / "hidden_tests/test_hidden.py").read_text(), HIDDEN)
            meta = json.loads((draft / "meta.json").read_text())
            self.assertEqual(meta["target_kind"], "made-up-answer")
            self.assertEqual(len(planner.calls), 2)


class LoopTests(unittest.TestCase):
    def test_trigger_drafts_past_tasks_and_waits_for_lock_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, pb_hash = triggered_repo(tmp)
            planner = Planner(HIDDEN, HIDDEN, HIDDEN)
            trigger = improve.evaluate_trigger_status(repo, pb_hash)
            round_state = improve.start_improvement_round(repo, planner, trigger, pb_hash)
            assert round_state is not None
            self.assertEqual(round_state["status"], "WAITING_FOR_LOCK")
            self.assertEqual(len(round_state["drafts"]), 3)
            self.assertIsNone(improve.start_improvement_round(repo, planner, trigger, pb_hash))

    def test_lock_then_advisor_replay_and_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, pb_hash = triggered_repo(tmp)
            trigger = improve.evaluate_trigger_status(repo, pb_hash)
            state = improve.start_improvement_round(
                repo, Planner(HIDDEN, HIDDEN, HIDDEN), trigger, pb_hash
            )
            run_dir = repo / "pipeline-runs/developer" / state["run_id"]
            with self.assertRaises(RuntimeError):  # drafts not locked yet
                improve.resume_improvement_checkpoint(repo, Planner(), run_dir, state, True)
            for draft in state["drafts"]:
                src = repo / draft
                shutil.move(src, repo / "pipeline-checks/developer/cases" / f"case_{src.name}")
            subprocess.run(
                ["python3", "tools/checksum.py", "--write", "pipeline-checks/developer"],
                cwd=repo, check=True, capture_output=True,
            )
            git(repo, "add", "pipeline-checks")
            git(repo, "commit", "-qm", "lock")
            (repo / "pipeline-runs/developer/calibration-fake.json").write_text(
                json.dumps({"calibrated": True})
            )

            def advisor(work: Path) -> dict[str, Any]:
                skill = work / "SKILL.md"
                skill.write_text(skill.read_text() + "\n- Never invent answers.\n")
                return {"summary": "no invented answers", "rationale": "r"}

            verdict = {
                "accepted": True, "old_train_score": 1, "new_train_score": 3,
                "old_holdout_score": 0, "new_holdout_score": 0, "regressions": [], "reasons": [],
            }
            adapter = FakeRuntimeAdapter(advisor_fn=advisor)
            with mock.patch.object(improve, "compare_playbooks", return_value=verdict):
                waiting = improve.resume_improvement_checkpoint(
                    repo, adapter, run_dir, state, True
                )
            self.assertEqual(waiting["status"], "WAITING_FOR_APPROVAL")
            done = improve.resume_improvement_checkpoint(repo, adapter, run_dir, waiting, True)
            self.assertEqual(done["status"], "UPGRADE_COMMITTED")
            live = repo / "pipeline/skills/developer-playbook/SKILL.md"
            self.assertIn("Never invent answers", live.read_text())

    def test_pipeline_starts_the_round_by_itself(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = triggered_repo(tmp)
            task = Path(tmp) / "task.json"
            task.write_text(json.dumps(TASK), encoding="utf-8")

            def developer(work: Path, call: int, resume: bool) -> dict[str, Any]:
                return {"text": "did nothing"}

            adapter = Planner(HIDDEN, HIDDEN, HIDDEN)
            adapter.developer_fn = developer
            state = run_pipeline_start(repo, adapter, quick=True, task_file=task)
            self.assertEqual(state["improvement_round"]["status"], "WAITING_FOR_LOCK")
            run_dir = repo / "pipeline-runs/developer" / state["run_id"]
            replies = sorted((run_dir / "replies").iterdir())
            self.assertEqual(replies[0].read_text(), "did nothing")


class ReplayRuleTests(unittest.TestCase):
    def run_compare(self, script: dict[tuple[str, str], list[bool]], **kwargs: Any):
        calls: list[tuple[str, str]] = []

        def trial(repo: Path, adapter: Any, case: Path, playbook: str) -> dict[str, Any]:
            calls.append((playbook, case.name))
            queue = script[(playbook, case.name)]
            return {"passed": queue.pop(0), "cost_usd": 1.0, "findings": []}

        cases = sorted({Path(name) for _, name in script})
        with mock.patch.object(replay, "run_single_replay_trial", trial):
            verdict = replay.compare_playbooks(
                ROOT, FakeRuntimeAdapter(), "old", "new", cases, [], **kwargs
            )
        return verdict, calls

    def test_two_of_three_is_rerun_before_it_counts_as_regression(self) -> None:
        script = {
            ("old", "a"): [True] * 3, ("new", "a"): [True, True, False, True, True, True],
            ("old", "b"): [False] * 3, ("new", "b"): [True] * 6,
        }
        verdict, _ = self.run_compare(script)
        self.assertEqual(verdict["regressions"], [])

    def test_one_task_gain_must_repeat(self) -> None:
        script = {("old", "a"): [False] * 3, ("new", "a"): [True, True, True, True, False, True]}
        verdict, calls = self.run_compare(script)
        self.assertFalse(verdict["accepted"])
        self.assertEqual(calls.count(("new", "a")), 6)

    def test_replay_stops_at_its_total_cost_cap(self) -> None:
        script = {("old", "a"): [True] * 3, ("new", "a"): [True] * 3}
        with self.assertRaises(RuntimeError):
            self.run_compare(script, max_usd=2.0)

    def test_compare_needs_a_calibrated_checker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError):
            replay.require_calibration(Path(tmp), "claude", "claude-sonnet-5")

    def test_replay_gives_the_developer_the_live_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = triggered_repo(tmp)
            case = Path(tmp) / "case"
            (case / "hidden_tests").mkdir(parents=True)
            (case / "hidden_tests/test_hidden.py").write_text(HIDDEN)
            (case / "task.json").write_text(json.dumps(TASK))
            (case / "plan.md").write_text("# Plan\n")
            base = git(repo, "rev-parse", "HEAD").strip()
            (case / "meta.json").write_text(json.dumps({"base_commit": base}))
            live, replayed = FakeRuntimeAdapter(), FakeRuntimeAdapter()
            run_pipeline_start(repo, live, quick=True, task_file=case / "task.json")
            replay.run_single_replay_trial(repo, replayed, case, "playbook")
            self.assertEqual(live.calls[0]["prompt"], replayed.calls[0]["prompt"])


class EnvTests(unittest.TestCase):
    def test_agents_need_no_personal_git_config_or_shell_wrappers(self) -> None:
        from tools.sandbox_profile import build_clean_env

        env = build_clean_env({})
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertNotIn("/.claude/", env["PATH"])


if __name__ == "__main__":
    unittest.main()
