"""Zero-token workspace isolation, diff extraction, script checks, and branch delivery."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EXT_BIN = Path.home() / ".axon" / "envs" / "self-improving-agents" / "bin"
PYTHON_BIN = str(EXT_BIN / "python") if (EXT_BIN / "python").is_file() else sys.executable
PYTEST_CMD = [PYTHON_BIN, "-m", "pytest", "-q"]
RUFF_BIN = str(EXT_BIN / "ruff") if (EXT_BIN / "ruff").is_file() else "ruff"


@dataclass
class ScriptCheckOutcome:
    passed: bool
    diff_text: str
    changed_paths: list[str]
    modified_existing_tests: list[str] = field(default_factory=list)
    issues: list[dict[str, str]] = field(default_factory=list)


def ensure_practice_repo_clean(repo_root: Path) -> None:
    res = subprocess.run(
        ["git", "status", "--porcelain", "--", "practice-repo"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    if res.stdout.strip():
        raise RuntimeError(
            "Refusing to start: practice-repo/ has uncommitted changes:\n" + res.stdout.strip()
        )


def get_head_commit(repo_root: Path) -> str:
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def export_practice_repo_at_commit(repo_root: Path, commit: str, dest_dir: Path) -> None:
    """Export `practice-repo/` from a specific git commit into `dest_dir`."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = subprocess.Popen(
        ["git", "archive", f"{commit}:practice-repo"],
        cwd=repo_root,
        stdout=subprocess.PIPE,
    )
    subprocess.run(["tar", "-x", "-C", str(dest_dir)], stdin=archive.stdout, check=True)
    if archive.wait() != 0:
        raise RuntimeError(f"Failed to archive practice-repo at commit {commit}")


def create_temp_practice_git_repo(source_practice_dir: Path, dest_dir: Path) -> None:
    """Create an isolated git repo in `dest_dir` holding ONLY `practice-repo/` contents."""
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    shutil.copytree(
        source_practice_dir,
        dest_dir,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", ".DS_Store"),
    )
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dest_dir, check=True)
    subprocess.run(["git", "config", "user.email", "pipeline@local"], cwd=dest_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Pipeline"], cwd=dest_dir, check=True)
    subprocess.run(["git", "add", "."], cwd=dest_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=dest_dir, check=True)


def capture_diff_and_changed_paths(temp_repo: Path) -> tuple[str, list[str]]:
    """Extract clean unified diff and changed relative paths (including new files)."""
    for cache_dir in temp_repo.rglob("__pycache__"):
        shutil.rmtree(cache_dir, ignore_errors=True)
    shutil.rmtree(temp_repo / ".pytest_cache", ignore_errors=True)

    subprocess.run(["git", "add", "-N", "."], cwd=temp_repo, check=True)
    try:
        diff_res = subprocess.run(
            ["git", "diff", "--binary", "HEAD"],
            cwd=temp_repo,
            capture_output=True,
            text=True,
            check=True,
        )
        names_res = subprocess.run(
            ["git", "diff", "--name-only", "HEAD"],
            cwd=temp_repo,
            capture_output=True,
            text=True,
            check=True,
        )
    finally:
        subprocess.run(["git", "reset", "-q"], cwd=temp_repo, check=False)

    paths = sorted(p.strip() for p in names_res.stdout.splitlines() if p.strip())
    return diff_res.stdout, paths


def materialize_throwaway_copy(base_practice_dir: Path, diff_text: str, dest_dir: Path) -> None:
    """Create a fresh throwaway git repo from `base_practice_dir` and apply `diff_text`."""
    create_temp_practice_git_repo(base_practice_dir, dest_dir)
    if diff_text.strip():
        subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=dest_dir,
            input=diff_text,
            text=True,
            check=True,
        )


