"""Validation and run-record location for a `--project PATH` run against another repo."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tools.project_config import load_project_config
from tools.workspace_checks import ensure_clean

PIPELINE_HOME = Path.home() / ".axon" / "pipeline"


def project_runs_root(project_root: Path) -> Path:
    """Where this project's run records live, outside both the project and this repo."""
    return PIPELINE_HOME / project_root.resolve().name / "runs"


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
    ensure_clean(project_root, "project")
    load_project_config(project_root)
