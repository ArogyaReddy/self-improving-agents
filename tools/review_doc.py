"""Keep the pipeline review document's table of runs current (ISS-0019)."""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

START = "<!-- pipeline-runs:start -->"
END = "<!-- pipeline-runs:end -->"


def find_review_doc(repo_root: Path) -> Path | None:
    """The newest review report for this repository. Fixed location, so code cannot move it."""
    reports = Path.home() / ".axon" / "docs" / "reports"
    matches = sorted(reports.glob(f"*-{repo_root.name}-pipeline-review.md"))
    return matches[-1] if matches else None


def _run_timestamp(state: dict, run_id: str) -> dt.datetime:
    """Actual creation time, in UTC: the new field, or the legacy run-id prefix."""
    created_at_utc = state.get("created_at_utc")
    if created_at_utc:
        return dt.datetime.fromisoformat(created_at_utc)
    stamp = "-".join(run_id.split("-")[:2])
    return dt.datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=dt.UTC)


def _rows(repo_root: Path) -> list[str]:
    entries = []
    for state_file in (repo_root / "pipeline-runs").glob("*/*/state.json"):
        state = json.loads(state_file.read_text(encoding="utf-8"))
        if "mode" not in state:
            continue
        entries.append((state_file, state))
    entries.sort(key=lambda e: _run_timestamp(e[1], e[1].get("run_id") or e[0].parent.name))

    rows = []
    for state_file, state in entries:
        task_file = state_file.with_name("task.json")
        text = task_file.read_text(encoding="utf-8") if task_file.is_file() else ""
        issues = sorted(set(re.findall(r"ISS-\d+", f"{text} {state.get('goal', '')}")))
        note = state.get("branch") or state.get("stop_reason") or ""
        note = " ".join(str(note).split())
        rows.append(
            f"| {state['run_id']} | {state.get('target', 'practice')} | {state['status']} | "
            f"{', '.join(issues) or '-'} | {str(note).replace('|', '/')[:80]} |"
        )
    return rows


def update_review_doc(repo_root: Path, doc: Path | None = None) -> None:
    doc = doc or find_review_doc(repo_root.resolve())
    if doc is None or not doc.is_file():
        return
    table = "\n".join(
        [
            START,
            "## Pipeline runs",
            "",
            "| Run | Target | Status | Issues | Branch or reason |",
            "|---|---|---|---|---|",
            *_rows(repo_root),
            END,
        ]
    )
    text = doc.read_text(encoding="utf-8")
    lines = text.split("\n")
    if START not in text and END not in text:
        text = f"{text.rstrip()}\n\n{table}\n"
    elif lines.count(START) == lines.count(END) == 1 and lines.index(START) < lines.index(END):
        first, last = lines.index(START), lines.index(END)
        text = "\n".join([*lines[:first], table, *lines[last + 1 :]])
    else:
        return  # a hand-edited or broken marker pair: never guess what to overwrite
    doc.write_text(text, encoding="utf-8")
