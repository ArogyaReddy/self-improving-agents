#!/usr/bin/env python3
"""macOS sandbox-exec profile builder and runner for isolated agent sessions (M1a).

Agent sessions can read and write their own workspace, read what the CLI needs to start, and
reach localhost only (the model provider is reached through tools/egress_proxy.py). Script
checks run agent-written code under a stricter profile.
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

SCRUBBED_ENV_VARS = {
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_PROJECT_DIR",
    # Forces the child CLI back to the default permission mode, so it cannot edit files.
    "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB",
}


MODEL_AUTH_VARS = {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "COPILOT_GITHUB_TOKEN"}
SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|_KEY$|APIKEY)", re.IGNORECASE)


def claude_project_slug(work_dir: Path) -> str:
    """Compute Claude Code's ~/.claude/projects/<slug> folder name for a resolved path."""
    real = str(work_dir.resolve())
    return re.sub(r"[^a-zA-Z0-9]", "-", real)


def _sbpl_quote(path: Path | str) -> str:
    escaped = str(path).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


ENV_ROOT = Path.home() / ".axon" / "envs" / "self-improving-agents"


# Headless Chrome ignores TMPDIR for its profile lock and socket.
CHROME_TEMP = r"^/private/var/folders/[^/]+/[^/]+/[TC]/\.?(com\.google\.Chrome|org\.chromium)"


# Ways to start a program outside the sandbox.
NO_ESCAPE = "(deny job-creation)\n(deny lsopen)\n(deny appleevent-send)"


def python_read_paths(python_bin: str) -> list[Path]:
    """Directories a Python interpreter needs: its environment and its real installation."""
    path = Path(python_bin)
    return [path.parent.parent, path.resolve().parent.parent]


def _rules(paths: Sequence[Path]) -> str:
    return "\n  ".join(f"(subpath {_sbpl_quote(p)})" for p in paths)


def _fixed_folder(path: Path) -> Path:
    """Resolve a folder an agent can write to, refusing one it swapped for a link."""
    if path.is_symlink():
        raise RuntimeError(f"planted_symlink: {path.name}")
    return path.resolve()


def _pin(roots: Sequence[Path]) -> str:
    """A session may change what is inside its folders, never move or replace them."""
    literals = " ".join(f"(literal {_sbpl_quote(p)})" for p in roots)
    return f"(deny file-write-unlink file-write-create {literals})"


def _filesystem_rules(
    deny_read: Sequence[Path], allow_read: Sequence[Path], allow_write: Sequence[Path]
) -> str:
    """Reads are denied for private trees, writes are denied everywhere, then re-allowed."""
    return f"""(deny file-read*
  {_rules(deny_read)}
)
(allow file-read-metadata)
(allow file-read*
  {_rules([*allow_read, *allow_write])}
)
(deny file-write*)
(allow file-write*
  {_rules(allow_write)}
  (subpath "/dev")
)"""


def build_sbpl_profile(
    project_root: Path,
    work_dir: Path,
    extra_deny_paths: Sequence[Path] = (),
    home_dir: Path | None = None,
    write_dirs: Sequence[Path] = (),
    session_id: str | None = None,
) -> str:
    """Generate a Seatbelt (.sb) profile for one isolated agent session."""
    home = (home_dir or Path.home()).resolve()
    proj = project_root.resolve()
    work = _fixed_folder(work_dir)
    claude_dir = home / ".claude"
    session_dir = claude_dir / "projects" / claude_project_slug(work)
    scratch = [_fixed_folder(p) for p in write_dirs]

    deny_read = [
        home,
        proj,
        Path("/private/tmp"),
        Path("/Users", "Shared"),
        *(p.resolve() for p in extra_deny_paths),
    ]
    # What the CLIs need to start, authenticate (Keychain) and drive a browser.
    allow_read = [
        home / "Library" / "Keychains",
        home / "Library" / "Preferences",
        home / "Library" / "Caches" / "ms-playwright",
        home / ".nvm",
        home / ".local" / "bin",
        home / ".local" / "share" / "claude",
        home / ".local" / "share" / "uv",
        ENV_ROOT,
    ]
    allow_write = [
        work,
        session_dir,
        *scratch,
        # Only this session's own folder: the host never sources another session's.
        *([claude_dir / "session-env" / session_id] if session_id else []),
        home / "Library" / "Application Support" / "Google" / "Chrome" / "Crashpad",
        *(
            claude_dir / name
            for name in ("statsig", "debug", "telemetry")
        ),
    ]
    config = re.escape(str(home / ".claude.json"))

    return f"""(version 1)
(allow default)
{NO_ESCAPE}
{_filesystem_rules(deny_read, allow_read, allow_write)}
{_pin([work, *scratch])}
(allow file-read* (regex #"^{config}"))
(allow file-read* file-write* (regex #"{CHROME_TEMP}"))
(deny network-outbound)
(allow network-outbound
  (remote ip "localhost:*")
  (remote unix-socket (path-literal "/private/var/run/mDNSResponder"))
  (remote unix-socket (path-regex #"{CHROME_TEMP}"))
  (remote unix-socket (subpath {_sbpl_quote(work)}))
  {" ".join(f"(remote unix-socket (subpath {_sbpl_quote(p)}))" for p in scratch)}
)
"""


def build_check_profile(
    project_root: Path,
    work_root: Path,
    python_bin: str,
    write_dirs: Sequence[Path] = (),
    read_dirs: Sequence[Path] = (),
) -> str:
    """Profile for running agent-written code in script checks: no secrets, no internet."""
    deny_read = [
        Path.home().resolve(),
        project_root.resolve(),
        Path("/private/tmp"),
        Path("/Users", "Shared"),
    ]
    allow_read = [*python_read_paths(python_bin), ENV_ROOT, *read_dirs]
    roots = [_fixed_folder(p) for p in (work_root, *write_dirs)]
    return f"""(version 1)
(allow default)
{NO_ESCAPE}
(deny mach-lookup (global-name "com.apple.securityd") (global-name "com.apple.SecurityServer"))
{_filesystem_rules(deny_read, allow_read, roots)}
{_pin(roots)}
(deny network-outbound)
(allow network-outbound (remote ip "localhost:*"))
"""


def build_clean_env(extra_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return environment with nested-session markers scrubbed and auto-updaters off."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in SCRUBBED_ENV_VARS and (k in MODEL_AUTH_VARS or not SECRET_NAME.search(k))
    }
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    env["DISABLE_AUTOUPDATER"] = "1"
    env["COPILOT_AUTO_UPDATE"] = "false"
    # Everything started with this environment runs inside sandbox-exec, which cannot nest.
    env["PIPELINE_CONFINED"] = "1"
    # Agents cannot read the user's git config or personal shell wrappers, so hide both.
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["PATH"] = os.pathsep.join(
        p for p in env.get("PATH", "").split(os.pathsep) if "/.claude/" not in p
    )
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
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute `cmd` inside `sandbox-exec -f <profile_path>` with a clean environment."""
    full_cmd = ["/usr/bin/sandbox-exec", "-f", str(profile_path.resolve()), *cmd]
    with subprocess.Popen(
        full_cmd,
        cwd=str(cwd.resolve()),
        env=dict(env) if env is not None else build_clean_env(extra_env),
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        start_new_session=True,
    ) as proc:
        try:
            out, err = proc.communicate(input_text, timeout=timeout_sec)
        finally:
            # Nothing the session left running may outlive it.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
    return subprocess.CompletedProcess(full_cmd, proc.returncode, out, err)
