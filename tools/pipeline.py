#!/usr/bin/env python3
"""Main zero-token pipeline orchestrator (`tools/pipeline.py`) driven by `/pipeline`."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.interpreter import ensure_supported_python  # noqa: E402

if __name__ == "__main__":
    ensure_supported_python()

from tools import progress
from tools.learn import approve_rule, propose_rule, reject_rule
from tools.progress import run_agent
from tools.project_run import project_runs_root, validate_project_target
from tools.prompts import developer_prompt, planner_prompt, reviewer_prompt, tester_prompt
from tools.review_doc import update_review_doc
from tools.rules_home import is_installed_copy
from tools.runtimes import (
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_COPILOT_MODEL,
    AgentCallResult,
    ClaudeAdapter,
    CopilotAdapter,
    InfraError,
    RuntimeStoppedError,
    SessionBudgetExceeded,
)
from tools.schemas import (
    ANALYZER_SCHEMA,
    CHECKER_SCHEMA,
    ISSUE_KINDS,
    PLANNER_SCHEMA,
    SchemaValidationError,
    validate_analyzer_output,
    validate_checker_output,
    validate_plan_tree,
    validate_task_plan,
)
from tools.workspace_checks import (
    capture_diff_and_changed_paths,
    create_temp_practice_git_repo,
    deliver_diff_to_branch,
    ensure_clean,
    export_workspace,
    get_head_commit,
    is_protected,
    materialize_throwaway_copy,
    run_script_checks,
)

ROOT = Path(__file__).resolve().parents[1]
MAX_FIX_TRIES = 3
# A session's own budget/credit cap is not a build failure: resume the same session instead.
MAX_BUDGET_RESUMES = 3
# Lite runs start cheap and move up only when something fails or the change is risky.
LITE_DEVELOPER_MODEL = "claude-haiku-5-5"
LITE_EFFORT = "low"
LITE_MAX_FILES = 5
RISKY_PATHS = (
    "tools/pipeline.py",
    "tools/runtimes.py",
    "tools/improve.py",
    "tools/replay.py",
    "mini_roll/data.py",
)
WEB_SUFFIXES = (".html", ".css", ".js")
DOCS_WANTED = re.compile(r"\bdocs/|\bREADME\b|\bplan\b|\breview log\b", re.IGNORECASE)


def changes_web_page(paths: list[str]) -> bool:
    return any(p.endswith(WEB_SUFFIXES) or p.endswith("mini_roll/server.py") for p in paths)


def is_risky(paths: list[str]) -> bool:
    return len(paths) > LITE_MAX_FILES or any(p in RISKY_PATHS for p in paths)


def lite_task(goal: str) -> dict[str, Any]:
    """The task spec of a lite run, written by the script so no agent has to plan it."""
    return {
        "title": goal.strip().splitlines()[0][:72],
        "goal": goal,
        "acceptance_criteria": [goal, "Changed behaviour has a direct test."],
        "ui_check_required": False,
        "scope_paths": [],
        "expected_test_changes": [],
        "assumptions": [],
        "plan_steps": ["Make the smallest change that meets the goal, with a test."],
    }


def default_limits(planned: bool) -> tuple[float, float | None]:
    """(session, task) spend caps in USD: planning reads far more than a lite run does.

    The task cap is None by default; it only becomes numeric when the Manager passes
    --max-task-usd explicitly.
    """
    return (3.0, None) if planned else (0.80, None)


def autostart_opt_out(repo_root: Path) -> bool:
    """True if a project's Manager has opted out of the /pipeline autostart hook.

    Opt-out is a `.pipeline-no-autostart` marker file at the repo root, or
    PIPELINE_AUTOSTART set to "0"/"false" (case-insensitive) in the environment.
    Never writes the marker itself; it only reads the current state.
    """
    if (repo_root / ".pipeline-no-autostart").exists():
        return True
    return os.environ.get("PIPELINE_AUTOSTART", "").strip().lower() in ("0", "false")


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def generate_run_id() -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d-%I%M%S%p").upper()
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


def save_run_state(run_dir: Path, state: dict[str, Any]) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "state.json").write_text(
        json.dumps(state, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    if "findings" in state:
        (run_dir / "findings.json").write_text(
            json.dumps(state["findings"], indent=2) + "\n",
            encoding="utf-8",
        )


def format_plan_markdown(task_plan: dict[str, Any], analyzer: dict[str, Any] | None = None) -> str:
    lines = [
        f"# Task Plan: {task_plan['title']}",
        "",
        f"**Goal:** {task_plan['goal']}",
        f"**UI Check Required:** `{task_plan['ui_check_required']}`",
        "",
        "## Acceptance Criteria",
        *[f"- {c}" for c in task_plan["acceptance_criteria"]],
        "",
        "## Allowed Scope Paths",
        *[f"- `{p}`" for p in task_plan["scope_paths"]],
        "",
        "## Expected Existing Test Changes",
    ]
    if task_plan.get("expected_test_changes"):
        for item in task_plan["expected_test_changes"]:
            lines.append(f"- `{item['test_name']}`: {item['reason']}")
    else:
        lines.append("- *(none)*")

    lines.extend(["", "## Assumptions"])
    if task_plan.get("assumptions"):
        for a in task_plan["assumptions"]:
            lines.append(f"- **[{a['status']}]** {a['statement']} *(verify: {a['verification']})*")
    else:
        lines.append("- *(none)*")

    lines.extend(["", "## Implementation Steps"])
    for idx, step in enumerate(task_plan["plan_steps"], start=1):
        lines.append(f"{idx}. {step}")

    if analyzer:
        lines.extend(["", "## Analyzer Verdict", f"- **Approved:** `{analyzer['approved']}`"])
        for b in analyzer.get("blockers", []):
            lines.append(f"- **Blocker:** {b}")
        for n in analyzer.get("notes", []):
            lines.append(f"- **Note:** {n}")

    return "\n".join(lines) + "\n"


def flatten_tasks(plan_tree: dict[str, Any]) -> list[dict[str, Any]]:
    """Every task across the tree, in build order, each paired with its feature/story index.

    Each entry's `task` is the actual dict node inside `plan_tree` (not a copy), so mutating
    it (e.g. appending scope_paths on a WAITING_FOR_SCOPE resume) mutates the plan tree itself.
    """
    flat: list[dict[str, Any]] = []
    for fi, feature in enumerate(plan_tree["features"]):
        for si, story in enumerate(feature["stories"]):
            for task in story["tasks"]:
                flat.append({"task": task, "feature_index": fi, "story_index": si})
    flat.sort(key=lambda entry: entry["task"]["order"])
    return flat


def iter_stories(plan_tree: dict[str, Any]) -> Any:
    """Every story across the tree, each paired with its feature and the two indices."""
    for fi, feature in enumerate(plan_tree["features"]):
        for si, story in enumerate(feature["stories"]):
            yield {"feature_index": fi, "story_index": si, "feature": feature, "story": story}


def tree_counts(plan_tree: dict[str, Any]) -> dict[str, int]:
    stories = [s for item in iter_stories(plan_tree) for s in [item["story"]]]
    tasks = [t for s in stories for t in s["tasks"]]
    return {
        "features": len(plan_tree["features"]),
        "stories": len(stories),
        "tasks": len(tasks),
    }


def _is_last_task_of_story(flat: list[dict[str, Any]], idx: int) -> bool:
    """Assumes each story's tasks are contiguous in the whole-plan `order` sequence."""
    if idx == len(flat) - 1:
        return True
    cur, nxt = flat[idx], flat[idx + 1]
    return not (
        nxt["feature_index"] == cur["feature_index"] and nxt["story_index"] == cur["story_index"]
    )


def _story_task_plan(
    plan_tree: dict[str, Any],
    story: dict[str, Any],
    cumulative_scope: list[str],
    broaden_to_whole_plan: bool,
    expected_changes: list[dict[str, str]],
) -> dict[str, Any]:
    """A synthetic task_plan for the story-level Reviewer/Tester pass."""
    if broaden_to_whole_plan:
        acceptance_criteria = [
            ac for item in iter_stories(plan_tree) for ac in item["story"]["acceptance_criteria"]
        ]
    else:
        acceptance_criteria = story["acceptance_criteria"]
    return {
        "title": f"{plan_tree['title']}: {story['name']}",
        "goal": plan_tree["requirement"],
        "acceptance_criteria": acceptance_criteria,
        "ui_check_required": any(t.get("ui_check_required") for t in story["tasks"]),
        "scope_paths": cumulative_scope,
        "expected_test_changes": expected_changes,
        "assumptions": [],
        "plan_steps": [p for t in story["tasks"] for p in t.get("plan_steps", [])],
    }


