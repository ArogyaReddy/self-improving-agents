"""Advisor rule proposals: one-line role rules learned from a reported miss."""

from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path
from typing import Any

from tools.progress import run_agent
from tools.rules_home import approved_path, rejected_path
from tools.schemas import RULE_PROPOSAL_SCHEMA, validate_role_rule, validate_rule_proposal

REJECTED_RULES_LOG = "pipeline-rejected-changes/rules.md"
REJECTED_RULES_HEADER = (
    "# Rejected Role Rules\n\n"
    "Every rejected Advisor rule proposal is logged here so it is never proposed again.\n\n"
    "| Date | Role | Rule |\n"
    "|---|---|---|\n"
)


def _rejected_rules_path(repo_root: Path) -> Path:
    path = rejected_path(repo_root, REJECTED_RULES_LOG)
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(REJECTED_RULES_HEADER, encoding="utf-8")
    return path


def propose_rule(
    repo_root: Path, adapter: Any, miss: str, task_plan: dict[str, Any]
) -> dict[str, Any]:
    """Run the Advisor once in a throwaway workspace holding only the miss, the task and the
    rejected-rules log, and return its validated rule proposal."""
    rejected_path = _rejected_rules_path(repo_root)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        work_dir = tmp_root / "learn_work"
        work_dir.mkdir(parents=True)
        (work_dir / "miss.md").write_text(miss.strip() + "\n", encoding="utf-8")
        (work_dir / "task.json").write_text(
            json.dumps(task_plan, indent=2) + "\n", encoding="utf-8"
        )
        (work_dir / "rules.md").write_bytes(rejected_path.read_bytes())

        prompt = (
            "A miss was reported after a pipeline run. Read miss.md (what was missed), "
            "task.json (that run's task plan) and rules.md (rules rejected before; never "
            "repeat one) in your current directory. Propose exactly one short, generalizable "
            "rule for the Planner, Analyzer, Developer or Tester that would have caught this "
            "miss. The rule must be a single line of at most 300 characters. Return JSON with "
            "'summary', 'rationale', 'role' (one of planner, analyzer, developer, tester) and "
            "'rule'."
        )
        res = run_agent(
            adapter,
            role="advisor",
            prompt=prompt,
            work_dir=work_dir,
            session_meta_dir=tmp_root / "meta",
            resume=False,
            json_schema=RULE_PROPOSAL_SCHEMA,
            validator=validate_rule_proposal,
        )
        adapter.cleanup_session_transcript(work_dir)

    assert res.structured is not None
    return res.structured


def approve_rule(repo_root: Path, role: str, rule: str) -> Path:
    """Append `rule` to `pipeline/rules/<role>.md`, once."""
    validate_role_rule(role, rule)
    path = approved_path(repo_root, role)
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if rule in existing.splitlines():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        if existing and not existing.endswith("\n"):
            handle.write("\n")
        handle.write(rule + "\n")
    return path


def reject_rule(repo_root: Path, role: str, rule: str) -> Path:
    """Log a rejected rule proposal so the Advisor never proposes it again."""
    validate_role_rule(role, rule)
    path = _rejected_rules_path(repo_root)
    today = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    clean_rule = rule.replace("|", "/").strip()
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"| {today} | {role} | {clean_rule} |\n")
    return path
