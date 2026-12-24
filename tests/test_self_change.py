"""ISS-0018 and ISS-0019: the pipeline can change its own code, safely."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tools import workspace_checks as wc
from tools.improve import evaluate_trigger_status
from tools.pipeline import run_pipeline_start
from tools.review_doc import update_review_doc
from tools.runtimes import FakeRuntimeAdapter

ROOT = Path(__file__).resolve().parents[1]
OK = {"passed": True, "summary": "ok", "issues": []}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def small_repo(tmp: str) -> Path:
    repo = Path(tmp) / "repo"
    files = {
        "tools/greet.py": 'def greet() -> str:\n    return "hi"\n',
        "tools/__init__.py": "",
        "tests/test_greet.py": "from tools.greet import greet\n\n\ndef test_greet() -> None:\n"
        '    assert greet() == "hi"\n',
        "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
        "pipeline/skills/developer-playbook/SKILL.md": "playbook\n",
        "pipeline/agents/pipeline-planner.md": "---\nname: pipeline-planner\n---\nold\n",
        "pipeline-checks/developer/secret.txt": "answer\n",
    }
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "T")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    return repo


def task(tmp: str, *scope: str) -> Path:
    path = Path(tmp) / "task.json"
    path.write_text(
        json.dumps(
            {
                "title": "Friendlier greeting",
                "goal": "Fix ISS-0099.",
                "acceptance_criteria": ["greet() keeps returning hi"],
                "ui_check_required": False,
                "scope_paths": list(scope),
                "expected_test_changes": [],
                "assumptions": [],
                "plan_steps": ["Edit."],
            }
        ),
        encoding="utf-8",
    )
    return path


def run(tmp: str, repo: Path, edit: Any, *scope: str) -> tuple[dict[str, Any], FakeRuntimeAdapter]:
    seen: list[str] = []

    def developer(work: Path, call: int, resume: bool) -> dict[str, Any]:
        seen.extend(p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file())
        edit(work)
        return {"text": "done"}

    adapter = FakeRuntimeAdapter(
        developer_fn=developer, reviewer_outputs=[OK], tester_outputs=[OK]
    )
    adapter.seen = seen
    state = run_pipeline_start(
        repo, adapter, quick=True, task_file=task(tmp, *scope), target="repo"
    )
    return state, adapter


class RepoTargetTests(unittest.TestCase):
    def test_change_reaches_a_branch_without_the_locked_answers_in_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)

            def edit(work: Path) -> None:
                (work / "pipeline/agents/pipeline-planner.md").write_text(
                    "---\nname: pipeline-planner\n---\nnew\n"
                )

            state, adapter = run(tmp, repo, edit, "pipeline/agents/pipeline-planner.md")
            self.assertEqual(state["status"], "DONE", state["findings"])
            self.assertIn("tools/greet.py", adapter.seen)
            self.assertFalse([p for p in adapter.seen if p.startswith("pipeline-checks")])
            branch = state["branch"]
            self.assertIn("new", git(repo, "show", f"{branch}:.claude/agents/pipeline-planner.md"))
            self.assertIn(
                "answer", git(repo, "show", f"{branch}:pipeline-checks/developer/secret.txt")
            )
            self.assertIsNone(adapter.calls[0]["playbook_text"])
            self.assertNotIn("Mini-ROLL workspace", adapter.calls[0]["prompt"])
            self.assertEqual(git(repo, "worktree", "list").count("\n"), 1)

    def test_protected_paths_are_refused_even_when_in_scope(self) -> None:
        for rel in (
            "pipeline-checks/developer/new.txt",
            "pipeline-runs/developer/x/state.json",
            "pyproject.toml",
            "conftest.py",
            "tools/Sandbox_Profile.py",
            "pipeline/agents/pipeline-reviewer.md",
        ):
            with tempfile.TemporaryDirectory() as tmp, self.subTest(rel=rel):
                repo = small_repo(tmp)

                def edit(work: Path, rel: str = rel) -> None:
                    (work / rel).parent.mkdir(parents=True, exist_ok=True)
                    (work / rel).write_text("x = 1\n")

                state, _ = run(tmp, repo, edit, rel)
                self.assertEqual(state["status"], "STOPPED")
                self.assertIn("protected", state["findings"][0]["message"])

    def test_symlinks_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            def edit(work: Path) -> None:
                if not (work / "tools/link").is_symlink():
                    (work / "tools/link").symlink_to("/etc/hosts")

            state, _ = run(tmp, repo, edit, "tools/link")
            self.assertEqual(state["status"], "STOPPED")
            self.assertIn("symbolic link", state["findings"][0]["message"])

    def test_uncommitted_changes_anywhere_block_a_repo_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            (repo / "tools/greet.py").write_text("x = 1\n")
            with self.assertRaises(RuntimeError):
                run(tmp, repo, lambda w: None, "tools/greet.py")

    def test_repo_runs_never_count_toward_the_advisor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            for _ in range(3):
                state, _ = run(tmp, repo, lambda w: None, "tools/greet.py")
            self.assertFalse(evaluate_trigger_status(repo, state["playbook_hash"])["triggered"])


class ConfinedCheckTests(unittest.TestCase):
    def test_checks_run_directly_when_already_sandboxed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"PIPELINE_CONFINED": "1"}
        ), mock.patch.object(wc, "run_sandboxed", side_effect=AssertionError("nested")):
            self.assertEqual(wc.run_confined(["/usr/bin/true"], Path(tmp)).returncode, 0)


class ReviewDocTests(unittest.TestCase):
    def test_runs_table_is_rewritten_between_its_markers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            doc = Path(tmp) / "review.md"
            doc.write_text("# Review\n\nkeep me\n", encoding="utf-8")
            state, _ = run(tmp, repo, lambda w: None, "tools/greet.py")
            update_review_doc(repo, doc)
            update_review_doc(repo, doc)
            text = doc.read_text(encoding="utf-8")
            self.assertIn("keep me", text)
            self.assertEqual(text.count("## Pipeline runs"), 1)
            self.assertIn(f"| {state['run_id']} | repo | STOPPED | ISS-0099 |", text)

    def test_missing_doc_is_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            update_review_doc(Path(tmp), None)


if __name__ == "__main__":
    unittest.main()
