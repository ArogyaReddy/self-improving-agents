"""Unit tests for tools/replay.py (F21 lock verification, answer isolation, blind A/B replay)."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.support import needs_host
from tools.replay import (
    evaluate_acceptance_rule,
    prove_developer_cannot_read_answers,
    validate_check_case,
    verify_locked_check,
)

ROOT = Path(__file__).resolve().parents[1]


def make_disposable_check_repo(tmp_dir: Path, with_case: bool = True) -> tuple[Path, str]:
    repo = tmp_dir / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "practice-repo", repo / "practice-repo")
    shutil.copytree(
        ROOT / "tools",
        repo / "tools",
        ignore=shutil.ignore_patterns("node_modules", "__pycache__"),
    )
    (repo / "pipeline-checks" / "developer" / "cases").mkdir(parents=True)
    (repo / "pipeline-checks" / "developer" / "holdout").mkdir(parents=True)

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=repo, check=True)
    base_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    if with_case:
        case_dir = repo / "pipeline-checks" / "developer" / "cases" / "case_01_sample"
        (case_dir / "hidden_tests").mkdir(parents=True)
        (case_dir / "meta.json").write_text(
            json.dumps({"case_id": "case_01_sample", "base_commit": base_commit}),
            encoding="utf-8",
        )
        task = {
            "title": "Add sample jury duty topic",
            "goal": "Answer jury duty questions.",
            "acceptance_criteria": ["Asking about 'jury duty' returns 'Paid jury duty leave.'"],
            "ui_check_required": False,
            "scope_paths": ["mini_roll/data.py"],
            "expected_test_changes": [],
            "assumptions": [],
            "plan_steps": ["Add 'jury duty' to KNOWLEDGE_TOPICS."],
        }
        (case_dir / "task.json").write_text(json.dumps(task), encoding="utf-8")
        (case_dir / "plan.md").write_text("# Plan\n", encoding="utf-8")
        (case_dir / "hidden_tests" / "test_hidden.py").write_text(
            "from mini_roll.engine import MiniRollApp\n\n"
            "def test_jury_duty() -> None:\n"
            "    app = MiniRollApp()\n"
            '    assert "Paid jury duty leave." in app.handle_message("c", "jury duty")["reply"]\n',
            encoding="utf-8",
        )
        # Build a valid reference.patch against practice-repo
        orig = (repo / "practice-repo" / "mini_roll" / "data.py").read_text(encoding="utf-8")
        patched = orig.replace(
            '"pay schedule": (',
            '"jury duty": "Paid jury duty leave.",\n    "pay schedule": (',
        )
        work = tmp_dir / "patch_work"
        shutil.copytree(repo / "practice-repo", work)
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=work, check=True)
        subprocess.run(["git", "add", "."], cwd=work, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "b"], cwd=work, check=True)
        (work / "mini_roll" / "data.py").write_text(patched, encoding="utf-8")
        diff = subprocess.run(
            ["git", "diff"], cwd=work, capture_output=True, text=True, check=True
        ).stdout
        (case_dir / "reference.patch").write_text(diff, encoding="utf-8")

    subprocess.run(
        ["python3", "tools/checksum.py", "--write", "pipeline-checks/developer"],
        cwd=repo,
        check=True,
    )
    subprocess.run(["git", "add", "pipeline-checks/developer"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "lock checks"], cwd=repo, check=True)
    return repo, base_commit


class ReplayHarnessTests(unittest.TestCase):
    def test_f21_rejects_empty_check_and_uncommitted_resigned_checksums(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty_repo, _ = make_disposable_check_repo(Path(tmp) / "e", with_case=False)
            with self.assertRaises(RuntimeError) as empty_ctx:
                verify_locked_check(empty_repo, empty_repo / "pipeline-checks" / "developer")
            self.assertIn("0 cases", str(empty_ctx.exception))

            valid_repo, _ = make_disposable_check_repo(Path(tmp) / "v", with_case=True)
            # Tamper and re-sign CHECKSUMS WITHOUT committing -> must still be caught!
            hidden = (
                valid_repo
                / "pipeline-checks"
                / "developer"
                / "cases"
                / "case_01_sample"
                / "hidden_tests"
                / "test_hidden.py"
            )
            hidden.write_text("def test_easy(): assert True\n", encoding="utf-8")
            subprocess.run(
                ["python3", "tools/checksum.py", "--write", "pipeline-checks/developer"],
                cwd=valid_repo,
                check=True,
            )
            with self.assertRaises(RuntimeError) as tamper_ctx:
                verify_locked_check(valid_repo, valid_repo / "pipeline-checks" / "developer")
            self.assertIn("committed CHECKSUMS", str(tamper_ctx.exception))

    def test_validates_case_fails_on_base_and_passes_on_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = make_disposable_check_repo(Path(tmp), with_case=True)
            case_dir = repo / "pipeline-checks" / "developer" / "cases" / "case_01_sample"
            validate_check_case(repo, case_dir)

    @needs_host
    def test_developer_sandbox_cannot_read_check_answers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = make_disposable_check_repo(Path(tmp), with_case=True)
            proof = prove_developer_cannot_read_answers(
                repo_root=repo,
                check_dir=repo / "pipeline-checks" / "developer",
            )
            self.assertTrue(proof["claude_profile_blocked"])
            self.assertTrue(proof["copilot_profile_blocked"])

    def test_acceptance_and_regression_rule_math(self) -> None:
        # Gain on train, no regression, holdout steady, cost +10% -> ACCEPTED
        accepted = evaluate_acceptance_rule(
            old_train_passes={"c1": 3, "c2": 0, "c3": 3},
            new_train_passes={"c1": 3, "c2": 3, "c3": 3},
            old_holdout_passes={"h1": 3},
            new_holdout_passes={"h1": 3},
            old_cost=1.00,
            new_cost=1.10,
            runs_per_task=3,
        )
        self.assertTrue(accepted["accepted"])

        # Regression: c1 was 3/3 on old and dropped to 1/3 on new -> REJECTED
        regressed = evaluate_acceptance_rule(
            old_train_passes={"c1": 3, "c2": 0},
            new_train_passes={"c1": 1, "c2": 3},
            old_holdout_passes={},
            new_holdout_passes={},
            old_cost=1.00,
            new_cost=1.00,
            runs_per_task=3,
        )
        self.assertFalse(regressed["accepted"])
        self.assertIn("c1", regressed["regressions"])

        # Cost rise > 20% -> REJECTED
        costly = evaluate_acceptance_rule(
            old_train_passes={"c1": 0},
            new_train_passes={"c1": 3},
            old_holdout_passes={},
            new_holdout_passes={},
            old_cost=1.00,
            new_cost=1.25,
            runs_per_task=3,
        )
        self.assertFalse(costly["accepted"])


if __name__ == "__main__":
    unittest.main()
