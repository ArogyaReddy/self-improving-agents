"""`--project PATH` lets the pipeline run against another git repository (AC1-AC6)."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.support import needs_host
from tools.pipeline import run_pipeline_continue, run_pipeline_start
from tools.project_run import PIPELINE_HOME, project_runs_root, validate_project_target
from tools.runtimes import FakeRuntimeAdapter

ROOT = Path(__file__).resolve().parents[1]
OK = {"passed": True, "summary": "ok", "issues": []}
FORBIDDEN = ("mini_roll", "Mini-ROLL", "practice-repo")

LIB = "exports.add = (a, b) => a + b;\n"
TEST = (
    "const assert = require('node:assert');\n"
    "const { add } = require('../lib.js');\n"
    "assert.strictEqual(add(2, 2), 4);\n"
)
CHECK = "require('./tests/add.test.js');\n"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def small_js_repo(tmp: str, name: str = "project", files: dict[str, str] | None = None) -> Path:
    """A committed git repo holding a tiny JavaScript library and its own verify command."""
    repo = Path(tmp) / name
    defaults = {
        "lib.js": LIB,
        "check.js": CHECK,
        "tests/add.test.js": TEST,
        ".axon/config.json": json.dumps({"verify": {"commands": ["node check.js"]}}),
    }
    for rel, text in (defaults if files is None else files).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "T")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    return repo


def snapshot(repo: Path) -> tuple[str, str, dict[str, bytes]]:
    head = git(repo, "rev-parse", "HEAD").strip()
    branch = git(repo, "branch", "--show-current").strip()
    files = {
        p.relative_to(repo).as_posix(): p.read_bytes()
        for p in repo.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(repo).parts
    }
    return head, branch, files


def assert_no_forbidden(case: unittest.TestCase, adapter: FakeRuntimeAdapter) -> None:
    for call in adapter.calls:
        for bad in FORBIDDEN:
            case.assertNotIn(bad, call["prompt"], (call["role"], bad))


def developer_patches_lib(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "lib.js").write_text(LIB + "// patched\n", encoding="utf-8")
    return {"text": "done"}


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class LiteProjectRunTests(unittest.TestCase):
    def test_lite_run_lands_on_a_task_branch_and_leaves_the_worktree_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            before = snapshot(repo)
            runs_root = Path(tmp) / "home" / "runs"

            adapter = FakeRuntimeAdapter(
                developer_fn=developer_patches_lib, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                repo,
                adapter,
                goal="Add a comment to lib.js.",
                lite=True,
                target="project",
                runs_root=runs_root,
            )

            self.assertEqual(state["status"], "DONE", state.get("findings"))  # AC1
            branch = state["branch"]
            self.assertEqual(branch, f"task/{state['run_id']}")
            self.assertIn("patched", git(repo, "show", f"{branch}:lib.js"))

            self.assertEqual(before, snapshot(repo))  # AC2
            self.assertIn(branch, git(repo, "branch", "--list", branch))
            self.assertEqual(git(repo, "status", "--porcelain").strip(), "")
            assert_no_forbidden(self, adapter)  # AC6

    def test_run_records_live_under_runs_root_not_either_repo(self) -> None:  # AC3
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            runs_root = Path(tmp) / "home" / "runs"

            adapter = FakeRuntimeAdapter(
                developer_fn=developer_patches_lib, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                repo,
                adapter,
                goal="Add a comment to lib.js.",
                lite=True,
                target="project",
                runs_root=runs_root,
            )

            run_dir = runs_root / state["run_id"]
            self.assertTrue((run_dir / "state.json").is_file())
            self.assertTrue((run_dir / "task.json").is_file())
            self.assertTrue((run_dir / "diff.patch").is_file())
            self.assertTrue((run_dir / "replies").is_dir())
            self.assertFalse((repo / "pipeline-runs").exists())
            self.assertFalse((ROOT / "pipeline-runs" / "developer" / state["run_id"]).exists())
            self.assertEqual(git(repo, "status", "--porcelain").strip(), "")

    def test_project_runs_root_is_scoped_to_the_pipeline_home(self) -> None:  # AC3
        runs = project_runs_root(Path("/some/where/project"))
        self.assertEqual(runs.name, "runs")
        self.assertEqual(runs.parent.parent, PIPELINE_HOME)
        self.assertRegex(runs.parent.name, r"^project-[0-9a-f]{8}$")


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class ProjectValidationTests(unittest.TestCase):
    def test_a_dirty_target_is_refused_before_any_call(self) -> None:  # AC4a
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            (repo / "lib.js").write_text(LIB + "uncommitted\n", encoding="utf-8")
            adapter = FakeRuntimeAdapter()
            with self.assertRaises(RuntimeError):
                run_pipeline_start(
                    repo, adapter, goal="g", lite=True, target="project",
                    runs_root=Path(tmp) / "runs",
                )
            self.assertEqual(adapter.calls, [])
            with self.assertRaises(RuntimeError):
                validate_project_target(repo)

    def test_a_non_git_directory_is_refused_before_any_call(self) -> None:  # AC4b
        with tempfile.TemporaryDirectory() as tmp:
            not_git = Path(tmp) / "not_git"
            not_git.mkdir()
            (not_git / "lib.js").write_text(LIB, encoding="utf-8")
            adapter = FakeRuntimeAdapter()
            with self.assertRaises(RuntimeError):
                run_pipeline_start(
                    not_git, adapter, goal="g", lite=True, target="project",
                    runs_root=Path(tmp) / "runs",
                )
            self.assertEqual(adapter.calls, [])
            with self.assertRaises(RuntimeError):
                validate_project_target(not_git)

    def test_no_verify_commands_configured_is_refused_before_any_call(self) -> None:  # AC4c
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp, files={"lib.js": LIB})
            adapter = FakeRuntimeAdapter()
            with self.assertRaises(RuntimeError):
                run_pipeline_start(
                    repo, adapter, goal="g", lite=True, target="project",
                    runs_root=Path(tmp) / "runs",
                )
            self.assertEqual(adapter.calls, [])
            with self.assertRaises(RuntimeError):
                validate_project_target(repo)

    def test_a_subfolder_of_a_repo_is_refused(self) -> None:  # delivery there lands nothing
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            with self.assertRaisesRegex(RuntimeError, "top folder"):
                validate_project_target(repo / "tests")


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class ProjectFixAttemptTests(unittest.TestCase):
    def test_the_retry_prompt_names_the_projects_checks_not_pytest(self) -> None:
        def break_then_fix(work: Path, call: int, resume: bool) -> dict[str, Any]:
            text = LIB + "// patched\n" if resume else "broken(\n"
            (work / "lib.js").write_text(text, encoding="utf-8")
            return {"text": "done"}

        with tempfile.TemporaryDirectory() as tmp:
            adapter = FakeRuntimeAdapter(
                developer_fn=break_then_fix, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                small_js_repo(tmp), adapter, goal="g", lite=True, target="project",
                runs_root=Path(tmp) / "runs",
            )
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            retry = [c["prompt"] for c in adapter.calls if c["role"] == "developer"][1]
            self.assertIn("verify commands", retry)
            self.assertNotIn("pytest", retry)


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class FullProjectRunTests(unittest.TestCase):
    def test_full_run_pauses_for_go_then_continue_finishes_it(self) -> None:  # AC5
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            before = snapshot(repo)
            runs_root = Path(tmp) / "home" / "runs"

            draft_plan = {
                "title": "Add a comment to lib.js",
                "goal": "Document lib.js with a short comment.",
                "acceptance_criteria": ["lib.js has a new comment and still exports add()"],
                "ui_check_required": False,
                "scope_paths": ["lib.js"],
                "expected_test_changes": [],
                "assumptions": [],
                "plan_steps": ["Add a comment above exports.add in lib.js."],
            }
            draft_plan_tree = {
                "title": draft_plan["title"],
                "requirement": draft_plan["goal"],
                "features": [
                    {
                        "name": draft_plan["title"],
                        "stories": [
                            {
                                "name": draft_plan["title"],
                                "acceptance_criteria": draft_plan["acceptance_criteria"],
                                "tasks": [{**draft_plan, "order": 1}],
                            }
                        ],
                    }
                ],
            }
            adapter = FakeRuntimeAdapter(
                planner_outputs=[draft_plan_tree],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=developer_patches_lib,
                reviewer_outputs=[OK],
                tester_outputs=[OK],
            )

            paused = run_pipeline_start(
                repo,
                adapter,
                goal="Document lib.js.",
                lite=False,
                target="project",
                runs_root=runs_root,
            )
            self.assertEqual(paused["status"], "WAITING_FOR_GO")
            run_id = paused["run_id"]
            self.assertEqual([c["role"] for c in adapter.calls], ["planner", "analyzer"])

            done = run_pipeline_continue(
                repo_root=repo,
                adapter=adapter,
                run_id=run_id,
                decision_yes=True,
                runs_root=runs_root,
            )
            self.assertEqual(done["status"], "DONE", done.get("findings"))
            self.assertEqual(
                [c["role"] for c in adapter.calls],
                ["planner", "analyzer", "developer", "reviewer", "tester"],
            )
            branch = done["branch"]
            self.assertEqual(branch, f"task/{run_id}")
            self.assertIn("patched", git(repo, "show", f"{branch}:lib.js"))

            self.assertEqual(before, snapshot(repo))  # AC2 also holds for a --full run
            self.assertEqual(git(repo, "status", "--porcelain").strip(), "")
            assert_no_forbidden(self, adapter)  # AC6


if __name__ == "__main__":
    unittest.main()
