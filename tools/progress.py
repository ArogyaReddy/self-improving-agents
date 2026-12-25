"""Live status of a run on stderr: one badge and colour per agent, start, heartbeat, end."""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Role:
    badge: str  # keeps the colour where ANSI codes are not rendered (chat, log files)
    ansi: str
    job: str


ROLES = {
    "planner": Role("🟦", "34", "writes the plan"),
    "analyzer": Role("🟪", "35", "checks the plan for blockers"),
    "developer": Role("🟩", "32", "writes the code"),
    "checks": Role("⬜", "37", "tests, lint and scope (no AI)"),
    "reviewer": Role("🟨", "33", "reviews the change"),
    "tester": Role("🟧", "38;5;208", "runs the change and tries to break it"),
    "advisor": Role("🟫", "38;5;130", "proposes a playbook change"),
    "manager": Role("🟥", "31", "you: approve and merge"),
}
HEARTBEAT_SEC = 30.0
log_file: Path | None = None  # set per run, so it can be followed with `tail -f`


def _colour() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return bool(os.environ.get("FORCE_COLOR")) or sys.stderr.isatty()


def _emit(line: str, ansi: str = "") -> None:
    shown = f"\033[{ansi}m{line}\033[0m" if ansi and _colour() else line
    print(shown, file=sys.stderr, flush=True)
    if log_file and log_file.parent.is_dir():
        with log_file.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def say(name: str, message: str) -> None:
    role = ROLES[name]
    _emit(f"[{time.strftime('%H:%M:%S')}] {role.badge} {name.upper():<9} {message}", role.ansi)


def legend() -> None:
    _emit("Who is who:")
    for name, role in ROLES.items():
        _emit(f"  {role.badge} {name.upper():<9} {role.job}", role.ansi)


def _span(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m{secs:02d}s" if minutes else f"{secs}s"


@contextmanager
def stage(name: str, limit_sec: float | None = None) -> Iterator[list[str]]:
    """Announce a step, show it is alive while it runs, and say how it ended.

    Anything appended to the yielded list is added to the closing line.
    """
    say(name, f"▶ started - {ROLES[name].job}")
    began = time.monotonic()
    ended = threading.Event()
    limit = f", limit {int(limit_sec // 60)}m" if limit_sec else ""

    def beat() -> None:
        while not ended.wait(HEARTBEAT_SEC):
            say(name, f"… still working ({_span(time.monotonic() - began)}{limit})")

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    notes: list[str] = []
    try:
        yield notes
    except BaseException as exc:
        ended.set()
        thread.join()
        reason = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
        say(name, f"✖ failed after {_span(time.monotonic() - began)}: {reason}")
        raise
    ended.set()
    thread.join()
    say(name, " ".join([f"✔ done in {_span(time.monotonic() - began)}", *notes]))


def run_agent(adapter: Any, **call: Any) -> Any:
    """`adapter.run_role` with its status shown."""
    with stage(call["role"], getattr(adapter, "timeout_sec", None)) as notes:
        result = adapter.run_role(**call)
        notes.append(f"(${result.cost_usd:.2f})")
    return result