def _node_marker(status: str) -> str:
    return {"done": "[x]", "running": "[~]"}.get(status, "[ ]")


def format_tree_markdown(
    plan_tree: dict[str, Any],
    analyzer: dict[str, Any] | None = None,
    node_status: dict[str, str] | None = None,
    max_task_usd: float | None = None,
) -> str:
    node_status = node_status or {}
    counts = tree_counts(plan_tree)
    lines = [
        f"# Plan: {plan_tree['title']}",
        "",
        f"**Requirement:** {plan_tree['requirement']}",
        f"**Counts:** {counts['features']} feature(s), {counts['stories']} story/ies, "
        f"{counts['tasks']} task(s)",
    ]
    if max_task_usd is not None:
        lines.append(f"**Max total spend:** ${max_task_usd:.2f}")
    lines.extend(["", "## Tree"])
    for fi, feature in enumerate(plan_tree["features"]):
        lines.append(
            f"- {_node_marker(node_status.get(f'feature:{fi}', 'pending'))} "
            f"Feature: {feature['name']}"
        )
        for si, story in enumerate(feature["stories"]):
            lines.append(
                f"  - {_node_marker(node_status.get(f'story:{fi}:{si}', 'pending'))} "
                f"Story: {story['name']}"
            )
            for ac in story["acceptance_criteria"]:
                lines.append(f"    - AC: {ac}")
            for task in story["tasks"]:
                task_key = f"task:{task['order']}"
                lines.append(
                    f"    - {_node_marker(node_status.get(task_key, 'pending'))} "
                    f"Task {task['order']}: {task['title']}"
                )
                for ac in task["acceptance_criteria"]:
                    lines.append(f"      - AC: {ac}")
                for p in task["scope_paths"]:
                    lines.append(f"      - scope: `{p}`")

    if analyzer:
        lines.extend(["", "## Analyzer Verdict", f"- **Approved:** `{analyzer['approved']}`"])
        for b in analyzer.get("blockers", []):
            lines.append(f"- **Blocker:** {b}")
        for n in analyzer.get("notes", []):
            lines.append(f"- **Note:** {n}")

    return "\n".join(lines) + "\n"


def _save_tree_progress(
    run_dir: Path, state: dict[str, Any], plan_tree: dict[str, Any], node_status: dict[str, str]
) -> None:
    max_task_usd = (state.get("plan_summary") or {}).get("max_task_usd")
    (run_dir / "plan.md").write_text(
        format_tree_markdown(plan_tree, state.get("analyzer"), node_status, max_task_usd),
        encoding="utf-8",
    )
    save_run_state(run_dir, state)


def _dispatch_plan_shape(raw: Any) -> tuple[dict[str, Any], bool]:
    """A plan is a tree when it carries a `features` key, else today's flat task."""
    if isinstance(raw, dict) and "features" in raw:
        return validate_plan_tree(raw), True
    return validate_task_plan(raw), False


def _load_validated_plan(run_dir: Path) -> tuple[dict[str, Any], bool]:
    """A saved `task.json` is a tree plan when it carries a `features` key, else a flat task."""
    return _dispatch_plan_shape(json.loads((run_dir / "task.json").read_text(encoding="utf-8")))


def _validate_planner_structured(raw: Any, role: str) -> tuple[dict[str, Any], bool]:
    """Validate a fresh Planner reply, tree-shaped or (for compatibility) flat.

    Kept separate from the agent call's own `validator=` so a flat reply is still valid: the
    right validator (tree vs. flat) can only be chosen after seeing which shape came back.
    """
    try:
        return _dispatch_plan_shape(raw)
    except SchemaValidationError as exc:
        raise RuntimeStoppedError(f"invalid_findings_schema ({role}): {exc}") from exc


def _show_status_in(run_dir: Path) -> None:
    progress.log_file = run_dir / "progress.log"
    progress.legend()
    progress.say("manager", f"run {run_dir.name} - follow with: tail -f {progress.log_file}")


def _record_call(
    run_dir: Path, state: dict[str, Any], res: AgentCallResult, max_task_usd: float | None
) -> None:
    replies = run_dir / "replies"
    replies.mkdir(parents=True, exist_ok=True)
    name = f"{len(state['calls']) + 1:02d}-{res.role}.txt"
    (replies / name).write_text(res.raw_text, encoding="utf-8")
    state["calls"].append(
        {
            "role": res.role,
            "session_id": res.session_id,
            "resume": res.resume,
            "cost_usd": round(res.cost_usd, 6),
            "credits": round(res.credits, 4),
            "input_tokens": res.input_tokens,
            "output_tokens": res.output_tokens,
        }
    )
    state["total_cost_usd"] = round(float(state["total_cost_usd"]) + res.cost_usd, 6)
    state["total_credits"] = round(float(state["total_credits"]) + res.credits, 4)
    state["input_tokens"] = int(state["input_tokens"]) + res.input_tokens
    state["output_tokens"] = int(state["output_tokens"]) + res.output_tokens
    save_run_state(run_dir, state)  # the cost is spent even if the run stops here
    if max_task_usd is not None and state["total_cost_usd"] > max_task_usd:
        raise RuntimeStoppedError(
            f"task_budget_exceeded: ${state['total_cost_usd']:.2f} > ${max_task_usd:.2f}"
        )


def _call_with_budget_resume(
    adapter: Any,
    run_dir: Path,
    state: dict[str, Any],
    max_task_usd: float | None,
    **call_kwargs: Any,
) -> AgentCallResult:
    """Resume the same session automatically on `SessionBudgetExceeded`.

    A session hitting its own budget/credit cap is not a build failure, so up to
    `MAX_BUDGET_RESUMES` times the same session_id is resumed instead of stopping the run.
    Every discarded (resumed) attempt's spend is recorded right away via `_record_call`,
    since only the final attempt's result (or failure) is handled by the caller as usual.
    """
    session_id = call_kwargs.get("session_id") or str(uuid.uuid4())
    call_kwargs["session_id"] = session_id
    for _ in range(MAX_BUDGET_RESUMES):
        try:
            return run_agent(adapter, **call_kwargs)
        except SessionBudgetExceeded as exc:
            partial = AgentCallResult(
                role=call_kwargs["role"],
                session_id=session_id,
                resume=call_kwargs.get("resume", False),
                raw_text=str(exc),
                structured=None,
                cost_usd=exc.cost_usd,
                credits=0.0,
                input_tokens=0,
                output_tokens=0,
                cli_version=adapter.get_cli_version(),
                model=getattr(adapter, "model", ""),
            )
            _record_call(run_dir, state, partial, max_task_usd)
            call_kwargs["resume"] = True
    return run_agent(adapter, **call_kwargs)


def _keep_partial_work(run_dir: Path, dev_work: Path, base: Path) -> None:
    """A stopped session's edits are paid for: save them before the workspace is removed."""
    diff, changed = capture_diff_and_changed_paths(dev_work, base)
    if changed:
        (run_dir / "diff.patch").write_bytes(diff.encode("utf-8", "surrogateescape"))
        progress.say("manager", f"partial work saved: {run_dir / 'diff.patch'}")


def _developer_failed(exc: RuntimeStoppedError) -> bool:
    """Only the Developer's own timeouts and budget stops say something about its playbook."""
    return not isinstance(exc, InfraError) and "developer" in str(exc)


def _finalize_stopped(
    adapter: Any,
    repo_root: Path,
    run_dir: Path,
    state: dict[str, Any],
    reason: str,
    add_script_finding: bool = False,
    cost_usd: float = 0.0,
) -> dict[str, Any]:
    state["status"] = "STOPPED"
    state["stop_reason"] = reason
    progress.say("manager", f"■ run stopped: {reason}")
    state["total_cost_usd"] = round(float(state["total_cost_usd"]) + cost_usd, 6)
    if add_script_finding and not state["findings"]:
        state["findings"].append(
            {
                "kind": "script-failure",
                "message": reason,
                "location": "pipeline",
                "source": "pipeline",
            }
        )
    save_run_state(run_dir, state)
    _notify_improvement_trigger(repo_root, run_dir, state, adapter)
    return state


