"""Zero-token workspace isolation, diff extraction, script checks, and branch delivery."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tools.project_config import ProjectConfig, ProjectConfigError, load_project_config
from tools.sandbox_profile import build_check_profile, build_clean_env, run_sandboxed
from tools.sync_runtimes import render_agent_markdown

EXT_BIN = Path.home() / ".axon" / "envs" / "self-improving-agents" / "bin"
PYTHON_BIN = str(EXT_BIN / "python") if (EXT_BIN / "python").is_file() else sys.executable
PYTEST_CMD = [PYTHON_BIN, "-m", "pytest", "-q"]
RUFF_BIN = str(EXT_BIN / "ruff") if (EXT_BIN / "ruff").is_file() else "ruff"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Repo runs: folders the workspace never holds, and paths a diff may never change.
EXCLUDED_DIRS = ("pipeline-checks", "pipeline-runs")
PROTECTED_DIRS = (*EXCLUDED_DIRS, "pipeline-rejected-changes", ".claude")
# A repo run may only touch these top-level entries, so nothing new can shadow a tool or
# change how the checks or a host program behave.
EDITABLE_TOP = (
    "tools",
    "tests",
    "pipeline",
    "docs",
    "practice-repo",
    ".github",
    "readme.md",
    "claude.md",
    ".gitignore",
)
PROTECTED_STEMS = (
    "pipeline/agents/pipeline-reviewer",
    ".github/agents/pipeline-reviewer",
    "tools/checksum",
    "tools/decide",
    "tools/sandbox_profile",
    "tools/egress_proxy",
    "tools/workspace_checks",
    "tools/interpreter",
    "tools/project_config",
    "tools/sync_runtimes",
    "tools/__init__",
    "tests/test_hardening",
    "tests/test_project_checks",
    "tests/test_sandbox_profile",
    "tests/support",
)
# A folder or module of these names at the top would run instead of the real checker.
SHADOW_NAMES = ("pytest", "_pytest", "ruff", "pluggy", "iniconfig", "packaging")
PROTECTED_NAMES = (
    "pyproject.toml",
    "conftest.py",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "ruff.toml",
    ".ruff.toml",
    ".pytest.ini",
    "pytest.py",
    "ruff.py",
    "sitecustomize.py",
    "usercustomize.py",
)
CHECK_TIMEOUT_SEC = 600.0


def is_protected(rel_path: str) -> bool:
    low = rel_path.casefold()
    top, name = low.split("/")[0], low.rsplit("/", 1)[-1]
    return (
        top in PROTECTED_DIRS
        or top not in EDITABLE_TOP
        or low.startswith((*PROTECTED_STEMS, ".github/workflows/"))
        or name in PROTECTED_NAMES
        or name.startswith("pipeline-reviewer")
    )


CACHE_NAMES = (".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".ds_store")
# Nothing configured in a work tree may make git run a program.
SAFE_GIT = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")


def _not_copied(_folder: str, names: list[str]) -> list[str]:
    """Skip git folders and caches in any letter case (macOS file names ignore case)."""
    return [n for n in names if n.lower() in CACHE_NAMES or n.lower().endswith(".pyc")]


def _node_install() -> list[Path]:
    """The folder Node runs from, unless reading it would open up the whole home folder."""
    node = shutil.which("node", path=build_clean_env()["PATH"])
    if not node:
        return []
    root = Path(node).resolve().parent.parent
    home = Path.home().resolve()
    # Home itself or a folder directly in it (~/.local, ~/.asdf) would expose far more than
    # Node. The command then fails to start, which is visible.
    return [] if home.is_relative_to(root) or root.parent == home else [root]


def run_confined(
    cmd: list[str], cwd: Path, read_dirs: Sequence[Path] = ()
) -> subprocess.CompletedProcess[str]:
    """Run a command over agent-written code without access to secrets or the network.

    sandbox-exec cannot nest. PIPELINE_CONFINED is only set for processes already inside it.
    """
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp).resolve()
        # Built from nothing: no token or key of the host reaches agent-written code.
        env = {
            "HOME": str(scratch),
            "TMPDIR": str(scratch),
            "PATH": build_clean_env()["PATH"],
            "LANG": os.environ.get("LANG", "en_US.UTF-8"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "PIPELINE_CONFINED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        try:
            if os.environ.get("PIPELINE_CONFINED"):
                return subprocess.run(
                    cmd,
                    cwd=cwd,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=CHECK_TIMEOUT_SEC,
                    check=False,
                )
            profile = scratch / "check.sb"
            profile.write_text(
                build_check_profile(
                    PROJECT_ROOT, cwd, PYTHON_BIN, write_dirs=[scratch], read_dirs=read_dirs
                ),
                encoding="utf-8",
            )
            return run_sandboxed(profile, cwd, cmd, env=env, timeout_sec=CHECK_TIMEOUT_SEC)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 124, "", "check timed out")


@dataclass
class ScriptCheckOutcome:
    passed: bool
    diff_text: str
    changed_paths: list[str]
    modified_existing_tests: list[str] = field(default_factory=list)
    issues: list[dict[str, str]] = field(default_factory=list)


def ensure_clean(repo_root: Path, target: str = "practice") -> None:
    paths = ["practice-repo"] if target == "practice" else [".", ":(exclude)pipeline-runs"]
    res = subprocess.run(
        ["git", *SAFE_GIT, "status", "--porcelain", "--untracked-files=normal", "--", *paths],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    if res.stdout.strip():
        where = "practice-repo/" if target == "practice" else "the repository"
        raise RuntimeError(
            f"Refusing to start: {where} has uncommitted changes:\n" + res.stdout.strip()[:800]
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


def export_workspace(repo_root: Path, commit: str, dest_dir: Path, target: str) -> None:
    """Export what the agents may see of `commit`: the practice app or the pipeline itself."""
    if target == "practice":
        export_practice_repo_at_commit(repo_root, commit, dest_dir)
        return
    dest_dir.mkdir(parents=True, exist_ok=True)
    excludes = [f":(exclude){name}" for name in EXCLUDED_DIRS]
    archive = subprocess.Popen(
        ["git", "archive", commit, "--", ".", *excludes], cwd=repo_root, stdout=subprocess.PIPE
    )
    subprocess.run(["tar", "-x", "-C", str(dest_dir)], stdin=archive.stdout, check=True)
    if archive.wait() != 0:
        raise RuntimeError(f"Failed to archive the repository at commit {commit}")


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
        symlinks=True,  # following one would copy host files into the agent's workspace
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", ".DS_Store"),
    )
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dest_dir, check=True)
    subprocess.run(["git", "config", "user.email", "pipeline@local"], cwd=dest_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Pipeline"], cwd=dest_dir, check=True)
    subprocess.run(["git", "add", "-f", "."], cwd=dest_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=dest_dir, check=True)


def capture_diff_and_changed_paths(
    work_dir: Path, base_practice_dir: Path
) -> tuple[str, list[str]]:
    """Diff the work tree against the base, ignoring the agent's own .git.

    The git directory lives outside the copied tree, so nothing the agent wrote can reach its
    config or hooks. Bytes are kept exactly (line endings, non-UTF-8 content).
    """
    diff_text, paths, _ = _diff_work_tree(work_dir, base_practice_dir)
    return diff_text, paths


def _diff_work_tree(
    work_dir: Path, base_dir: Path, drop_ignored: bool = False, checkout: Path | None = None
) -> tuple[str, list[str], list[str]]:
    """`drop_ignored` leaves out new files that the base commit's ignore rules name."""
    with tempfile.TemporaryDirectory() as tmp:
        git_dir = Path(tmp) / "git"
        tree = Path(tmp) / "tree"

        def git(work_tree: Path, *args: str) -> bytes:
            return subprocess.run(
                ["git", *SAFE_GIT, f"--git-dir={git_dir}", f"--work-tree={work_tree}", *args],
                cwd=work_tree,
                capture_output=True,
                check=True,
            ).stdout

        subprocess.run(["git", "init", "-q", "--bare", str(git_dir)], check=True)
        clean_base = Path(tmp) / "base"
        shutil.copytree(base_dir, clean_base, ignore=_not_copied, symlinks=True)
        git(clean_base, "add", "-A", "-f")
        base = git(clean_base, "write-tree").decode().strip()
        shutil.copytree(work_dir, tree, ignore=_not_copied, symlinks=True)
        if drop_ignored:
            _drop_ignored(git, clean_base, tree, _local_excludes(checkout))
        git(tree, "read-tree", "--empty")
        git(tree, "add", "-A", "-f")
        new = git(tree, "write-tree").decode().strip()
        compare = ("diff-tree", "-r", "--no-renames", "--no-ext-diff", "--no-textconv")
        diff = git(tree, *compare, "-p", "--binary", base, new)
        raw = git(tree, *compare, "-z", "--raw", base, new).split(b"\0")

    paths: list[str] = []
    links: list[str] = []
    for meta, name in zip(raw[0::2], raw[1::2], strict=False):
        path = name.decode("utf-8", "surrogateescape")
        paths.append(path)
        if meta.split()[1] in (b"120000", b"160000"):
            links.append(path)
    return diff.decode("utf-8", "surrogateescape"), sorted(paths), sorted(links)


