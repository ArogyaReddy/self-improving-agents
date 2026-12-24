#!/usr/bin/env python3
"""macOS sandbox-exec profile builder and runner for isolated agent sessions (M1a).

Proven properties:
- Denies file-read* and file-write* on the project repository (including exams/),
  global ~/.claude/{skills,agents,plugins,commands,.arog,settings.json},
  ~/.copilot, ~/.agents, and all other sessions' working folders and transcripts.
- Allows ~/.claude/projects/<this-session-cwd-slug> so `claude --resume` works
  without exposing other sessions' transcripts, even when using Keychain OAuth.
- Restricts outbound network to HTTPS (*:443), localhost (*), and unix domain sockets.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

SCRUBBED_ENV_VARS = {
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_PROJECT_DIR",
}


def claude_project_slug(work_dir: Path) -> str:
    """Compute Claude Code's ~/.claude/projects/<slug> folder name for a resolved path."""
    real = str(work_dir.resolve())
    return re.sub(r"[^a-zA-Z0-9]", "-", real)


def _sbpl_quote(path: Path | str) -> str:
    escaped = str(path).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def build_sbpl_profile(
    project_root: Path,
    work_dir: Path,
    extra_deny_paths: Sequence[Path] = (),
    home_dir: Path | None = None,
) -> str:
    """Generate a Seatbelt (.sb) profile for one isolated agent session."""
    home = (home_dir or Path.home()).resolve()
    proj = project_root.resolve()
    resolved_work = work_dir.resolve()
    slug = claude_project_slug(resolved_work)

    claude_dir = home / ".claude"
    deny_subpaths: list[Path] = [
        proj,
        claude_dir / "skills",
        claude_dir / "agents",
        claude_dir / "plugins",
        claude_dir / "commands",
        claude_dir / ".arog",
        claude_dir / "projects",
        home / ".copilot",
        home / ".agents",
        *(p.resolve() for p in extra_deny_paths),
    ]
    deny_literals: list[Path] = [
        claude_dir / "settings.json",
        claude_dir / "CLAUDE.md",
    ]

    subpath_rules = "\n  ".join(f"(subpath {_sbpl_quote(p)})" for p in deny_subpaths)
    literal_rules = "\n  ".join(f"(literal {_sbpl_quote(p)})" for p in deny_literals)
    projects_dir = claude_dir / "projects"
    session_projects_dir = projects_dir / slug

    return f"""(version 1)
(allow default)
(deny file-read* file-write*
  {subpath_rules}
  {literal_rules}
)
(allow file-read* file-write*
  (literal {_sbpl_quote(projects_dir)})
  (subpath {_sbpl_quote(session_projects_dir)})
  (subpath {_sbpl_quote(resolved_work)})
)
(deny network-outbound)
(allow network-outbound
  (remote ip "localhost:*")
  (remote tcp "*:443")
  (remote unix-socket)
)
"""


def build_clean_env(extra_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return environment with nested-session markers scrubbed and auto-updaters off."""
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV_VARS}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    env["DISABLE_AUTOUPDATER"] = "1"
    env["COPILOT_AUTO_UPDATE"] = "false"
    # Prepend external Python 3.12 env bin if installed
    ext_bin = Path.home() / ".axon" / "envs" / "self-improving-agents" / "bin"
    if ext_bin.is_dir():
        env["PATH"] = f"{ext_bin}:{env.get('PATH', '')}"
    if extra_env:
        env.update(extra_env)
    return env


def run_sandboxed(
    profile_path: Path,
    cwd: Path,
    cmd: Sequence[str],
    extra_env: Mapping[str, str] | None = None,
    timeout_sec: float | None = 300.0,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute `cmd` inside `sandbox-exec -f <profile_path>` with a clean environment."""
    full_cmd = ["/usr/bin/sandbox-exec", "-f", str(profile_path.resolve()), *cmd]
    return subprocess.run(
        full_cmd,
        cwd=str(cwd.resolve()),
        env=build_clean_env(extra_env),
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