def _notify_improvement_trigger(
    repo_root: Path,
    run_dir: Path,
    state: dict[str, Any],
    adapter: Any,
) -> None:
    """When 3 tasks hit the same issue kind, start the improvement round (it then pauses)."""
    from tools.improve import evaluate_trigger_status, start_improvement_round

    if state.get("target") == "project":
        return
    update_review_doc(repo_root)
    if state.get("target") == "repo":
        return
    trigger = evaluate_trigger_status(repo_root, state["playbook_hash"])
    state["improvement_trigger"] = trigger
    save_run_state(run_dir, state)
    if not trigger["triggered"]:
        return
    try:
        state["improvement_round"] = start_improvement_round(
            repo_root, adapter, trigger, state["playbook_hash"]
        )
    except (RuntimeError, OSError) as exc:  # the task result stands even if drafting fails
        state["improvement_error"] = str(exc)
    save_run_state(run_dir, state)


def _auto_rule_message(state: dict[str, Any]) -> str:
    """A concise miss description built from whichever auto-propose trigger holds."""
    if state.get("stop_reason"):
        return f"The run stopped: {state['stop_reason']}"
    if state.get("findings"):
        last = state["findings"][-1]
        return f"A {last.get('kind')} finding was recorded: {last.get('message')}"
    paths = state.get("scope_extended_paths") or []
    return f"The Manager had to hand-extend the plan's scope to cover: {paths}"


def _maybe_auto_propose_rule(
    pipeline_root: Path,
    adapter: Any,
    run_dir: Path,
    state: dict[str, Any],
) -> None:
    """Propose one Advisor rule, exactly once per run, the same way `--report-miss` does.

    Fires when the run just ended STOPPED, ended with at least one recorded finding, or had
    its scope hand-extended by the Manager. `state["auto_rule_handled"]` is set the first time
    this is attempted (whether or not the Advisor call itself succeeds) so repeated --continue
    calls that cycle the same run back through STOPPED or DONE never attempt a second proposal.
    """
    if state.get("auto_rule_handled"):
        return
    if not (
        state.get("status") == "STOPPED" or state.get("findings") or state.get("scope_extended")
    ):
        return

    state["auto_rule_handled"] = True
    previous_status = state["status"]
    message = _auto_rule_message(state)
    task_plan = json.loads((run_dir / "task.json").read_text(encoding="utf-8"))
    adapter.external_project = False  # the Advisor rule is about this repo's own agents
    try:
        proposal = propose_rule(pipeline_root, adapter, message, task_plan)
    except (RuntimeStoppedError, SchemaValidationError, AssertionError) as exc:
        save_run_state(run_dir, state)
        progress.say("manager", f"✖ no rule auto-proposed, run result kept: {exc}")
        return

    state["rule_proposal"] = proposal
    state["rule_previous_status"] = previous_status
    state["rule_pipeline_root"] = str(pipeline_root)
    state["status"] = "WAITING_FOR_APPROVAL"
    save_run_state(run_dir, state)
    progress.say(
        "manager",
        f"⏸ waiting for you: {proposal['role']} rule - {proposal['summary']}",
    )