def _local_excludes(checkout: Path | None) -> list[Path]:
    """The checkout's own ignore files, which no commit carries."""
    if checkout is None:
        return []
    found = []
    for args in (
        ("rev-parse", "--git-path", "info/exclude"),
        ("config", "--path", "--get", "core.excludesFile"),
    ):
        res = subprocess.run(
            ["git", *args], cwd=checkout, capture_output=True, text=True, check=False
        )
        path = checkout / res.stdout.strip()
        if res.returncode == 0 and path.is_file():
            found.append(path)
    return found


def _drop_ignored(git: Any, base: Path, tree: Path, excludes: Sequence[Path] = ()) -> None:
    """Delete from `tree` the new files the base's ignore rules name (secrets, caches)."""
    for path in tree.rglob("*"):
        rel = path.relative_to(tree)
        if (path.is_dir() and not path.is_symlink()) or path.name == ".gitignore":
            continue
        twin = base / rel
        if not os.path.lexists(twin):
            try:
                twin.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, twin, follow_symlinks=False)
            except OSError:
                continue  # a file where the base has a folder: nothing to look up
    extra = [f"--exclude-from={path}" for path in excludes]
    listed = git(base, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", *extra)
    for name in listed.split(b"\0"):
        if name:
            (tree / os.fsdecode(name)).unlink(missing_ok=True)


def materialize_throwaway_copy(base_practice_dir: Path, diff_text: str, dest_dir: Path) -> None:
    """Create a fresh throwaway git repo from `base_practice_dir` and apply `diff_text`."""
    create_temp_practice_git_repo(base_practice_dir, dest_dir)
    if diff_text.strip():
        subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=dest_dir,
            input=diff_text.encode("utf-8", "surrogateescape"),
            check=True,
        )


