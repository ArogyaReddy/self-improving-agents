"""Task prompts shared by the live pipeline and replay, so both measure the same agent."""

from __future__ import annotations

import json
from typing import Any

DIFF_LIMIT = 16000
REPO_CONTEXT = (
    "This task changes the pipeline's own code (tools/, tests/, pipeline/, docs/), not the "
    "Mini-ROLL app. Some paths are protected and tests needing the host are skipped here."
)


def planner_prompt(request: str, target: str) -> str:
    if target == "repo":
        where = f"{REPO_CONTEXT} Inspect the repository"
        tests = "Include a test file under tests/ in scope_paths"
    else:
        where = "Inspect the Mini-ROLL codebase"
        tests = "Include tests/test_mini_roll.py (or a new file under tests/) in scope_paths"
    return (
        f"{where} in the current working directory and produce a complete task specification "
        f"and implementation plan for this request:\n\n{request}\n\n{tests} so the Developer "
        "writes direct tests."
    )


def developer_prompt(task_plan: dict[str, Any], target: str = "practice") -> str:
    where = f"{REPO_CONTEXT}\n\n" if target == "repo" else ""
    name = "repository" if target == "repo" else "Mini-ROLL"
    return (
        f"{where}Implement the following approved task specification and plan in the current "
        f"{name} workspace. Stay strictly within scope_paths and run pytest and ruff check . "
        f"before finishing:\n\n{json.dumps(task_plan, indent=2)}"
    )


def reviewer_prompt(task_plan: dict[str, Any], diff_text: str) -> str:
    cut = "\n(diff truncated: read the files)" if len(diff_text) > DIFF_LIMIT else ""
    return (
        "Review the workspace changes against this task specification and diff. Return "
        "passed=true with issues=[] only if every criterion is satisfied:\n\n"
        f"## Task Specification\n{json.dumps(task_plan, indent=2)}\n\n"
        f"## Unified Diff\n```diff\n{diff_text[:DIFF_LIMIT]}\n```{cut}"
    )


def tester_prompt(task_plan: dict[str, Any], target: str = "practice") -> str:
    if target == "repo":
        return (
            f"{REPO_CONTEXT} There is no web app to start. Exercise the changed behaviour as its "
            "user would, by running the affected commands, functions and tests, against every "
            f"acceptance criterion. Do NOT edit any workspace files:\n\n"
            f"{json.dumps(task_plan, indent=2)}"
        )
    return (
        "Exercise the running Mini-ROLL application in this throwaway workspace as a real user "
        "against every acceptance criterion (start `python -m mini_roll.server --port "
        "<ephemeral>` in background, test via HTTP and Playwright Chrome with `--no-sandbox` "
        "when ui_check_required is true, then stop the server). Do NOT edit any workspace "
        f"files:\n\n{json.dumps(task_plan, indent=2)}"
    )
