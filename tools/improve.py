#!/usr/bin/env python3
"""M3 Advisor loop: issue counting, G2 Stopped-task gate, isolated Advisor, replay & approval."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.interpreter import ensure_supported_python  # noqa: E402

if __name__ == "__main__":
    ensure_supported_python()

from tools.progress import run_agent  # noqa: E402
from tools.replay import (  # noqa: E402
    compare_playbooks,
    list_case_dirs,
    require_calibration,
    validate_check_case,
    verify_locked_check,
)
from tools.runtimes import (  # noqa: E402
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_COPILOT_MODEL,
    ClaudeAdapter,
    CopilotAdapter,
    RuntimeStoppedError,
)
from tools.schemas import (  # noqa: E402
    ADVISOR_SCHEMA,
    PAST_TASK_TESTS_SCHEMA,
    TRIGGERABLE_ISSUE_KINDS,
    validate_advisor_output,
    validate_past_task_tests,
)
from tools.sync_runtimes import sync as sync_runtimes  # noqa: E402
from tools.workspace_checks import (  # noqa: E402
    create_temp_practice_git_repo,
    export_practice_repo_at_commit,
)

ROOT = Path(__file__).resolve().parents[1]
TRIGGER_THRESHOLD = 3


def load_completed_rounds(repo_root: Path) -> list[dict[str, Any]]:
    rounds_file = repo_root / "pipeline-runs" / "developer" / "advisor-rounds.json"
    if not rounds_file.is_file():
        return []
    return json.loads(rounds_file.read_text(encoding="utf-8"))


def record_advisor_round(
    repo_root: Path,
    round_id: str,
    playbook_hash: str,
    trigger_kind: str,
    covered_runs: list[str],
    outcome: str,
    summary: str,
) -> None:
    rounds = load_completed_rounds(repo_root)
    rounds.append(
        {
            "round_id": round_id,
            "timestamp": dt.datetime.now(dt.UTC).isoformat(),
            "playbook_hash": playbook_hash,
            "trigger_kind": trigger_kind,
            "covered_runs": covered_runs,
            "outcome": outcome,
            "summary": summary,
        }
    )
    rounds_file = repo_root / "pipeline-runs" / "developer" / "advisor-rounds.json"
    rounds_file.parent.mkdir(parents=True, exist_ok=True)
    rounds_file.write_text(json.dumps(rounds, indent=2) + "\n", encoding="utf-8")


def evaluate_trigger_status(
    repo_root: Path,
    playbook_hash: str,
    threshold: int = TRIGGER_THRESHOLD,
) -> dict[str, Any]:
    """Count unique tasks per triggerable issue kind since the last Advisor round."""
    results_dir = repo_root / "pipeline-runs" / "developer"
    covered: set[str] = set()
    for rnd in load_completed_rounds(repo_root):
        if rnd.get("playbook_hash") == playbook_hash:
            covered.update(rnd.get("covered_runs", []))

    kind_to_runs: dict[str, list[str]] = {k: [] for k in TRIGGERABLE_ISSUE_KINDS}
    if results_dir.is_dir():
        for run_dir in sorted(results_dir.iterdir()):
            state_file = run_dir / "state.json"
            if not run_dir.is_dir() or not state_file.is_file():
                continue
            state = json.loads(state_file.read_text(encoding="utf-8"))
            run_id = state.get("run_id") or run_dir.name
            if state.get("playbook_hash") != playbook_hash or run_id in covered:
                continue
            if state.get("target") == "repo" or state.get("mode") == "lite":
                continue
            if state.get("status") not in {"DONE", "STOPPED"}:
                continue
            seen_in_task = {
                f.get("kind")
                for f in state.get("findings", [])
                if f.get("kind") in TRIGGERABLE_ISSUE_KINDS
                and not str(f.get("message", "")).startswith("copilot_not_authenticated")
            }
            for kind in seen_in_task:
                if kind is not None:
                    kind_to_runs[kind].append(run_id)

    counts = {k: len(v) for k, v in kind_to_runs.items() if v}
    for kind in TRIGGERABLE_ISSUE_KINDS:
        runs = kind_to_runs[kind]
        if len(runs) >= threshold:
            return {
                "triggered": True,
                "trigger_kind": kind,
                "trigger_runs": runs,
                "counts": counts,
            }

    return {
        "triggered": False,
        "trigger_kind": None,
        "trigger_runs": [],
        "counts": counts,
    }


def should_run_advisor_for_kind(
    repo_root: Path,
    trigger_kind: str,
    trigger_runs: list[str],
) -> dict[str, Any]:
    """Enforce G2: drop Stopped triggering tasks with no reference solution."""
    valid_runs: list[str] = []
    dropped_runs: list[str] = []
    for run_id in trigger_runs:
        rdir = repo_root / "pipeline-runs" / "developer" / run_id
        state = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
        has_merged_diff = state.get("status") == "DONE" and (rdir / "diff.patch").is_file()
        has_approved_ref = (rdir / "reference.patch").is_file()
        if has_merged_diff or has_approved_ref:
            valid_runs.append(run_id)
        else:
            dropped_runs.append(run_id)

    locked_cases_with_kind = 0
    cases_dir = repo_root / "pipeline-checks" / "developer" / "cases"
    for case_dir in list_case_dirs(cases_dir):
        meta_path = case_dir / "meta.json"
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("target_kind") == trigger_kind:
                locked_cases_with_kind += 1

    can_run = bool(valid_runs) or locked_cases_with_kind > 0
    return {
        "can_run": can_run,
        "valid_runs": valid_runs,
        "dropped_runs": dropped_runs,
        "locked_cases_with_kind": locked_cases_with_kind,
    }


def draft_past_task_hidden_tests(
    repo_root: Path,
    adapter: Any,
    run_id: str,
    trigger_kind: str,
) -> Path:
    """Have the Planner draft hidden tests that fail on base and pass on the reference."""
    rdir = repo_root / "pipeline-runs" / "developer" / run_id
    state = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
    task_json = (rdir / "task.json").read_text(encoding="utf-8")
    ref_candidate = rdir / "reference.patch"
    diff_file = ref_candidate if ref_candidate.is_file() else rdir / "diff.patch"
    diff_text = diff_file.read_bytes().decode("utf-8", "replace")

    draft_dir = repo_root / "drafts" / "past-tasks" / run_id
    shutil.rmtree(draft_dir, ignore_errors=True)
    draft_dir.mkdir(parents=True)
    shutil.copy2(rdir / "task.json", draft_dir / "task.json")
    if (rdir / "plan.md").is_file():
        shutil.copy2(rdir / "plan.md", draft_dir / "plan.md")
    else:
        (draft_dir / "plan.md").write_text("# Plan\n", encoding="utf-8")
    shutil.copy2(diff_file, draft_dir / "reference.patch")
    meta = {
        "case_id": f"case_{run_id}",
        "base_commit": state["base_commit"],
        "target_kind": trigger_kind,
    }
    (draft_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    prompt = (
        "Write a standalone pytest hidden test module that FAILS on the current base "
        "Mini-ROLL codebase and PASSES when this task specification and reference patch are "
        "applied. Set test_filename to a bare file name such as test_hidden.py. Lines are at "
        f"most 100 characters.\n\n## Task\n{task_json}\n\n## Reference Diff\n"
        f"```diff\n{diff_text[:10000]}\n```"
    )
    problem = ""
    for _ in range(2):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            base_dir = tmp_root / "base"
            export_practice_repo_at_commit(repo_root, state["base_commit"], base_dir)
            work_dir = tmp_root / "plan_work"
            create_temp_practice_git_repo(base_dir, work_dir)
            try:
                res = run_agent(
                adapter,
                    role="planner",
                    prompt=prompt + problem,
                    work_dir=work_dir,
                    session_meta_dir=tmp_root / "meta",
                    resume=False,
                    json_schema=PAST_TASK_TESTS_SCHEMA,
                    validator=validate_past_task_tests,
                )
                assert res.structured is not None
                hidden = draft_dir / "hidden_tests"
                shutil.rmtree(hidden, ignore_errors=True)
                hidden.mkdir()
                (hidden / res.structured["test_filename"]).write_text(
                    res.structured["test_code"].strip() + "\n", encoding="utf-8"
                )
                validate_check_case(repo_root, draft_dir)
                return draft_dir
            except RuntimeError as exc:
                problem = f"\n\nYour previous draft was rejected:\n{str(exc)[:600]}"
            finally:
                adapter.cleanup_session_transcript(work_dir)
    shutil.rmtree(draft_dir, ignore_errors=True)
    raise RuntimeStoppedError(f"past_task_draft_invalid ({run_id}): {problem.strip()[:400]}")


def _save_round(repo_root: Path, state: dict[str, Any]) -> dict[str, Any]:
    run_dir = repo_root / "pipeline-runs" / "developer" / state["run_id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state


def open_round(repo_root: Path, playbook_hash: str) -> dict[str, Any] | None:
    for state_file in (repo_root / "pipeline-runs" / "developer").glob("improve-*/state.json"):
        state = json.loads(state_file.read_text(encoding="utf-8"))
        waiting = str(state.get("status", "")).startswith("WAITING_")
        if waiting and state.get("playbook_hash") == playbook_hash:
            return state
    return None


def start_improvement_round(
    repo_root: Path,
    adapter: Any,
    trigger: dict[str, Any],
    playbook_hash: str,
) -> dict[str, Any] | None:
    """Draft past tasks for the triggering runs and pause until the Manager locks them."""
    if open_round(repo_root, playbook_hash):
        return None
    kind = trigger["trigger_kind"]
    eligible = should_run_advisor_for_kind(repo_root, kind, trigger["trigger_runs"])
    if not eligible["can_run"]:
        return None
    cases = repo_root / "pipeline-checks" / "developer" / "cases"
    drafts = [
        draft_past_task_hidden_tests(repo_root, adapter, run_id, kind)
        for run_id in eligible["valid_runs"]
        if not (cases / f"case_{run_id}").is_dir()
    ]
    return _save_round(
        repo_root,
        {
            "run_id": f"improve-{uuid.uuid4().hex[:8]}",
            "status": "WAITING_FOR_LOCK",
            "runtime": adapter.runtime_name,
            "model": adapter.model,
            "playbook_hash": playbook_hash,
            "trigger_kind": kind,
            "trigger_runs": trigger["trigger_runs"],
            "dropped_runs": eligible["dropped_runs"],
            "drafts": [d.relative_to(repo_root).as_posix() for d in drafts],
            "total_cost_usd": 0.0,
            "calls": [],
        },
    )


def runtimes_in_use(repo_root: Path) -> list[str]:
    """A runtime counts once its checkers have been calibrated."""
    results = repo_root / "pipeline-runs" / "developer"
    names = ("claude", "copilot", "fake")
    return [r for r in names if (results / f"calibration-{r}.json").is_file()]


def _reject(repo_root: Path, state: dict[str, Any], imp: dict[str, Any], why: str) -> None:
    verdict = imp["verdict"]
    append_rejected_log(
        repo_root=repo_root,
        summary=imp["summary"],
        train_score=f"{verdict['old_train_score']} -> {verdict['new_train_score']}",
        holdout_score=f"{verdict['old_holdout_score']} -> {verdict['new_holdout_score']}",
        regressions=verdict.get("regressions", []),
        why=why,
    )
    state["status"] = "UPGRADE_REJECTED"


def _close_round(repo_root: Path, state: dict[str, Any], outcome: str, summary: str) -> None:
    record_advisor_round(
        repo_root=repo_root,
        round_id=state["run_id"],
        playbook_hash=state["playbook_hash"],
        trigger_kind=state["trigger_kind"],
        covered_runs=state["trigger_runs"],
        outcome=outcome,
        summary=summary,
    )


def _propose_and_replay(repo_root: Path, adapter: Any, state: dict[str, Any]) -> None:
    check_dir = repo_root / "pipeline-checks" / "developer"
    cases = verify_locked_check(repo_root, check_dir)
    missing = [
        Path(d).name for d in state["drafts"]
        if not (check_dir / "cases" / f"case_{Path(d).name}").is_dir()
    ]
    if missing:
        raise RuntimeError(f"Past tasks not locked yet: {missing}")
    runtimes = runtimes_in_use(repo_root)
    adapters = {
        name: adapter if name == adapter.runtime_name else build_adapter(name, None, 1.25)
        for name in runtimes
    }
    if not adapters:
        raise RuntimeError("No calibrated runtime. Run tools/replay.py --calibrate first.")
    for name, runner in adapters.items():
        require_calibration(repo_root, name, runner.model)

    proposal = run_advisor_proposal(
        repo_root, adapter, state["run_id"], state["trigger_kind"], state["trigger_runs"]
    )
    live = repo_root / "pipeline" / "skills" / "developer-playbook" / "SKILL.md"
    candidate = Path(proposal["candidate_path"]).read_text(encoding="utf-8")
    holdouts = list_case_dirs(check_dir / "holdout")
    verdicts = {
        name: compare_playbooks(
            repo_root, runner, live.read_text(encoding="utf-8"), candidate, cases, holdouts
        )
        for name, runner in adapters.items()
    }
    failed = {name: v for name, v in verdicts.items() if not v["accepted"]}
    imp = {
        **proposal,
        "verdict": next(iter(failed.values()), next(iter(verdicts.values()))),
        "verdicts": verdicts,
    }
    state["improvement_proposal"] = imp
    if failed:
        reasons = "; ".join(f"{n}: {', '.join(v['reasons'])}" for n, v in failed.items())
        _reject(repo_root, state, imp, reasons)
        _close_round(repo_root, state, "rejected_by_acceptance_rule", proposal["summary"])
    else:
        state["status"] = "WAITING_FOR_APPROVAL"


def run_advisor_proposal(
    repo_root: Path,
    adapter: Any,
    round_id: str,
    trigger_kind: str,
    trigger_runs: list[str],
    extra_train_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run the Advisor in a workspace holding ONLY SKILL.md, findings and the rejected log."""
    live_skill = repo_root / "pipeline" / "skills" / "developer-playbook" / "SKILL.md"
    rejected_md = repo_root / "pipeline-rejected-changes" / "developer.md"

    collected_findings: list[dict[str, Any]] = list(extra_train_findings or [])
    for run_id in trigger_runs:
        f_path = repo_root / "pipeline-runs" / "developer" / run_id / "findings.json"
        if f_path.is_file():
            items = json.loads(f_path.read_text(encoding="utf-8"))
            for item in items:
                collected_findings.append({"run_id": run_id, **item})

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        adv_work = tmp_root / "advisor_work"
        adv_work.mkdir(parents=True)

        # Copy in ONLY SKILL.md, findings.json, rejected.md (NEVER holdout!)
        (adv_work / "SKILL.md").write_bytes(live_skill.read_bytes())
        (adv_work / "findings.json").write_text(
            json.dumps(
                {"trigger_kind": trigger_kind, "findings": collected_findings},
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (adv_work / "rejected.md").write_bytes(rejected_md.read_bytes())

        prompt = (
            f"Repeated Developer failures of kind '{trigger_kind}' triggered this improvement "
            "round. Read SKILL.md, findings.json, and rejected.md in your current directory. "
            "Edit SKILL.md in place with EXACTLY ONE concise, generalizable improvement rule "
            "that prevents this class of defect without hardcoding task names or employee names, "
            "then return your JSON summary and rationale."
        )
        res = run_agent(
                adapter,
            role="advisor",
            prompt=prompt,
            work_dir=adv_work,
            session_meta_dir=tmp_root / "meta",
            resume=False,
            json_schema=ADVISOR_SCHEMA,
            validator=validate_advisor_output,
        )
        adapter.cleanup_session_transcript(adv_work)
        new_skill_bytes = (adv_work / "SKILL.md").read_bytes()

    if new_skill_bytes == live_skill.read_bytes():
        raise RuntimeError("Advisor exited without modifying SKILL.md.")

    cand_dir = repo_root / "candidates" / "developer-playbook" / round_id
    cand_dir.mkdir(parents=True, exist_ok=True)
    cand_skill = cand_dir / "SKILL.md"
    cand_skill.write_bytes(new_skill_bytes)

    assert res.structured is not None
    meta = {
        "round_id": round_id,
        "trigger_kind": trigger_kind,
        "trigger_runs": trigger_runs,
        "summary": res.structured["summary"],
        "rationale": res.structured["rationale"],
        "candidate_path": str(cand_skill),
        "cost_usd": res.cost_usd,
    }
    (cand_dir / "proposal.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def append_rejected_log(
    repo_root: Path,
    summary: str,
    train_score: str,
    holdout_score: str,
    regressions: list[str],
    why: str,
) -> None:
    rej_path = repo_root / "pipeline-rejected-changes" / "developer.md"
    text = rej_path.read_text(encoding="utf-8")
    today = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    clean_summary = summary.replace("|", "/").strip()
    reg_str = ", ".join(regressions) if regressions else "none"
    clean_why = why.replace("|", "/").strip()
    row = (
        f"| {today} | {clean_summary} | {train_score} | {holdout_score} | "
        f"{reg_str} | {clean_why} |"
    )
    if "| *(none yet)* |" in text:
        lines = [ln for ln in text.splitlines() if "*(none yet)*" not in ln]
        text = "\n".join(lines).rstrip() + "\n"
    rej_path.write_text(text.rstrip() + "\n" + row + "\n", encoding="utf-8")


def apply_approved_playbook(
    repo_root: Path,
    candidate_path: Path,
    summary: str,
    score_note: str,
) -> str:
    """Copy approved candidate SKILL.md into pipeline/, sync runtimes, and commit (never push)."""
    live_skill = repo_root / "pipeline" / "skills" / "developer-playbook" / "SKILL.md"
    live_skill.write_bytes(candidate_path.read_bytes())
    rc = sync_runtimes(check_only=False, allow_reviewer=False, root=repo_root)
    if rc != 0:
        raise RuntimeError("sync_runtimes failed while applying approved playbook.")

    subprocess.run(
        [
            "git",
            "add",
            "pipeline/skills/developer-playbook/SKILL.md",
            ".claude/skills/developer-playbook/SKILL.md",
            ".github/skills/developer-playbook/SKILL.md",
        ],
        cwd=repo_root,
        check=True,
    )
    msg = f"feat(playbook): {summary} ({score_note})"
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo_root, check=True)
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return sha


def resume_improvement_checkpoint(
    repo_root: Path,
    adapter: Any,
    run_dir: Path,
    state: dict[str, Any],
    decision_yes: bool,
) -> dict[str, Any]:
    """Handle `--continue <run_id> --yes|--no` for WAITING_FOR_LOCK and WAITING_FOR_APPROVAL."""
    if state["status"] == "WAITING_FOR_LOCK":
        if decision_yes:
            _propose_and_replay(repo_root, adapter, state)
        else:
            state["status"] = "STOPPED"
            state["stop_reason"] = "manager_declined_check_lock"
            _close_round(repo_root, state, "declined_check_lock", "")
        return _save_round(repo_root, state)

    if state["status"] == "WAITING_FOR_APPROVAL":
        imp = state["improvement_proposal"]
        verdict = imp["verdict"]
        if decision_yes:
            state["upgrade_commit"] = apply_approved_playbook(
                repo_root=repo_root,
                candidate_path=Path(imp["candidate_path"]),
                summary=imp["summary"],
                score_note=(
                    f"train {verdict['old_train_score']} -> {verdict['new_train_score']}, "
                    f"holdout {verdict['old_holdout_score']} -> {verdict['new_holdout_score']}"
                ),
            )
            state["status"] = "UPGRADE_COMMITTED"
            outcome = "approved"
        else:
            _reject(repo_root, state, imp, "manager_declined")
            outcome = "rejected_by_manager"
        _close_round(repo_root, state, outcome, imp["summary"])
        return _save_round(repo_root, state)

    raise RuntimeError(f"Unsupported improvement status: {state['status']}")


def build_adapter(runtime: str, model: str | None, budget_usd: float) -> Any:
    if runtime == "claude":
        return ClaudeAdapter(
            project_root=ROOT,
            model=model or DEFAULT_CLAUDE_MODEL,
            budget_usd=budget_usd,
        )
    return CopilotAdapter(
        project_root=ROOT,
        model=model or DEFAULT_COPILOT_MODEL,
        max_credits=30,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Check trigger status or run Advisor + replay.")
    parser.add_argument("--runtime", choices=["claude", "copilot"], default="claude")
    parser.add_argument("--model", default=None)
    parser.add_argument("--status", action="store_true", help="Print current trigger counts.")
    parser.add_argument(
        "--rehearse",
        action="store_true",
        help="Run M3 rehearsal: Advisor proposes 1 change, replay evaluates, revert if kept.",
    )
    parser.add_argument("--runs", type=int, default=1, help="Replay runs per task.")
    parser.add_argument("--session-budget-usd", type=float, default=1.50)
    args = parser.parse_args()

    pb_path = ROOT / "pipeline" / "skills" / "developer-playbook" / "SKILL.md"
    pb_text = pb_path.read_text(encoding="utf-8")
    pb_hash = hashlib.sha256(pb_text.encode("utf-8")).hexdigest()

    if args.status:
        print(json.dumps(evaluate_trigger_status(ROOT, pb_hash), indent=2))
        return 0

    if args.rehearse:
        cases = verify_locked_check(ROOT, ROOT / "pipeline-checks" / "developer")
        holdouts = list_case_dirs(ROOT / "pipeline-checks" / "developer" / "holdout")
        adapter = build_adapter(args.runtime, args.model, args.session_budget_usd)
        round_id = f"m3-rehearsal-{uuid.uuid4().hex[:6]}"

        # Seed Advisor with the real Try-1 `script-failure` finding observed in M1b (uv.lock)
        sample_findings = [
            {
                "kind": "script-failure",
                "message": (
                    "Out-of-scope files modified: ['uv.lock']. Developer ran `uv run pytest`, "
                    "creating an untracked lockfile outside allowed scope_paths."
                ),
                "location": "uv.lock",
            }
        ]
        proposal = run_advisor_proposal(
            repo_root=ROOT,
            adapter=adapter,
            round_id=round_id,
            trigger_kind="script-failure",
            trigger_runs=["20261224-045545-36c264"],
            extra_train_findings=sample_findings,
        )
        cand_text = Path(proposal["candidate_path"]).read_text(encoding="utf-8")

        require_calibration(ROOT, args.runtime, adapter.model)
        verdict = compare_playbooks(
            ROOT, adapter, pb_text, cand_text, cases, holdouts, runs=args.runs
        )

        old_t = verdict["old_train_score"]
        new_t = verdict["new_train_score"]
        train_str = f"{old_t}/{len(cases)} -> {new_t}/{len(cases)}"
        old_h = verdict["old_holdout_score"]
        new_h = verdict["new_holdout_score"]
        hold_str = (
            f"{old_h}/{len(holdouts)} -> {new_h}/{len(holdouts)}"
            if holdouts
            else "n/a (M3)"
        )
        if not verdict["accepted"]:
            append_rejected_log(
                repo_root=ROOT,
                summary=proposal["summary"],
                train_score=train_str,
                holdout_score=hold_str,
                regressions=verdict["regressions"],
                why="; ".join(verdict["reasons"]),
            )
            outcome = "rejected_by_acceptance_rule"
        else:
            # Per M3 plan: "M3 is a rehearsal: a kept change is reverted"
            sha = apply_approved_playbook(
                repo_root=ROOT,
                candidate_path=Path(proposal["candidate_path"]),
                summary=proposal["summary"],
                score_note=f"M3 rehearsal {train_str}",
            )
            subprocess.run(["git", "revert", "--no-edit", sha], cwd=ROOT, check=True)
            sync_runtimes(check_only=False, allow_reviewer=False, root=ROOT)
            outcome = f"kept_then_reverted_per_m3_rule ({sha[:7]})"

        rehearsal_report = {
            "round_id": round_id,
            "proposal": {
                "summary": proposal["summary"],
                "rationale": proposal["rationale"],
                "cost_usd": proposal["cost_usd"],
            },
            "verdict": verdict,
            "outcome": outcome,
        }
        out_file = ROOT / "pipeline-runs" / "developer" / "m3-rehearsal-claude.json"
        out_file.write_text(json.dumps(rehearsal_report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(rehearsal_report, indent=2))
        return 0

    parser.error("Specify --status or --rehearse")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