def run_pipeline_start(
    repo_root: Path,
    adapter: Any,
    goal: str | None = None,
    quick: bool = False,
    task_file: Path | None = None,
    playbook_path: Path | None = None,
    auto_approve: bool = False,
    max_task_usd: float | None = None,
    target: str = "practice",
    lite: bool = False,
    runs_root: Path | None = None,
) -> dict[str, Any]:
    """Start a lite, planned or `--quick` pipeline run."""
    repo_root = repo_root.resolve()
    adapter.external_project = target == "project"
    if target == "project":
        validate_project_target(repo_root)
    else:
        ensure_clean(repo_root, target)
    base_commit = get_head_commit(repo_root)

    playbook_root = ROOT if target == "project" else repo_root
    pb_path = (
        playbook_path
        or (playbook_root / "pipeline" / "skills" / "developer-playbook" / "SKILL.md")
    ).resolve()
    pb_bytes = pb_path.read_bytes()
    pb_hash = sha256_bytes(pb_bytes)

    run_id = generate_run_id()
    runs_dir = runs_root or (repo_root / "pipeline-runs" / "developer")
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    _show_status_in(run_dir)

    state: dict[str, Any] = {
        "run_id": run_id,
        "created_at_utc": dt.datetime.now(dt.UTC).isoformat(),
        "status": "STARTING",
        "mode": "quick" if quick else "planned",
        "target": target,
        "runtime": adapter.runtime_name,
        "cli_version": adapter.get_cli_version(),
        "model": adapter.model,
        "playbook_path": str(pb_path.relative_to(repo_root))
        if pb_path.is_relative_to(repo_root)
        else str(pb_path),
        "playbook_hash": pb_hash,
        "base_commit": base_commit,
        "tries": 0,
        "total_cost_usd": 0.0,
        "total_credits": 0.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "calls": [],
        "findings": [],
        "modified_existing_tests": [],
        "branch": None,
        "stop_reason": None,
    }
    if target == "project":
        state["project_root"] = str(repo_root)

    if lite:
        if not goal:
            raise ValueError("A lite run requires --goal '<request>'")
        state["mode"] = "lite"
        state["goal"] = goal
        task_plan = lite_task(goal)
        (run_dir / "task.json").write_text(
            json.dumps(task_plan, indent=2) + "\n", encoding="utf-8"
        )
        save_run_state(run_dir, state)
        return _execute_build_phase(
            repo_root=repo_root,
            run_dir=run_dir,
            state=state,
            task_plan=task_plan,
            adapter=adapter,
            playbook_text=pb_bytes.decode("utf-8"),
            max_task_usd=max_task_usd,
        )

    if quick:
        if task_file is None:
            raise ValueError("--quick requires --task <task.json>")
        task_plan = validate_task_plan(json.loads(task_file.read_text(encoding="utf-8")))
        (run_dir / "task.json").write_text(
            json.dumps(task_plan, indent=2) + "\n", encoding="utf-8"
        )
        (run_dir / "plan.md").write_text(format_plan_markdown(task_plan), encoding="utf-8")
        save_run_state(run_dir, state)
        return _execute_build_phase(
            repo_root=repo_root,
            run_dir=run_dir,
            state=state,
            task_plan=task_plan,
            adapter=adapter,
            playbook_text=pb_bytes.decode("utf-8"),
            max_task_usd=max_task_usd,
        )

    if not goal and task_file is None:
        raise ValueError("Planned run requires --goal '<request>' or --task <draft.json>")

    user_request = (
        goal
        if goal
        else json.loads(task_file.read_text(encoding="utf-8")).get("goal", "")  # type: ignore[union-attr]
    )
    state["goal"] = user_request

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        plan_work = tmp_root / "plan_work"
        an_work = tmp_root / "analyzer_work"
        meta_dir = tmp_root / "meta"
        base_copy = tmp_root / "base"
        export_workspace(repo_root, base_commit, base_copy, target)
        create_temp_practice_git_repo(base_copy, plan_work)
        create_temp_practice_git_repo(base_copy, an_work)

        planner_sid = str(uuid.uuid4())
        analyzer_sid = str(uuid.uuid4())
        try:
            p_res = _call_with_budget_resume(
                adapter,
                run_dir,
                state,
                max_task_usd,
                role="planner",
                prompt=planner_prompt(user_request, target),
                work_dir=plan_work,
                session_meta_dir=meta_dir / "planner",
                session_id=planner_sid,
                resume=False,
                json_schema=PLANNER_SCHEMA,
                extra_deny_paths=[an_work],
            )
            _record_call(run_dir, state, p_res, max_task_usd)
            assert p_res.structured is not None
            plan, is_tree = _validate_planner_structured(p_res.structured, "planner")

            an_prompt = (
                "Check this task specification and plan against the workspace. "
                "Flag ONLY genuine blockers:\n\n"
                f"{json.dumps(plan, indent=2)}"
            )
            a_res = _call_with_budget_resume(
                adapter,
                run_dir,
                state,
                max_task_usd,
                role="analyzer",
                prompt=an_prompt,
                work_dir=an_work,
                session_meta_dir=meta_dir / "analyzer",
                session_id=analyzer_sid,
                resume=False,
                json_schema=ANALYZER_SCHEMA,
                validator=validate_analyzer_output,
                extra_deny_paths=[plan_work],
            )
            _record_call(run_dir, state, a_res, max_task_usd)
            assert a_res.structured is not None
            analyzer_out = a_res.structured

            # At most ONE blocker fix round (section 3.2)
            if analyzer_out["blockers"]:
                fix_prompt = (
                    "The Analyzer found these blockers in your plan. Fix every blocker and return "
                    "the updated full task specification and plan:\n\n"
                    + "\n".join(f"- {b}" for b in analyzer_out["blockers"])
                )
                p_fix = _call_with_budget_resume(
                    adapter,
                    run_dir,
                    state,
                    max_task_usd,
                    role="planner",
                    prompt=fix_prompt,
                    work_dir=plan_work,
                    session_meta_dir=meta_dir / "planner",
                    session_id=planner_sid,
                    resume=True,
                    json_schema=PLANNER_SCHEMA,
                    extra_deny_paths=[an_work],
                )
                _record_call(run_dir, state, p_fix, max_task_usd)
                assert p_fix.structured is not None
                plan, is_tree = _validate_planner_structured(p_fix.structured, "planner")

                recheck_prompt = (
                    "Re-check ONLY whether your previous blockers are resolved in this updated "
                    f"plan:\n\n{json.dumps(plan, indent=2)}"
                )
                a_fix = _call_with_budget_resume(
                    adapter,
                    run_dir,
                    state,
                    max_task_usd,
                    role="analyzer",
                    prompt=recheck_prompt,
                    work_dir=an_work,
                    session_meta_dir=meta_dir / "analyzer",
                    session_id=analyzer_sid,
                    resume=True,
                    json_schema=ANALYZER_SCHEMA,
                    validator=validate_analyzer_output,
                    extra_deny_paths=[plan_work],
                )
                _record_call(run_dir, state, a_fix, max_task_usd)
                assert a_fix.structured is not None
                analyzer_out = a_fix.structured
        except RuntimeStoppedError as exc:
            return _finalize_stopped(
                adapter, repo_root, run_dir, state, str(exc),
                add_script_finding=_developer_failed(exc), cost_usd=exc.cost_usd,
            )
        finally:
            adapter.cleanup_session_transcript(plan_work)
            adapter.cleanup_session_transcript(an_work)

    (run_dir / "task.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    state["analyzer"] = analyzer_out
    if is_tree:
        state["plan_summary"] = {**tree_counts(plan), "max_task_usd": max_task_usd}
        (run_dir / "plan.md").write_text(
            format_tree_markdown(plan, analyzer_out, max_task_usd=max_task_usd),
            encoding="utf-8",
        )
    else:
        (run_dir / "plan.md").write_text(
            format_plan_markdown(plan, analyzer_out), encoding="utf-8"
        )

    if not auto_approve:
        state["status"] = "WAITING_FOR_GO"
        save_run_state(run_dir, state)
        progress.say("manager", "⏸ waiting for you: read plan.md, then --continue with --yes/--no")
        if target != "project":
            update_review_doc(repo_root)
        return state

    return _execute_phase(
        repo_root=repo_root,
        run_dir=run_dir,
        state=state,
        task_plan=plan,
        is_tree=is_tree,
        adapter=adapter,
        playbook_text=pb_bytes.decode("utf-8"),
        max_task_usd=max_task_usd,
    )


def run_pipeline_continue(
    repo_root: Path,
    adapter: Any,
    run_id: str,
    decision_yes: bool,
    max_task_usd: float | None = None,
    runs_root: Path | None = None,
) -> dict[str, Any]:
    """Resume a paused pipeline run after a Manager `--yes` or `--no` decision."""
    repo_root = repo_root.resolve()
    runs_dir = runs_root or (repo_root / "pipeline-runs" / "developer")
    run_dir = runs_dir / run_id
    state_file = run_dir / "state.json"
    if not state_file.is_file():
        raise FileNotFoundError(f"Unknown run_id '{run_id}' (missing {state_file})")

    state = json.loads(state_file.read_text(encoding="utf-8"))
    _show_status_in(run_dir)
    adapter.external_project = state.get("target") == "project"
    status = state.get("status")

    if status == "WAITING_FOR_GO":
        if not decision_yes:
            return _finalize_stopped(adapter, repo_root, run_dir, state, "manager_no_go")
        task_plan, is_tree = _load_validated_plan(run_dir)
        pb_path = repo_root / state["playbook_path"]
        pb_text = pb_path.read_text(encoding="utf-8")
        try:
            return _execute_phase(
                repo_root=repo_root,
                run_dir=run_dir,
                state=state,
                task_plan=task_plan,
                is_tree=is_tree,
                adapter=adapter,
                playbook_text=pb_text,
                max_task_usd=max_task_usd,
            )
        except KeyboardInterrupt:
            # Put the run back at the GO checkpoint so the same command can be repeated.
            state.update(status="WAITING_FOR_GO", tries=0, findings=[])
            save_run_state(run_dir, state)
            progress.say("manager", f"interrupted: --continue {run_id} --yes restarts the build")
            raise

    if status == "WAITING_FOR_SCOPE":
        if not decision_yes:
            return _finalize_stopped(adapter, repo_root, run_dir, state, "manager_refused_scope")
        task_plan, is_tree = _load_validated_plan(run_dir)
        out_of_scope = state.pop("out_of_scope")
        state["scope_extended"] = True
        state["scope_extended_paths"] = out_of_scope
        if is_tree:
            # current_task_index is only advanced once a task's checks (and, for a story's last
            # task, its Reviewer/Tester) pass, so it still names the task whose Developer session
            # produced this out-of-scope file.
            current_task = flatten_tasks(task_plan)[state.get("current_task_index", 0)]["task"]
            current_task["scope_paths"] += out_of_scope
        else:
            task_plan["scope_paths"] += out_of_scope
        (run_dir / "task.json").write_text(
            json.dumps(task_plan, indent=2) + "\n", encoding="utf-8"
        )
        return _execute_phase(
            repo_root=repo_root,
            run_dir=run_dir,
            state=state,
            task_plan=task_plan,
            is_tree=is_tree,
            adapter=adapter,
            playbook_text=(repo_root / state["playbook_path"]).read_text(encoding="utf-8"),
            max_task_usd=max_task_usd,
            resume_diff=(run_dir / "diff.patch").read_bytes().decode("utf-8", "surrogateescape"),
        )

    if status == "STOPPED" and decision_yes and state.get("current_task_index") is not None:
        plan_tree = validate_plan_tree(
            json.loads((run_dir / "task.json").read_text(encoding="utf-8"))
        )
        return _execute_tree_build_phase(
            repo_root=repo_root,
            run_dir=run_dir,
            state=state,
            plan_tree=plan_tree,
            adapter=adapter,
            playbook_text=(repo_root / state["playbook_path"]).read_text(encoding="utf-8"),
            max_task_usd=max_task_usd,
            resume_diff=(run_dir / "diff.patch").read_bytes().decode("utf-8", "surrogateescape"),
        )

    if status == "WAITING_FOR_APPROVAL" and "rule_proposal" in state:
        return _resume_rule_checkpoint(run_dir, state, decision_yes)

    if status in {"WAITING_FOR_LOCK", "WAITING_FOR_APPROVAL"}:
        from tools.improve import resume_improvement_checkpoint

        return resume_improvement_checkpoint(
            repo_root=repo_root,
            adapter=adapter,
            run_dir=run_dir,
            state=state,
            decision_yes=decision_yes,
        )

    raise RuntimeError(f"Run {run_id} is in status '{status}' and is not awaiting --continue.")


def report_miss(
    repo_root: Path,
    adapter: Any,
    run_id: str,
    kind: str,
    goal: str,
    runs_root: Path | None = None,
    pipeline_root: Path | None = None,
) -> dict[str, Any]:
    """Record a Manager-reported miss on a finished run, then ask the Advisor for one rule.

    `pipeline_root` is this pipeline's own repo (ROOT), where its agent rules live, whether the
    run itself targeted practice, repo or an external --project.
    """
    if kind not in ISSUE_KINDS:
        raise ValueError(f"--kind must be one of {ISSUE_KINDS}, got {kind!r}")
    if not goal or not goal.strip():
        raise ValueError('--report-miss requires a non-empty --goal "<what was missed>"')

    repo_root = repo_root.resolve()
    pipeline_root = (pipeline_root or ROOT).resolve()
    runs_dir = runs_root or (repo_root / "pipeline-runs" / "developer")
    run_dir = runs_dir / run_id
    state_file = run_dir / "state.json"
    if not state_file.is_file():
        raise FileNotFoundError(f"Unknown run_id '{run_id}' (missing {state_file})")

    state = json.loads(state_file.read_text(encoding="utf-8"))
    status = state.get("status")
    if status not in {"DONE", "STOPPED"}:
        raise RuntimeError(
            f"Run {run_id} is '{status}': only a DONE or STOPPED run can report a miss "
            "(finish it or --continue it first)"
        )

    _show_status_in(run_dir)
    message = goal.strip()
    finding = {"kind": kind, "message": message, "location": "manager-report", "source": "manager"}
    state.setdefault("findings", []).append(finding)
    save_run_state(run_dir, state)
    progress.say("manager", f"miss recorded ({kind}): {message}")

    task_plan = json.loads((run_dir / "task.json").read_text(encoding="utf-8"))
    adapter.external_project = False  # the Advisor rule is about this repo's own agents
    try:
        proposal = propose_rule(pipeline_root, adapter, message, task_plan)
    except (RuntimeStoppedError, SchemaValidationError, AssertionError) as exc:
        progress.say("manager", f"✖ no rule proposed, finding kept: {exc}")
        return state

    state["rule_proposal"] = proposal
    state["rule_previous_status"] = status
    state["rule_pipeline_root"] = str(pipeline_root)
    state["status"] = "WAITING_FOR_APPROVAL"
    save_run_state(run_dir, state)
    progress.say(
        "manager",
        f"⏸ waiting for you: {proposal['role']} rule - {proposal['summary']}",
    )
    return state


def _resume_rule_checkpoint(
    run_dir: Path, state: dict[str, Any], decision_yes: bool
) -> dict[str, Any]:
    """Handle `--continue <run_id> --yes|--no` for a reported-miss rule proposal."""
    proposal = state.pop("rule_proposal")
    pipeline_root = Path(state.pop("rule_pipeline_root"))
    state["status"] = state.pop("rule_previous_status")
    if decision_yes:
        saved = approve_rule(pipeline_root, proposal["role"], proposal["rule"])
        hint = "" if is_installed_copy(pipeline_root) else " (commit it to keep it)"
        progress.say("manager", f"rule added to {saved}{hint}")
    else:
        reject_rule(pipeline_root, proposal["role"], proposal["rule"])
        progress.say("manager", "rule rejected and logged, nothing written to pipeline/rules/")
    save_run_state(run_dir, state)
    return state


def _execute_phase(
    repo_root: Path,
    run_dir: Path,
    state: dict[str, Any],
    task_plan: dict[str, Any],
    is_tree: bool,
    adapter: Any,
    playbook_text: str | None,
    max_task_usd: float | None,
    resume_diff: str | None = None,
) -> dict[str, Any]:
    """Dispatch to the tree or flat build phase, whichever the loaded plan shape needs."""
    if is_tree:
        return _execute_tree_build_phase(
            repo_root=repo_root,
            run_dir=run_dir,
            state=state,
            plan_tree=task_plan,
            adapter=adapter,
            playbook_text=playbook_text,
            max_task_usd=max_task_usd,
            resume_diff=resume_diff,
        )
    return _execute_build_phase(
        repo_root=repo_root,
        run_dir=run_dir,
        state=state,
        task_plan=task_plan,
        adapter=adapter,
        playbook_text=playbook_text,
        max_task_usd=max_task_usd,
        resume_diff=resume_diff,
    )


@dataclass
class _AttemptLoopResult:
    """Outcome of one shared Developer/checks/Reviewer/Tester retry sequence."""

    status: str  # "passed" | "exhausted" | "scope_wait"
    diff: str = ""
    changed_paths: list[str] = field(default_factory=list)


def _run_attempt_loop(
    *,
    repo_root: Path,
    run_dir: Path,
    state: dict[str, Any],
    adapter: Any,
    dev_work: Path,
    base_practice: Path,
    meta_dir: Path,
    tmp_root: Path,
    target: str,
    task: dict[str, Any],
    playbook_text: str | None,
    max_task_usd: float | None,
    scope_check_paths: list[str] | None,
    review_subject: dict[str, Any] | None,
    resume_diff: str | None,
    lite: bool,
    call_suffix: str = "",
) -> _AttemptLoopResult:
    """One Developer / script-checks / scope-wait / Reviewer / Tester retry sequence for `task`.

    Shared by the flat and tree build phases, up to `MAX_FIX_TRIES` attempts.

    `scope_check_paths=None` skips the out-of-scope pause entirely (today's lite-run behaviour).
    `review_subject=None` skips the Reviewer/Tester pass once script checks pass (today's
    not-the-last-task-of-a-tree-story behaviour): the caller is given back a "passed" result as
    soon as the task's own checks pass. `review_subject` is what the Reviewer/Tester are told to
    check the diff against: the flat task's own acceptance_criteria, or the tree story's.
    On exhaustion this already saves partial work via `_keep_partial_work` before returning.
    """
    dev_sid = str(uuid.uuid4())
    feedback_issues: list[dict[str, str]] = []
    last_diff = resume_diff or ""
    session_started = False
    use_resume_diff = bool(resume_diff)

    for attempt in range(1, MAX_FIX_TRIES + 1):
        state["tries"] = attempt
        is_resume = session_started
        cheap = (
            {"model": LITE_DEVELOPER_MODEL, "effort": LITE_EFFORT}
            if lite and not is_resume and adapter.runtime_name != "copilot"
            else {}
        )
        if not is_resume:
            notes = state.get("analyzer", {}).get("notes", [])
            dev_prompt = developer_prompt(task, target, notes)
            if feedback_issues:
                dev_prompt += (
                    "\n\nThe work is already in the workspace. Resolve these:\n"
                    f"{json.dumps(feedback_issues, indent=2)}"
                )
        else:
            rerun = (
                "this project's verify commands" if target == "project" else "pytest and ruff"
            )
            dev_prompt = (
                f"Fix attempt {attempt}/{MAX_FIX_TRIES}. Resolve every reported issue below, "
                f"stay strictly within scope_paths, and re-run {rerun}:\n\n"
                f"{json.dumps(feedback_issues, indent=2)}"
            )

        if attempt > 1 or not use_resume_diff:
            d_res = _call_with_budget_resume(
                adapter,
                run_dir,
                state,
                max_task_usd,
                role="developer",
                prompt=dev_prompt,
                work_dir=dev_work,
                session_meta_dir=meta_dir / f"developer{call_suffix}",
                session_id=dev_sid,
                resume=is_resume,
                playbook_text=playbook_text,
                **cheap,
            )
            _record_call(run_dir, state, d_res, max_task_usd)
            session_started = True

        with progress.stage("checks") as notes:
            check = run_script_checks(
                temp_repo=dev_work,
                base_practice_dir=base_practice,
                scope_paths=scope_check_paths,
                expected_test_changes=task.get("expected_test_changes", []),
                target=target,
                deps_dir=repo_root if target == "project" else None,
            )
            notes.append("- passed" if check.passed else "- FAILED, back to developer")
        if check.diff_text:  # a refused diff is empty: keep the last one that was not
            last_diff = check.diff_text
            (run_dir / "diff.patch").write_bytes(
                last_diff.encode("utf-8", "surrogateescape")
            )
        state["modified_existing_tests"] = check.modified_existing_tests

        if scope_check_paths is not None:
            outside = [p for p in check.changed_paths if p not in scope_check_paths]
            if (
                outside
                and check.issues
                and check.issues[0]["message"].startswith("Out-of-scope")
            ):
                state.update(status="WAITING_FOR_SCOPE", out_of_scope=outside)
                save_run_state(run_dir, state)
                progress.say("manager", f"⏸ waiting for you: the plan did not list {outside}")
                return _AttemptLoopResult("scope_wait")

        if not check.passed:
            for iss in check.issues:
                state["findings"].append({**iss, "try": attempt, "source": "script"})
            feedback_issues = check.issues
            save_run_state(run_dir, state)
            continue

        if review_subject is None:
            return _AttemptLoopResult("passed", last_diff, check.changed_paths)

        changed = check.changed_paths
        light_review = lite and not is_resume and not is_risky(changed)
        review_cost = {"effort": LITE_EFFORT} if light_review else {}

        # Reviewer on a fresh throwaway copy (cannot touch dev_work)
        rev_work = tmp_root / f"rev_work{call_suffix}_{attempt}"
        materialize_throwaway_copy(base_practice, last_diff, rev_work)
        try:
            r_res = _call_with_budget_resume(
                adapter,
                run_dir,
                state,
                max_task_usd,
                role="reviewer",
                prompt=reviewer_prompt(review_subject, last_diff, target),
                work_dir=rev_work,
                session_meta_dir=meta_dir / f"reviewer{call_suffix}_{attempt}",
                resume=False,
                json_schema=CHECKER_SCHEMA,
                validator=validate_checker_output,
                extra_deny_paths=[dev_work],
                **review_cost,
            )
        finally:
            adapter.cleanup_session_transcript(rev_work)
            shutil.rmtree(rev_work, ignore_errors=True)

        _record_call(run_dir, state, r_res, max_task_usd)
        assert r_res.structured is not None
        found = len(r_res.structured["issues"])
        progress.say(
            "reviewer",
            "verdict: passed" if r_res.structured["passed"]
            else f"verdict: {found} issue(s), back to developer",
        )
        if not r_res.structured["passed"]:
            rev_issues = r_res.structured["issues"]
            for iss in rev_issues:
                state["findings"].append({**iss, "try": attempt, "source": "reviewer"})
            feedback_issues = rev_issues
            save_run_state(run_dir, state)
            continue

        # Tester on a fresh throwaway copy, for every change
        test_work = tmp_root / f"test_work{call_suffix}_{attempt}"
        materialize_throwaway_copy(base_practice, last_diff, test_work)
        try:
            t_res = _call_with_budget_resume(
                adapter,
                run_dir,
                state,
                max_task_usd,
                role="tester",
                prompt=tester_prompt(review_subject, target),
                work_dir=test_work,
                session_meta_dir=meta_dir / f"tester{call_suffix}_{attempt}",
                resume=False,
                json_schema=CHECKER_SCHEMA,
                validator=validate_checker_output,
                extra_deny_paths=[dev_work],
            )
        finally:
            adapter.cleanup_session_transcript(test_work)
            shutil.rmtree(test_work, ignore_errors=True)

        _record_call(run_dir, state, t_res, max_task_usd)
        assert t_res.structured is not None
        if not t_res.structured["passed"]:
            t_issues = t_res.structured["issues"]
            for iss in t_issues:
                state["findings"].append({**iss, "try": attempt, "source": "tester"})
            feedback_issues = t_issues
            save_run_state(run_dir, state)
            continue

        return _AttemptLoopResult("passed", last_diff, check.changed_paths)

    _keep_partial_work(run_dir, dev_work, base_practice)
    return _AttemptLoopResult("exhausted", last_diff)


def _execute_tree_build_phase(
    repo_root: Path,
    run_dir: Path,
    state: dict[str, Any],
    plan_tree: dict[str, Any],
    adapter: Any,
    playbook_text: str | None,
    max_task_usd: float | None,
    resume_diff: str | None = None,
) -> dict[str, Any]:
    """Build every task of the tree in `order`, one Reviewer/Tester pass per finished story.

    `resume_diff` is saved work (from a WAITING_FOR_SCOPE or STOPPED checkpoint) to check first,
    for the single task at `state['current_task_index']`, without a new Developer session.
    """
    state["status"] = "RUNNING"
    save_run_state(run_dir, state)

    flat = flatten_tasks(plan_tree)
    if state.get("target") == "repo":
        for entry in flat:
            task = entry["task"]
            if locked := [p for p in task["scope_paths"] if is_protected(p)]:
                reason = (
                    f"task {task['order']} ({task['title']}) lists protected files no run may "
                    f"change: {locked}"
                )
                return _finalize_stopped(
                    adapter, repo_root, run_dir, state, reason, add_script_finding=True
                )

    node_status: dict[str, str] = state.setdefault("node_status", {})
    state.setdefault("current_task_index", 0)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        base_practice = tmp_root / "base_practice"
        target = state.get("target", "practice")
        export_workspace(repo_root, state["base_commit"], base_practice, target)
        if target == "repo":
            playbook_text = None  # the playbook is about Mini-ROLL
            all_scope = [p for entry in flat for p in entry["task"]["scope_paths"]]
            wanted = f"{plan_tree['requirement']} {' '.join(all_scope)}"
            if not DOCS_WANTED.search(wanted):
                shutil.rmtree(base_practice / "docs", ignore_errors=True)
        elif target == "project":
            playbook_text = None  # the playbook is about Mini-ROLL

        dev_work = tmp_root / "dev_work"
        create_temp_practice_git_repo(base_practice, dev_work)
        meta_dir = tmp_root / "meta"

        start_index = state.get("current_task_index", 0)
        cumulative_scope: list[str] = []
        for entry in flat[:start_index]:
            cumulative_scope.extend(entry["task"]["scope_paths"])

        last_diff = resume_diff or ""
        if resume_diff:
            shutil.rmtree(dev_work)
            materialize_throwaway_copy(base_practice, resume_diff, dev_work)

        try:
            idx = start_index
            while idx < len(flat):
                entry = flat[idx]
                task = entry["task"]
                feature = plan_tree["features"][entry["feature_index"]]
                story = feature["stories"][entry["story_index"]]
                cumulative_scope_this_task = cumulative_scope + task["scope_paths"]
                is_last_of_story = _is_last_task_of_story(flat, idx)
                is_last_story_overall = idx == len(flat) - 1
                # The diff is cumulative, so a test change approved earlier stays approved.
                expected_changes = [
                    change
                    for done in flat[: idx + 1]
                    for change in done["task"].get("expected_test_changes", [])
                ]

                node_status[f"task:{task['order']}"] = "running"
                _save_tree_progress(run_dir, state, plan_tree, node_status)

                # Only the last task of a story gets a Reviewer/Tester pass, on the whole diff.
                review_subject = (
                    _story_task_plan(
                        plan_tree, story, cumulative_scope_this_task,
                        is_last_story_overall, expected_changes,
                    )
                    if is_last_of_story
                    else None
                )
                outcome = _run_attempt_loop(
                    repo_root=repo_root,
                    run_dir=run_dir,
                    state=state,
                    adapter=adapter,
                    dev_work=dev_work,
                    base_practice=base_practice,
                    meta_dir=meta_dir,
                    tmp_root=tmp_root,
                    target=target,
                    task={**task, "expected_test_changes": expected_changes},
                    playbook_text=playbook_text,
                    max_task_usd=max_task_usd,
                    scope_check_paths=cumulative_scope_this_task,
                    review_subject=review_subject,
                    resume_diff=resume_diff if idx == start_index else None,
                    lite=False,
                    call_suffix=f"_{task['order']}",
                )

                if outcome.status == "scope_wait":
                    return state
                if outcome.status == "exhausted":
                    return _finalize_stopped(
                        adapter,
                        repo_root,
                        run_dir,
                        state,
                        f"max_fix_tries_exhausted ({MAX_FIX_TRIES}) on task {task['order']} "
                        f"({task['title']})",
                    )

                last_diff = outcome.diff
                cumulative_scope = cumulative_scope_this_task
                node_status[f"task:{task['order']}"] = "done"
                if is_last_of_story:
                    node_status[f"story:{entry['feature_index']}:{entry['story_index']}"] = "done"
                    if entry["story_index"] == len(feature["stories"]) - 1:
                        node_status[f"feature:{entry['feature_index']}"] = "done"
                idx += 1
                state["current_task_index"] = idx
                _save_tree_progress(run_dir, state, plan_tree, node_status)

            # Every task built, and the last story's Reviewer/Tester passed: deliver once.
            branch_name = f"task/{state['run_id']}"
            try:
                deliver_diff_to_branch(
                    repo_root=repo_root,
                    base_commit=state["base_commit"],
                    branch_name=branch_name,
                    diff_text=last_diff,
                    task_title=plan_tree["title"],
                    target=target,
                )
            except subprocess.CalledProcessError as exc:
                reason = os.fsdecode(exc.stderr or b"").strip()[:300]
                return _finalize_stopped(
                    adapter, repo_root, run_dir, state, f"delivery_failed: {reason}"
                )
            state["status"] = "DONE"
            state["branch"] = branch_name
            progress.say("manager", f"⏸ run done, waiting for you to merge {branch_name}")
            save_run_state(run_dir, state)
            _notify_improvement_trigger(repo_root, run_dir, state, adapter)
            return state
        except RuntimeStoppedError as exc:
            _keep_partial_work(run_dir, dev_work, base_practice)
            return _finalize_stopped(
                adapter, repo_root, run_dir, state, str(exc),
                add_script_finding=_developer_failed(exc), cost_usd=exc.cost_usd,
            )
        finally:
            adapter.cleanup_session_transcript(dev_work)


def _execute_build_phase(
    repo_root: Path,
    run_dir: Path,
    state: dict[str, Any],
    task_plan: dict[str, Any],
    adapter: Any,
    playbook_text: str | None,
    max_task_usd: float | None,
    resume_diff: str | None = None,
) -> dict[str, Any]:
    """`resume_diff` is saved work to check first, without a new Developer session."""
    state["status"] = "RUNNING"
    save_run_state(run_dir, state)

    if state.get("target") == "repo":
        if locked := [f for f in task_plan["scope_paths"] if is_protected(f)]:
            reason = f"the task lists protected files no run may change: {locked}"
            return _finalize_stopped(
                adapter, repo_root, run_dir, state, reason, add_script_finding=True
            )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        base_practice = tmp_root / "base_practice"
        target = state.get("target", "practice")
        export_workspace(repo_root, state["base_commit"], base_practice, target)
        if target == "repo":
            playbook_text = None  # the playbook is about Mini-ROLL
            wanted = f"{task_plan['goal']} {' '.join(task_plan['scope_paths'])}"
            if not DOCS_WANTED.search(wanted):
                shutil.rmtree(base_practice / "docs", ignore_errors=True)
        elif target == "project":
            playbook_text = None  # the playbook is about Mini-ROLL
        lite = state["mode"] == "lite"

        dev_work = tmp_root / "dev_work"
        create_temp_practice_git_repo(base_practice, dev_work)
        meta_dir = tmp_root / "meta"
        if resume_diff:
            shutil.rmtree(dev_work)
            materialize_throwaway_copy(base_practice, resume_diff, dev_work)

        try:
            outcome = _run_attempt_loop(
                repo_root=repo_root,
                run_dir=run_dir,
                state=state,
                adapter=adapter,
                dev_work=dev_work,
                base_practice=base_practice,
                meta_dir=meta_dir,
                tmp_root=tmp_root,
                target=target,
                task=task_plan,
                playbook_text=playbook_text,
                max_task_usd=max_task_usd,
                scope_check_paths=None if lite else task_plan["scope_paths"],
                review_subject=task_plan,
                resume_diff=resume_diff,
                lite=lite,
            )

            if outcome.status == "scope_wait":
                return state
            if outcome.status == "exhausted":
                return _finalize_stopped(
                    adapter,
                    repo_root,
                    run_dir,
                    state,
                    f"max_fix_tries_exhausted ({MAX_FIX_TRIES})",
                )

            last_diff, changed = outcome.diff, outcome.changed_paths
            if lite:  # record what was built, so the run can become a past task
                task_plan["scope_paths"] = changed
                (run_dir / "task.json").write_text(
                    json.dumps(task_plan, indent=2) + "\n", encoding="utf-8"
                )

            # All checks, Reviewer, and Tester passed! Deliver diff to task/<run_id> branch.
            branch_name = f"task/{state['run_id']}"
            try:
                deliver_diff_to_branch(
                    repo_root=repo_root,
                    base_commit=state["base_commit"],
                    branch_name=branch_name,
                    diff_text=last_diff,
                    task_title=task_plan["title"],
                    target=target,
                )
            except subprocess.CalledProcessError as exc:
                reason = os.fsdecode(exc.stderr or b"").strip()[:300]
                return _finalize_stopped(
                    adapter, repo_root, run_dir, state, f"delivery_failed: {reason}"
                )
            state["status"] = "DONE"
            state["branch"] = branch_name
            progress.say("manager", f"⏸ run done, waiting for you to merge {branch_name}")
            save_run_state(run_dir, state)
            _notify_improvement_trigger(repo_root, run_dir, state, adapter)
            return state
        except RuntimeStoppedError as exc:
            _keep_partial_work(run_dir, dev_work, base_practice)
            return _finalize_stopped(
                adapter, repo_root, run_dir, state, str(exc),
                add_script_finding=_developer_failed(exc), cost_usd=exc.cost_usd,
            )
        finally:
            adapter.cleanup_session_transcript(dev_work)


def _print_status(runs_dir: Path, run_id: str | None = None) -> int:
    """List every run under `runs_dir`, or print one run's full detail."""
    if run_id is None:
        if not runs_dir.is_dir():
            return 0
        for run_path in sorted(runs_dir.iterdir()):
            state_file = run_path / "state.json"
            if not state_file.is_file():
                continue
            state = json.loads(state_file.read_text(encoding="utf-8"))
            print(
                f"{state['run_id']}  {state['status']:<22} "
                f"${state['total_cost_usd']:.4f}"
            )
        return 0

    state_file = runs_dir / run_id / "state.json"
    if not state_file.is_file():
        print(f"Unknown run: {run_id}", file=sys.stderr)
        return 1
    state = json.loads(state_file.read_text(encoding="utf-8"))
    print(f"Run ID:  {state['run_id']}")
    print(f"Status:  {state['status']}")
    print(f"Runtime: {state['runtime']} ({state['model']})")
    print(f"Cost:    ${state['total_cost_usd']:.4f} | Calls: {len(state['calls'])}")
    if state.get("branch"):
        print(f"Branch:  {state['branch']}")
    if state.get("stop_reason"):
        print(f"Reason:  {state['stop_reason']}")
    return 0


def _notify_desktop(run_id: str, status: str) -> None:
    """Best-effort desktop ping for a pause/end; must never affect the run's own outcome."""
    if os.environ.get("PIPELINE_NOTIFY", "").strip() == "0" or not shutil.which("osascript"):
        return
    try:
        subprocess.run(
            [
                "osascript",
                "-e",
                f'display notification "Run {run_id}" with title "Pipeline: {status}"',
            ],
            check=False,
            timeout=5,
        )
    except Exception:
        pass


COPILOT_TOKEN_FILE = Path.home() / ".copilot-pipeline-token"


def _require_copilot_ready() -> None:
    """Exit 1 with a clear reason if `--runtime copilot` cannot possibly work."""
    if shutil.which("copilot") is None:
        print(
            "Copilot CLI not found on PATH. Install it (see "
            "https://github.com/github/copilot-cli) and try again.",
            file=sys.stderr,
        )
        sys.exit(1)
    if not os.environ.get("COPILOT_GITHUB_TOKEN", "").strip() and COPILOT_TOKEN_FILE.is_file():
        # Saved once so that no shell or editor has to export it.
        os.environ["COPILOT_GITHUB_TOKEN"] = COPILOT_TOKEN_FILE.read_text("utf-8").strip()
    if not os.environ.get("COPILOT_GITHUB_TOKEN", "").strip():
        print(
            "COPILOT_GITHUB_TOKEN is not set. Export a GitHub token with Copilot "
            "access (COPILOT_GITHUB_TOKEN=<token>, or save it in "
            f"{COPILOT_TOKEN_FILE}) and try again.",
            file=sys.stderr,
        )
        sys.exit(1)


def build_adapter(runtime: str, model: str | None, session_budget_usd: float) -> Any:
    if runtime == "claude":
        return ClaudeAdapter(
            project_root=ROOT,
            model=model or DEFAULT_CLAUDE_MODEL,
            budget_usd=session_budget_usd,
        )
    if runtime == "copilot":
        return CopilotAdapter(
            project_root=ROOT,
            model=model or DEFAULT_COPILOT_MODEL,
            max_credits=30,
        )
    raise ValueError(f"Unsupported runtime: {runtime}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run or continue the Self-Improving Agent Pipeline."
    )
    parser.add_argument("--runtime", choices=["claude", "copilot"], default="claude")
    parser.add_argument("--model", default=None, help="Pinned model ID override.")
    parser.add_argument("--quick", action="store_true", help="Skip Planner and Analyzer.")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Plan first (Planner, Analyzer, your GO). The default is the cheaper lite run.",
    )
    parser.add_argument(
        "--target",
        choices=["practice", "repo"],
        default="practice",
        help="practice: the Mini-ROLL app. repo: the pipeline's own code.",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Run against this external git repository instead of --target.",
    )
    parser.add_argument(
        "--goal",
        default=None,
        help="Task goal text for planned mode, or the miss text for --report-miss.",
    )
    parser.add_argument("--task", type=Path, default=None, help="Path to task JSON file.")
    parser.add_argument(
        "--continue", dest="continue_run_id", default=None, help="Run ID to resume."
    )
    parser.add_argument(
        "--status",
        nargs="?",
        const="__all__",
        default=None,
        metavar="RUN_ID",
        help="List every run (status, cost), or detail one RUN_ID. Starts no agent session.",
    )
    parser.add_argument(
        "--check-autostart",
        action="store_true",
        help="Print 'on' or 'off' for the /pipeline autostart hook. Starts no agent session.",
    )
    parser.add_argument(
        "--report-miss",
        dest="report_miss_run_id",
        default=None,
        help="Run ID to record a miss found after it finished (with --kind and --goal).",
    )
    parser.add_argument(
        "--kind",
        choices=list(ISSUE_KINDS),
        default=None,
        help="Issue kind for --report-miss.",
    )
    decision = parser.add_mutually_exclusive_group()
    decision.add_argument("--yes", action="store_true", help="Approve Manager checkpoint.")
    decision.add_argument("--no", action="store_true", help="Reject/stop at Manager checkpoint.")
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Automatically approve GO checkpoint (for non-interactive rehearsals/tests).",
    )
    parser.add_argument("--session-budget-usd", type=float, default=None)
    parser.add_argument("--max-task-usd", type=float, default=None)
    parser.add_argument("--session-timeout-sec", type=float, default=900.0)
    args = parser.parse_args()

    if args.runtime == "copilot":
        _require_copilot_ready()

    session_usd, task_usd = default_limits(
        planned=bool(
            args.full or args.quick or args.task or args.continue_run_id
            or args.report_miss_run_id
        )
    )
    if args.session_budget_usd is None:
        args.session_budget_usd = session_usd
    if args.max_task_usd is None:
        args.max_task_usd = task_usd

    project_root = args.project.resolve() if args.project else None
    if project_root is not None:
        validate_project_target(project_root)
    repo_root = project_root or ROOT
    runs_root = project_runs_root(project_root) if project_root else None
    runs_dir = runs_root or (ROOT / "pipeline-runs" / "developer")

    if args.check_autostart:
        print("off" if autostart_opt_out(repo_root) else "on")
        return 0

    if args.status is not None:
        run_id = None if args.status == "__all__" else args.status
        return _print_status(runs_dir, run_id)

    if args.report_miss_run_id:
        if args.continue_run_id:
            parser.error("--report-miss cannot be combined with --continue")
        if not args.kind:
            parser.error("--report-miss requires --kind <issue kind>")
        if not args.goal or not args.goal.strip():
            parser.error('--report-miss requires --goal "<what was missed>"')
        adapter = build_adapter(args.runtime, args.model, args.session_budget_usd)
        adapter.timeout_sec = args.session_timeout_sec
        result = report_miss(
            repo_root=repo_root,
            adapter=adapter,
            run_id=args.report_miss_run_id,
            kind=args.kind,
            goal=args.goal,
            runs_root=runs_root,
        )
        print(f"Run ID:  {result['run_id']}")
        print(f"Status:  {result['status']}")
        if result["status"] == "WAITING_FOR_APPROVAL" and result.get("rule_proposal"):
            rp = result["rule_proposal"]
            print(f"Role:     {rp['role']}")
            print(f"Rule:     {rp['rule']}")
            print(f"Summary:  {rp['summary']}")
            print(f"Rationale: {rp['rationale']}")
            print(
                "Next:    python3 tools/pipeline.py --continue "
                f"{result['run_id']} --yes   (or --no)"
            )
        if result["status"] in {"DONE", "STOPPED"} or result["status"].startswith(
            "WAITING_FOR_"
        ):
            _notify_desktop(result["run_id"], result["status"])
        return 0

    if args.continue_run_id:
        if not args.yes and not args.no:
            parser.error("--continue requires either --yes or --no")
        saved = json.loads(
            (runs_dir / args.continue_run_id / "state.json").read_text(encoding="utf-8")
        )
        adapter = build_adapter(
            args.runtime if "--runtime" in " ".join(sys.argv) else saved["runtime"],
            args.model or saved["model"],
            args.session_budget_usd,
        )
        adapter.timeout_sec = args.session_timeout_sec
        result = run_pipeline_continue(
            repo_root=repo_root,
            adapter=adapter,
            run_id=args.continue_run_id,
            decision_yes=args.yes,
            max_task_usd=args.max_task_usd,
            runs_root=runs_root,
        )
    else:
        adapter = build_adapter(args.runtime, args.model, args.session_budget_usd)
        adapter.timeout_sec = args.session_timeout_sec
        result = run_pipeline_start(
            repo_root=repo_root,
            adapter=adapter,
            goal=args.goal,
            quick=args.quick,
            task_file=args.task,
            auto_approve=args.auto_approve,
            max_task_usd=args.max_task_usd,
            target="project" if project_root else args.target,
            lite=not (args.full or args.quick or args.task),
            runs_root=runs_root,
        )

    run_id = result["run_id"]
    run_dir = runs_dir / run_id
    if result["status"] in {"DONE", "STOPPED"}:
        _maybe_auto_propose_rule(ROOT, adapter, run_dir, result)
    print(f"Run ID:  {run_id}")
    print(f"Status:  {result['status']}")
    print(f"Runtime: {result['runtime']} ({result['model']})")
    print(f"Cost:    ${result['total_cost_usd']:.4f} | Calls: {len(result['calls'])}")
    if result.get("improvement_error"):
        print(f"Improve: could not start a round: {result['improvement_error']}")
    round_state = result.get("improvement_round") or result
    if round_state["status"] == "WAITING_FOR_LOCK":
        print(f"Improve: check the drafts in {', '.join(round_state['drafts'])}")
        print("         move each into pipeline-checks/developer/cases/case_<run-id>, run")
        print("         tools/checksum.py --write pipeline-checks/developer, commit, then:")
        print(f"         python3 tools/pipeline.py --continue {round_state['run_id']} --yes")
    elif round_state["status"] == "WAITING_FOR_APPROVAL" and round_state.get(
        "improvement_proposal"
    ):
        print(f"Improve: {round_state['improvement_proposal']['summary']}")
        print(f"         python3 tools/pipeline.py --continue {round_state['run_id']} --yes|--no")
    if result["status"] == "WAITING_FOR_GO":
        print(f"Plan:    {run_dir / 'plan.md'}")
        print(f"Task:    {run_dir / 'task.json'}")
        summary = result.get("plan_summary")
        if summary:
            cap_text = (
                f"${summary['max_task_usd']:.2f}"
                if summary["max_task_usd"] is not None
                else "no cap set"
            )
            print(
                f"Scope:   {summary['features']} feature(s), {summary['stories']} story/ies, "
                f"{summary['tasks']} task(s) | max total spend {cap_text}"
            )
        again = f" --project {shlex.quote(str(project_root))}" if project_root else ""
        print(f"Next:    python3 tools/pipeline.py --continue {run_id}{again} --yes   (or --no)")
    elif result["status"] == "WAITING_FOR_SCOPE":
        again = f" --project {shlex.quote(str(project_root))}" if project_root else ""
        print(f"Reason:  the change needs files the plan did not list: {result['out_of_scope']}")
        print(f"Next:    python3 tools/pipeline.py --continue {run_id}{again} --yes   (or --no)")
    elif result["status"] == "WAITING_FOR_APPROVAL" and result.get("rule_proposal"):
        rp = result["rule_proposal"]
        print(f"Role:    {rp['role']}")
        print(f"Rule:    {rp['rule']}")
        print(f"Summary: {rp['summary']}")
        again = f" --project {shlex.quote(str(project_root))}" if project_root else ""
        print(f"Next:    python3 tools/pipeline.py --continue {run_id}{again} --yes   (or --no)")
    elif result["status"] == "DONE":
        print(f"Branch:  {result['branch']} (ready for `git merge {result['branch']}`)")
        if result.get("modified_existing_tests"):
            print(f"Notice:  Modified existing test files: {result['modified_existing_tests']}")
    elif result["status"] == "STOPPED":
        print(f"Reason:  {result.get('stop_reason')}")
    if result["status"] in {"DONE", "STOPPED"} or result["status"].startswith("WAITING_FOR_"):
        _notify_desktop(run_id, result["status"])
    return 0 if result["status"] != "STOPPED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