def run_script_checks(
    temp_repo: Path,
    base_practice_dir: Path,
    scope_paths: list[str],
    expected_test_changes: list[dict[str, Any]],
    hidden_tests_dir: Path | None = None,
) -> ScriptCheckOutcome:
    """Run scope, ruff, candidate pytest, base-commit pytest, and optional hidden tests."""
    diff_text, changed_paths = capture_diff_and_changed_paths(temp_repo)
    existing_base_tests = {
        p.relative_to(base_practice_dir).as_posix()
        for p in (base_practice_dir / "tests").rglob("test_*.py")
        if p.is_file()
    }
    modified_existing_tests = [p for p in changed_paths if p in existing_base_tests]

    if not changed_paths:
        return ScriptCheckOutcome(
            passed=False,
            diff_text="",
            changed_paths=[],
            modified_existing_tests=[],
            issues=[
                {
                    "kind": "missed-requirement",
                    "message": "Developer produced an empty diff (no files changed).",
                    "location": ".",
                }
            ],
        )

    allowed = set(scope_paths)
    out_of_scope = [p for p in changed_paths if p not in allowed]
    if out_of_scope:
        return ScriptCheckOutcome(
            passed=False,
            diff_text=diff_text,
            changed_paths=changed_paths,
            modified_existing_tests=modified_existing_tests,
            issues=[
                {
                    "kind": "script-failure",
                    "message": (
                        f"Out-of-scope files modified: {out_of_scope}. "
                        f"Allowed scope_paths: {sorted(allowed)}"
                    ),
                    "location": out_of_scope[0],
                }
            ],
        )

    with tempfile.TemporaryDirectory() as check_tmp:
        tmp_root = Path(check_tmp)
        candidate_copy = tmp_root / "candidate"
        materialize_throwaway_copy(base_practice_dir, diff_text, candidate_copy)

        # 1. Ruff lint check
        ruff_res = subprocess.run(
            [RUFF_BIN, "check", "."],
            cwd=candidate_copy,
            capture_output=True,
            text=True,
            check=False,
        )
        if ruff_res.returncode != 0:
            return ScriptCheckOutcome(
                passed=False,
                diff_text=diff_text,
                changed_paths=changed_paths,
                modified_existing_tests=modified_existing_tests,
                issues=[
                    {
                        "kind": "script-failure",
                        "message": f"ruff check failed:\n{ruff_res.stdout.strip()[:600]}",
                        "location": ".",
                    }
                ],
            )

        # 2. Candidate pytest suite
        pytest_res = subprocess.run(
            PYTEST_CMD,
            cwd=candidate_copy,
            capture_output=True,
            text=True,
            check=False,
        )
        if pytest_res.returncode != 0:
            out = f"{pytest_res.stdout}\n{pytest_res.stderr}".strip()[:700]
            return ScriptCheckOutcome(
                passed=False,
                diff_text=diff_text,
                changed_paths=changed_paths,
                modified_existing_tests=modified_existing_tests,
                issues=[
                    {
                        "kind": "missed-requirement",
                        "message": f"Candidate pytest failed:\n{out}",
                        "location": "tests/",
                    }
                ],
            )

        # 3. Base-commit tests (prevent weakening existing tests outside expected_test_changes)
        base_test_copy = tmp_root / "base_tests_check"
        materialize_throwaway_copy(base_practice_dir, diff_text, base_test_copy)
        shutil.rmtree(base_test_copy / "tests", ignore_errors=True)
        shutil.copytree(base_practice_dir / "tests", base_test_copy / "tests")

        exempt_names = [
            item["test_name"].strip()
            for item in expected_test_changes
            if item.get("test_name", "").strip()
        ]
        base_cmd = list(PYTEST_CMD)
        if exempt_names:
            expr = " and ".join(f"not {name}" for name in exempt_names)
            base_cmd.extend(["-k", expr])

        base_res = subprocess.run(
            base_cmd,
            cwd=base_test_copy,
            capture_output=True,
            text=True,
            check=False,
        )
        # pytest exit code 5 means "all tests deselected" (only possible if all base tests exempted)
        if base_res.returncode not in (0, 5):
            out = f"{base_res.stdout}\n{base_res.stderr}".strip()[:700]
            return ScriptCheckOutcome(
                passed=False,
                diff_text=diff_text,
                changed_paths=changed_paths,
                modified_existing_tests=modified_existing_tests,
                issues=[
                    {
                        "kind": "broke-existing",
                        "message": f"Base-commit tests failed:\n{out}",
                        "location": "tests/",
                    }
                ],
            )

        # 4. Optional hidden exam tests (copied in ONLY after Developer has exited)
        if hidden_tests_dir is not None and hidden_tests_dir.is_dir():
            hidden_copy = tmp_root / "hidden_tests_check"
            materialize_throwaway_copy(base_practice_dir, diff_text, hidden_copy)
            hidden_dst = hidden_copy / "tests" / "_hidden_exam"
            shutil.copytree(hidden_tests_dir, hidden_dst)
            hidden_res = subprocess.run(
                [*PYTEST_CMD, str(hidden_dst)],
                cwd=hidden_copy,
                capture_output=True,
                text=True,
                check=False,
            )
            if hidden_res.returncode != 0:
                out = f"{hidden_res.stdout}\n{hidden_res.stderr}".strip()[:700]
                return ScriptCheckOutcome(
                    passed=False,
                    diff_text=diff_text,
                    changed_paths=changed_paths,
                    modified_existing_tests=modified_existing_tests,
                    issues=[
                        {
                            "kind": "missed-requirement",
                            "message": f"Hidden exam tests failed:\n{out}",
                            "location": "hidden_tests",
                        }
                    ],
                )

    return ScriptCheckOutcome(
        passed=True,
        diff_text=diff_text,
        changed_paths=changed_paths,
        modified_existing_tests=modified_existing_tests,
        issues=[],
    )


def deliver_diff_to_branch(
    repo_root: Path,
    base_commit: str,
    branch_name: str,
    diff_text: str,
    task_title: str,
) -> str:
    """Apply `diff_text` (`--directory=practice-repo`) onto `branch_name` via temp worktree."""
    with tempfile.TemporaryDirectory() as wt_parent:
        wt_dir = Path(wt_parent) / "deliver_wt"
        subprocess.run(
            ["git", "worktree", "add", "-q", "-B", branch_name, str(wt_dir), base_commit],
            cwd=repo_root,
            check=True,
        )
        try:
            subprocess.run(
                ["git", "apply", "--directory=practice-repo", "--whitespace=nowarn", "-"],
                cwd=wt_dir,
                input=diff_text,
                text=True,
                check=True,
            )
            subprocess.run(["git", "add", "practice-repo"], cwd=wt_dir, check=True)
            subprocess.run(
                ["git", "commit", "-q", "-m", f"feat(task): {task_title}"],
                cwd=wt_dir,
                check=True,
            )
        finally:
            subprocess.run(
                ["git", "worktree", "remove", "--force", str(wt_dir)],
                cwd=repo_root,
                check=False,
            )
    return branch_name