def _clone_dependencies(deps_dir: Path | None, copy: Path) -> None:
    """Give a check copy its own `node_modules` folders; an APFS clone costs almost nothing."""
    if deps_dir is None:
        return
    for folder, names, _files in os.walk(deps_dir):
        if "node_modules" in names:
            rel = Path(folder).relative_to(deps_dir)
            if (copy / rel).is_dir() and not (copy / rel).is_symlink():
                _clone_folder(Path(folder) / "node_modules", copy / rel / "node_modules")
        names[:] = [n for n in names if n not in ("node_modules", ".git")]


def _clone_folder(source: Path, target: Path) -> None:
    if not source.is_dir():
        return
    source = source.resolve()  # copying a link would leave the commands outside the copy
    if target.is_symlink() or target.is_file():
        target.unlink()
    shutil.rmtree(target, ignore_errors=True)
    if subprocess.run(["/bin/cp", "-cR", str(source), str(target)], check=False).returncode:
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(source, target, symlinks=True)


def _failed_command(project: ProjectConfig, copy: Path) -> str | None:
    """Run the verify commands in order; describe the first one that fails."""
    for command in project.commands:
        res = run_confined(["/bin/sh", "-c", command], copy, read_dirs=_node_install())
        if res.returncode != 0:
            out = f"{res.stdout}\n{res.stderr}".strip()
            if len(out) > 1400:  # the cause is often at one end, the summary at the other
                out = f"{out[:700]}\n...\n{out[-700:]}"
            return f"`{command}` exited {res.returncode}:\n{out}"
    return None


