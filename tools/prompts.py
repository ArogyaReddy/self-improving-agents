"""Task prompts shared by the live pipeline and replay, so both measure the same agent."""

from __future__ import annotations

import json
from typing import Any

DIFF_LIMIT = 16000
REPO_CONTEXT = (
    "This task changes the pipeline's own code (tools/, tests/, pipeline/, docs/), not the "
    "Mini-ROLL app. Some paths are protected and tests needing the host are skipped here."
)
PROJECT_CONTEXT = (
    "This task changes the files of a separate target project repository. Discover its layout "
    "yourself and run the verify commands configured for it before finishing."
)


def planner_prompt(request: str, target: str) -> str:
    if target == "repo":
        where = f"{REPO_CONTEXT} Inspect the repository"
        tests = "Include a test file under tests/ in scope_paths"
    elif target == "project":
        where = f"{PROJECT_CONTEXT} Inspect the repository"
        tests = "Include a test file for the change in scope_paths"
    else:
        where = "Inspect the Mini-ROLL codebase"
        tests = "Include tests/test_mini_roll.py (or a new file under tests/) in scope_paths"
    return (
        f"{where} in the current working directory and produce a complete task specification "
        f"and implementation plan for this request:\n\n{request}\n\n{tests} so the Developer "
        "writes direct tests."
    )


def _spec(task_plan: dict[str, Any]) -> str:
    """The task as agents see it. A lite task names no files, so it must not show an empty list."""
    return json.dumps({k: v for k, v in task_plan.items() if k != "scope_paths" or v}, indent=2)


def developer_prompt(
    task_plan: dict[str, Any], target: str = "practice", notes: list[str] | None = None
) -> str:
    if target == "repo":
        where = f"{REPO_CONTEXT}\n\n"
    elif target == "project":
        where = f"{PROJECT_CONTEXT}\n\n"
    else:
        where = ""
    if not task_plan["scope_paths"]:
        if target == "repo":
            where += (
                "No plan lists the files: change what the goal needs. Never edit .claude/, "
                ".github/ or other protected paths; agent and skill copies are generated from "
                "pipeline/.\n\n"
            )
        else:
            where += "No plan lists the files: change only what the goal needs.\n\n"
    if target == "repo":
        name = "repository"
    elif target == "project":
        name = "project"
    else:
        name = "Mini-ROLL"
    closing = (
        "run this project's own configured verify commands"
        if target == "project"
        else "run pytest and ruff check ."
    )
    return (
        f"{where}Implement the following approved task specification and plan in the current "
        f"{name} workspace. Stay strictly within scope_paths and {closing} "
        f"before finishing:\n\n{_spec(task_plan)}"
        + ("\n\nAnalyzer notes to take into account:\n- " + "\n- ".join(notes) if notes else "")
    )


def reviewer_prompt(task_plan: dict[str, Any], diff_text: str, target: str = "practice") -> str:
    cut = "\n(diff truncated: read the files)" if len(diff_text) > DIFF_LIMIT else ""
    where = f"{PROJECT_CONTEXT}\n\n" if target == "project" else ""
    if target == "repo":
        where = (
            "Copies of agents and skills under .claude/ are written at delivery: do not ask "
            "for them.\n\n"
        )
    return (
        f"{where}Review the workspace changes against this task specification and diff. Return "
        "passed=true with issues=[] only if every criterion is satisfied:\n\n"
        f"## Task Specification\n{_spec(task_plan)}\n\n"
        f"## Unified Diff\n```diff\n{diff_text[:DIFF_LIMIT]}\n```{cut}"
    )


def tester_prompt(task_plan: dict[str, Any], target: str = "practice") -> str:
    if target == "repo":
        return (
            f"{REPO_CONTEXT} There is no web app to start. Exercise the changed behaviour as its "
            "user would, by running the affected commands, functions and tests, against every "
            f"acceptance criterion. Do NOT edit any workspace files:\n\n"
            f"{_spec(task_plan)}"
        )
    if target == "project":
        return (
            f"{PROJECT_CONTEXT} There is no web app to start. Run the project's own configured "
            "verify commands and tests against every acceptance criterion. Do NOT edit any "
            f"workspace files:\n\n{_spec(task_plan)}"
        )
    return (
        "Exercise the running Mini-ROLL application in this throwaway workspace as a real user "
        "against every acceptance criterion (start `python -m mini_roll.server --port "
        "<ephemeral>` in background, test via HTTP and Playwright Chrome with `--no-sandbox` "
        "when ui_check_required is true, then stop the server). Do NOT edit any workspace "
        f"files:\n\n{_spec(task_plan)}"
    )
