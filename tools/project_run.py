"""Validation and run-record location for a `--project PATH` run against another repo."""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from tools.project_config import load_project_config
from tools.workspace_checks import ensure_clean, export_workspace, get_head_commit

PIPELINE_HOME = Path.home() / ".axon" / "pipeline"


def project_runs_root(project_root: Path) -> Path:
    """Where this project's run records live, outside both the project and this repo."""
    root = project_root.resolve()
    tag = hashlib.sha256(str(root).encode()).hexdigest()[:8]  # two repos may share a name
    return PIPELINE_HOME / f"{root.name}-{tag}" / "runs"


def validate_project_target(project_root: Path) -> None:
    """Refuse, before any agent or tool call, a project that cannot be run safely."""
    if not project_root.is_dir():
        raise RuntimeError(f"--project {project_root} is not an existing directory")
    res = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"--project {project_root} is not a git repository")
    top = Path(res.stdout.strip())
    if not project_root.samefile(top):  # a diff made below the top lands nothing on the branch
        raise RuntimeError(f"--project must be the top folder of its git repository: {top}")
    if not _git(project_root, "rev-parse", "--verify", "--quiet", "HEAD"):
        raise RuntimeError(f"--project {project_root} has no commit to work from")
    ensure_clean(project_root, "project")
    if rewritten := _rewritten_line_endings(project_root):
        raise RuntimeError(f"git would rewrite the line endings of these files: {rewritten[:5]}")
    if _git(project_root, "show-ref", "refs/heads/task"):
        raise RuntimeError("a branch named 'task' blocks task/<run_id>: rename it first")
    with tempfile.TemporaryDirectory() as tmp:
        export = Path(tmp).resolve() / "export"
        export_workspace(project_root, get_head_commit(project_root), export, "project")
        _require_faithful(project_root, export)
        load_project_config(export)  # the committed config is what will judge the change


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=False).stdout


def _rewritten_line_endings(root: Path) -> list[str]:
    """Files committed with CRLF that the repo's attributes say to store as LF."""
    autocrlf = _git(root, "config", "--get", "core.autocrlf").strip() in (b"true", b"input")
    found = []
    for entry in _git(root, "ls-files", "--eol", "-z").split(b"\0"):
        info, _, name = entry.partition(b"\t")
        stored, _, attributes = os.fsdecode(info).partition("attr/")
        converts = "-text" not in attributes and ("text" in attributes or autocrlf)
        if converts and ("i/crlf" in stored or "i/mixed" in stored):
            found.append(os.fsdecode(name))
    return found


def _require_faithful(root: Path, export: Path) -> None:
    """The agents' copy must be the commit, file for file, with no link leading out of it."""
    escaping: list[str] = []
    differing: list[str] = []
    for entry in _git(root, "ls-tree", "-r", "-z", "HEAD").split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, _kind, oid = meta.decode().split()
        rel = os.fsdecode(name)
        path = export / rel
        if mode == "160000":
            raise RuntimeError(f"submodules are not supported yet: {rel}")
        if mode == "120000":
            if not path.is_symlink():
                differing.append(rel)
            elif os.path.isabs(os.readlink(path)) or not path.resolve().is_relative_to(export):
                escaping.append(rel)
            continue
        if path.is_symlink() or not path.is_file():
            differing.append(rel)
            continue
        data = path.read_bytes()
        algorithm = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
        if algorithm(b"blob %d\0" % len(data) + data).hexdigest() != oid:
            differing.append(rel)
    if escaping:
        raise RuntimeError(f"a symbolic link leads out of the repository: {escaping[:5]}")
    if differing:
        raise RuntimeError(
            "these files do not export as committed (export-ignore, export-subst, line-ending "
            f"rules or a pipeline-runs/ folder): {differing[:5]}"
        )