def _project_issue(
    project: ProjectConfig,
    base_dir: Path,
    diff_text: str,
    base_tests: set[str],
    expected_test_changes: list[dict[str, Any]],
    deps_dir: Path | None,
) -> dict[str, str] | None:
    """Verify the change as written, then again with the base commit's tests put back."""
    with tempfile.TemporaryDirectory() as check_tmp:
        candidate = Path(check_tmp) / "candidate"
        materialize_throwaway_copy(base_dir, diff_text, candidate)
        _clone_dependencies(deps_dir, candidate)
        failure = _failed_command(project, candidate)
        if failure:
            return {"kind": "missed-requirement", "message": failure, "location": "."}
        if not base_tests:
            return None

        restored = Path(check_tmp) / "base_tests_check"
        materialize_throwaway_copy(base_dir, diff_text, restored)
        exempt = {
            item.get("test_name", "").split("::")[0].strip() for item in expected_test_changes
        }
        added = {
            p.relative_to(restored).as_posix()
            for p in restored.rglob("*")
            if p.is_file() and project.is_test(p.relative_to(restored).as_posix())
        }
        for rel in (added | base_tests) - exempt:
            (restored / rel).unlink(missing_ok=True)
            if rel in base_tests:
                (restored / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(base_dir / rel, restored / rel)
        _clone_dependencies(deps_dir, restored)
        failure = _failed_command(project, restored)
        if failure:
            message = f"With the base tests restored, {failure}"
            if removed := sorted(added - base_tests - exempt):
                message += f"\nNew test-folder files were left out of this run: {removed[:10]}"
            return {"kind": "broke-existing", "message": message, "location": "."}
    return None


def run_script_checks(
    temp_repo: Path,
    base_practice_dir: Path,
    scope_paths: list[str] | None,
    expected_test_changes: list[dict[str, Any]],
    hidden_tests_dir: Path | None = None,
    target: str = "practice",
    deps_dir: Path | None = None,
) -> ScriptCheckOutcome:
    """Run scope, ruff, candidate pytest, base-commit pytest, and optional hidden tests.

    A `project` target runs its own verify commands instead of ruff and pytest; `deps_dir` is
    a checkout whose `node_modules` those commands may use.
    """
    project: ProjectConfig | None = None
    if target == "project":
        if hidden_tests_dir is not None:
            raise ValueError("Hidden tests are not supported for a project target yet")
        try:
            project = load_project_config(base_practice_dir)
        except ProjectConfigError as exc:
            return ScriptCheckOutcome(
                passed=False,
                diff_text="",
                changed_paths=[],
                issues=[{"kind": "script-failure", "message": str(exc), "location": "."}],
            )
    diff_text, changed_paths, links = _diff_work_tree(
        temp_repo, base_practice_dir, drop_ignored=project is not None, checkout=deps_dir
    )
    existing_base_tests = {
        p.relative_to(base_practice_dir).as_posix()
        for p in (base_practice_dir / "tests").rglob("test_*.py")
        if p.is_file()
    }
    if project:
        existing_base_tests = {
            p.relative_to(base_practice_dir).as_posix()
            for p in base_practice_dir.rglob("*")
            if p.is_file() and project.is_test(p.relative_to(base_practice_dir).as_posix())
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

    refused = [
        p
        for p in changed_paths
        if (target == "repo" and is_protected(p))
        or p.casefold().rsplit("/", 1)[-1] in PROTECTED_NAMES
        or (not project and p.casefold().split("/")[0].removesuffix(".py") in SHADOW_NAMES)
    ]
    if project:
        refused += project.refused(changed_paths, base_practice_dir, temp_repo)
    if links or refused:
        reason = (
            f"A symbolic link may not be added or changed: {links}"
            if links
            else f"Changed protected paths: {refused}"
        )
        return ScriptCheckOutcome(
            passed=False,
            diff_text="",
            changed_paths=changed_paths,
            modified_existing_tests=modified_existing_tests,
            issues=[
                {"kind": "script-failure", "message": reason, "location": (links or refused)[0]}
            ],
        )

    # None: no plan named the files (lite run). Protected paths were already refused above.
    allowed = set(changed_paths if scope_paths is None else scope_paths)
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

    if project:
        try:
            issue = _project_issue(
                project,
                base_practice_dir,
                diff_text,
                existing_base_tests,
                expected_test_changes,
                deps_dir,
            )
        except (OSError, shutil.Error, subprocess.CalledProcessError) as exc:
            # The diff is untrusted: one that the copies cannot be built from fails the check.
            message = f"Could not set up the check copy from this diff: {exc}"[:700]
            issue = {"kind": "script-failure", "message": message, "location": "."}
        return ScriptCheckOutcome(
            passed=issue is None,
            diff_text=diff_text,
            changed_paths=changed_paths,
            modified_existing_tests=modified_existing_tests,
            issues=[issue] if issue else [],
        )

    with tempfile.TemporaryDirectory() as check_tmp:
        tmp_root = Path(check_tmp)
        candidate_copy = tmp_root / "candidate"
        materialize_throwaway_copy(base_practice_dir, diff_text, candidate_copy)

        # 1. Ruff lint check
        lint = [RUFF_BIN, "check", "--no-cache", "--no-respect-gitignore", "."]
        ruff_res = run_confined(lint, candidate_copy)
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
        pytest_res = run_confined(PYTEST_CMD, candidate_copy)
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

        base_cmd = list(PYTEST_CMD)
        exempt = {
            item.get("test_name", "").strip() for item in expected_test_changes
        } - {""}
        if exempt:
            collect = [*PYTEST_CMD, "--collect-only", "-o", "addopts="]
            listed = run_confined(collect, base_test_copy).stdout
            for node_id in listed.splitlines():
                bare = node_id.split("[")[0]
                if "::" in node_id and exempt & {node_id, bare, bare.split("::")[-1]}:
                    base_cmd.append(f"--deselect={node_id}")

        base_res = run_confined(base_cmd, base_test_copy)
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

        # 4. Optional hidden check tests (copied in ONLY after Developer has exited)
        if hidden_tests_dir is not None and hidden_tests_dir.is_dir():
            hidden_copy = tmp_root / "hidden_tests_check"
            materialize_throwaway_copy(base_practice_dir, diff_text, hidden_copy)
            hidden_dst = hidden_copy / "tests" / "_hidden_check"
            shutil.copytree(hidden_tests_dir, hidden_dst)
            hidden_res = run_confined([*PYTEST_CMD, str(hidden_dst)], hidden_copy)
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
                            "message": f"Hidden check tests failed:\n{out}",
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


def _runtime_copies(repo_root: Path, index_env: dict[str, str], changed: list[str]) -> None:
    """Stage .claude/.github copies of changed agents and skills with the installed renderer."""

    def git(*args: str, data: bytes | None = None) -> bytes:
        return subprocess.run(
            ["git", *args],
            cwd=repo_root,
            env=index_env,
            input=data,
            capture_output=True,
            check=True,
        ).stdout

    for rel in changed:
        parts = rel.split("/")
        if len(parts) < 3 or parts[0] != "pipeline" or parts[1] not in {"agents", "skills"}:
            continue
        if is_protected(rel):
            continue
        if parts[1] == "agents":
            if len(parts) != 3 or not rel.endswith(".md"):
                continue
            stem = parts[-1].removesuffix(".md")
            targets = {
                f".claude/agents/{stem}.md": "claude",
                f".github/agents/{stem}.agent.md": "copilot",
            }
        else:
            tail = "/".join(parts[2:])
            targets = {f".claude/skills/{tail}": None, f".github/skills/{tail}": None}
        present = git("ls-files", "-z", "--", rel)
        for dst, runtime in targets.items():
            if not present:
                git("update-index", "--force-remove", dst)
                continue
            content = git("show", f":{rel}")
            if runtime:
                content = render_agent_markdown(content.decode("utf-8"), runtime).encode("utf-8")
            blob = git("hash-object", "-w", "--stdin", data=content).decode().strip()
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{dst}")


def deliver_diff_to_branch(
    repo_root: Path,
    base_commit: str,
    branch_name: str,
    diff_text: str,
    task_title: str,
    target: str = "practice",
) -> str:
    """Commit `diff_text` onto `branch_name` through a temporary index.

    Nothing is checked out, so no file (locked answers included) is written to disk and no
    hook runs.
    """
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

        def git(*args: str, data: str | None = None) -> str:
            raw = None if data is None else data.encode("utf-8", "surrogateescape")
            res = subprocess.run(
                ["git", *SAFE_GIT, *args],
                cwd=repo_root,
                env=env,
                input=raw,
                capture_output=True,
                check=True,
            )
            return res.stdout.decode("utf-8", "surrogateescape").strip()

        git("read-tree", base_commit)
        prefix = ["--directory=practice-repo"] if target == "practice" else []
        git("apply", "--cached", *prefix, "--whitespace=nowarn", "-", data=diff_text)
        if target == "repo":
            changed = git("diff", "--cached", "--name-only", "-z", "--no-renames", base_commit)
            _runtime_copies(repo_root, env, [p for p in changed.split("\0") if p])
        tree = git("write-tree")
        commit = git("commit-tree", tree, "-p", base_commit, "-m", f"feat(task): {task_title}")
        git("update-ref", f"refs/heads/{branch_name}", commit)
    return branch_name
