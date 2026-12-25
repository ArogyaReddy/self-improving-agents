"""What may and may not cross between a target repo, the agents' workspace and the task branch."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.support import needs_host
from tests.test_project_run import LIB, OK, git, small_js_repo
from tools.pipeline import run_pipeline_start
from tools.project_run import project_runs_root, validate_project_target
from tools.runtimes import FakeRuntimeAdapter


def commit(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "add", "-f", rel)
    git(repo, "commit", "-qm", rel)


def patch_lib(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "lib.js").write_text(LIB + "// patched\n", encoding="utf-8")
    return {"text": "done"}


def run(repo: Path, tmp: str, developer=patch_lib) -> dict[str, Any]:
    adapter = FakeRuntimeAdapter(
        developer_fn=developer, reviewer_outputs=[OK] * 3, tester_outputs=[OK] * 3
    )
    return run_pipeline_start(
        repo, adapter, goal="g", lite=True, target="project", runs_root=Path(tmp) / "runs"
    )


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class BoundaryTests(unittest.TestCase):
    def assert_refused(self, repo: Path, words: str) -> None:
        with self.assertRaisesRegex(RuntimeError, words):
            validate_project_target(repo)

    def test_a_link_out_of_the_repo_is_refused(self) -> None:
        for target in ("../outside.txt", "OUTSIDE"):
            with self.subTest(target), tempfile.TemporaryDirectory() as tmp:
                repo = small_js_repo(tmp)
                (Path(tmp) / "outside.txt").write_text("secret", encoding="utf-8")
                (repo / "notes.txt").symlink_to(
                    Path(tmp) / "outside.txt" if target == "OUTSIDE" else target
                )
                git(repo, "add", "notes.txt")
                git(repo, "commit", "-qm", "link")
                self.assert_refused(repo, "link")

    def test_a_link_inside_the_repo_still_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            (repo / "alias.js").symlink_to("lib.js")
            git(repo, "add", "alias.js")
            git(repo, "commit", "-qm", "alias")
            state = run(repo, tmp)
            self.assertEqual(state["status"], "DONE", state.get("findings"))

    def test_ignored_files_are_not_delivered(self) -> None:
        def with_secret(work: Path, call: int, resume: bool) -> dict[str, Any]:
            (work / ".env").write_text("TOKEN=x", encoding="utf-8")
            return patch_lib(work, call, resume)

        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            commit(repo, ".gitignore", ".env\n")
            state = run(repo, tmp, with_secret)
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            names = git(repo, "ls-tree", "-r", "--name-only", state["branch"]).split()
            self.assertNotIn(".env", names)

    def test_config_that_is_not_committed_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp, files={"lib.js": LIB, ".gitignore": ".axon/\n"})
            (repo / ".axon").mkdir()
            (repo / ".axon" / "config.json").write_text(
                json.dumps({"verify": {"commands": ["true"]}}), encoding="utf-8"
            )
            self.assert_refused(repo, "verify commands")

    def test_untracked_files_count_even_when_git_is_told_to_hide_them(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            git(repo, "config", "status.showUntrackedFiles", "no")
            (repo / "new.js").write_text("x", encoding="utf-8")
            self.assert_refused(repo, "uncommitted")

    def test_a_repo_that_does_not_export_as_committed_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            commit(repo, ".gitattributes", "tests/** export-ignore\n")
            self.assert_refused(repo, "tests/add.test.js")

    def test_files_ignored_only_locally_are_not_delivered(self) -> None:
        def with_secret(work: Path, call: int, resume: bool) -> dict[str, Any]:
            (work / "local.secret").write_text("x", encoding="utf-8")
            return patch_lib(work, call, resume)

        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            (repo / ".git" / "info").mkdir(exist_ok=True)
            (repo / ".git" / "info" / "exclude").write_text("*.secret\n", encoding="utf-8")
            state = run(repo, tmp, with_secret)
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            names = git(repo, "ls-tree", "-r", "--name-only", state["branch"]).split()
            self.assertNotIn("local.secret", names)

    def test_a_packages_own_dependencies_are_available_to_the_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            commit(repo, ".gitignore", "node_modules/\n")
            commit(repo, "packages/a/use.js", "require('dep');\n")
            commit(repo, "check.js", "require('./packages/a/use.js');\n")
            dep = repo / "packages" / "a" / "node_modules" / "dep"
            dep.mkdir(parents=True)
            (dep / "index.js").write_text("", encoding="utf-8")
            state = run(repo, tmp)
            self.assertEqual(state["status"], "DONE", state.get("findings"))

    def test_line_endings_git_would_rewrite_are_refused_up_front(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            (repo / "win.txt").write_bytes(b"a\r\nb\r\n")
            git(repo, "add", "win.txt")
            git(repo, "commit", "-qm", "crlf")
            commit(repo, ".gitattributes", "* text=auto\n")
            self.assert_refused(repo, "line endings.*win.txt")

    def test_a_repo_without_a_commit_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            git(Path(tmp), "init", "-q")
            self.assert_refused(Path(tmp), "has no commit")

    def test_the_repos_own_excludes_file_is_honoured(self) -> None:
        def with_secret(work: Path, call: int, resume: bool) -> dict[str, Any]:
            (work / "local.secret").write_text("x", encoding="utf-8")
            return patch_lib(work, call, resume)

        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            (Path(tmp) / "mine").write_text("*.secret\n", encoding="utf-8")
            git(repo, "config", "core.excludesFile", str(Path(tmp) / "mine"))
            state = run(repo, tmp, with_secret)
            self.assertEqual(state["status"], "DONE", state.get("findings"))
            names = git(repo, "ls-tree", "-r", "--name-only", state["branch"]).split()
            self.assertNotIn("local.secret", names)

    def test_autocrlf_counts_as_rewriting_line_endings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            (repo / "win.txt").write_bytes(b"a\r\nb\r\n")
            git(repo, "add", "win.txt")
            git(repo, "commit", "-qm", "crlf")
            git(repo, "config", "core.autocrlf", "input")
            self.assert_refused(repo, "line endings.*win.txt")

    def test_a_branch_named_task_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            git(repo, "branch", "task")
            self.assert_refused(repo, "branch named 'task'")

    def test_installed_dependencies_are_available_to_the_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            commit(repo, ".gitignore", "node_modules/\n")
            commit(repo, "check.js", "require('dep');\n")
            (repo / "node_modules" / "dep").mkdir(parents=True)
            (repo / "node_modules" / "dep" / "index.js").write_text("", encoding="utf-8")
            state = run(repo, tmp)
            self.assertEqual(state["status"], "DONE", state.get("findings"))

    def test_projects_with_the_same_folder_name_keep_separate_records(self) -> None:
        self.assertNotEqual(
            project_runs_root(Path("/a/axon")), project_runs_root(Path("/b/axon"))
        )


if __name__ == "__main__":
    unittest.main()
