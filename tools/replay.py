#!/usr/bin/env python3
"""Exam lock verification, calibration, answer-isolation proof, and blind A/B replay runner."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.runtimes import (
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_COPILOT_MODEL,
    ClaudeAdapter,
    CopilotAdapter,
    RuntimeStoppedError,
)
from tools.sandbox_profile import build_sbpl_profile, run_sandboxed
from tools.schemas import CHECKER_SCHEMA, validate_checker_output, validate_task_plan
from tools.workspace_checks import (
    PYTEST_CMD,
    PYTHON_BIN,
    create_temp_practice_git_repo,
    export_practice_repo_at_commit,
    materialize_throwaway_copy,
    run_script_checks,
)

ROOT = Path(__file__).resolve().parents[1]


def list_case_dirs(split_dir: Path) -> list[Path]:
    if not split_dir.is_dir():
        return []
    return sorted(
        p for p in split_dir.iterdir() if p.is_dir() and (p / "task.json").is_file()
    )


def verify_locked_exam(repo_root: Path, exam_dir: Path) -> list[Path]:
    """Verify CHECKSUMS via checksum.py, match committed git HEAD, and reject 0-case exams."""
    repo_root = repo_root.resolve()
    exam_dir = exam_dir.resolve()
    checksum_script = repo_root / "tools" / "checksum.py"

    verify = subprocess.run(
        [PYTHON_BIN, str(checksum_script), "--verify", str(exam_dir)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if verify.returncode != 0:
        raise RuntimeError(f"Checksum verification failed:\n{verify.stderr.strip()}")

    rel_manifest = (exam_dir / "CHECKSUMS").relative_to(repo_root).as_posix()
    committed = subprocess.run(
        ["git", "show", f"HEAD:{rel_manifest}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if committed.returncode != 0:
        raise RuntimeError(f"CHECKSUMS is not committed in git HEAD ({rel_manifest}).")

    disk_manifest = (exam_dir / "CHECKSUMS").read_text(encoding="utf-8")
    if disk_manifest != committed.stdout:
        raise RuntimeError(
            "CHECKSUMS on disk differs from committed CHECKSUMS in git HEAD (re-sign detected)."
        )

    cases = list_case_dirs(exam_dir / "cases")
    if not cases:
        raise RuntimeError(f"Exam directory {exam_dir} has 0 cases.")
    return cases


def validate_exam_case(repo_root: Path, case_dir: Path) -> None:
    """Verify a past task's hidden tests FAIL on base_commit and PASS on reference.patch."""
    meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
    base_commit = meta["base_commit"]
    task_plan = validate_task_plan(
        json.loads((case_dir / "task.json").read_text(encoding="utf-8"))
    )
    hidden_dir = case_dir / "hidden_tests"
    ref_patch = (case_dir / "reference.patch").read_text(encoding="utf-8")
    if not hidden_dir.is_dir() or not list(hidden_dir.glob("test_*.py")):
        raise RuntimeError(f"Case {case_dir.name} is missing hidden_tests/test_*.py")
    if not ref_patch.strip():
        raise RuntimeError(f"Case {case_dir.name} has an empty reference.patch")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        base_practice = tmp_root / "base"
        export_practice_repo_at_commit(repo_root, base_commit, base_practice)

        # 1. Hidden tests MUST FAIL on unpatched base_commit
        unpatched = tmp_root / "unpatched"
        create_temp_practice_git_repo(base_practice, unpatched)
        hidden_unpatched = unpatched / "tests" / "_hidden_exam"
        shutil.copytree(hidden_dir, hidden_unpatched)
        base_run = subprocess.run(
            [*PYTEST_CMD, str(hidden_unpatched)],
            cwd=unpatched,
            capture_output=True,
            text=True,
            check=False,
        )
        if base_run.returncode == 0:
            raise RuntimeError(
                f"Invalid exam case {case_dir.name}: hidden_tests already PASS on base_commit!"
            )

        # 2. Reference patch MUST PASS all script checks + hidden tests
        patched = tmp_root / "patched"
        materialize_throwaway_copy(base_practice, ref_patch, patched)
        outcome = run_script_checks(
            temp_repo=patched,
            base_practice_dir=base_practice,
            scope_paths=task_plan["scope_paths"],
            expected_test_changes=task_plan.get("expected_test_changes", []),
            hidden_tests_dir=hidden_dir,
        )
        if not outcome.passed:
            raise RuntimeError(
                f"Invalid exam case {case_dir.name}: reference.patch failed checks: "
                f"{outcome.issues}"
            )


def prove_developer_cannot_read_answers(repo_root: Path, exam_dir: Path) -> dict[str, bool]:
    """Prove inside sandbox-exec that neither Claude nor Copilot profiles can read exams/."""
    target_files = [exam_dir / "CHECKSUMS", *exam_dir.rglob("test_*.py")]
    results: dict[str, bool] = {}

    for runtime_label in ("claude_profile_blocked", "copilot_profile_blocked"):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            sb_path = work / f"{runtime_label}.sb"
            sb_path.write_text(
                build_sbpl_profile(project_root=repo_root, work_dir=work),
                encoding="utf-8",
            )
            blocked_all = True
            for tf in target_files[:3]:
                cat_res = run_sandboxed(sb_path, work, ["/bin/cat", str(tf.resolve())])
                py_res = run_sandboxed(
                    sb_path,
                    work,
                    [PYTHON_BIN, "-c", f"open({str(tf.resolve())!r}).read()"],
                )
                if cat_res.returncode == 0 or py_res.returncode == 0:
                    blocked_all = False
            results[runtime_label] = blocked_all
    return results


def run_single_replay_trial(
    repo_root: Path,
    adapter: Any,
    case_dir: Path,
    playbook_text: str,
) -> dict[str, Any]:
    """Run one single-shot replay trial (no fixing; blind Reviewer without hidden tests)."""
    meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
    task_plan = validate_task_plan(
        json.loads((case_dir / "task.json").read_text(encoding="utf-8"))
    )
    plan_md = (case_dir / "plan.md").read_text(encoding="utf-8")
    hidden_dir = case_dir / "hidden_tests"

    cost_usd = 0.0
    credits = 0.0
    findings: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        base_practice = tmp_root / "base_practice"
        export_practice_repo_at_commit(repo_root, meta["base_commit"], base_practice)

        dev_work = tmp_root / "dev_work"
        create_temp_practice_git_repo(base_practice, dev_work)
        meta_dir = tmp_root / "meta"

        try:
            dev_prompt = (
                "Implement this approved task specification and plan in the Mini-ROLL workspace. "
                "Stay strictly within scope_paths and run pytest and ruff check . before "
                "finishing (do not leave lockfiles):\n\n"
                f"## Task Specification\n{json.dumps(task_plan, indent=2)}\n\n"
                f"## Approved Plan\n{plan_md}"
            )
            d_res = adapter.run_role(
                role="developer",
                prompt=dev_prompt,
                work_dir=dev_work,
                session_meta_dir=meta_dir / "dev",
                resume=False,
                playbook_text=playbook_text,
            )
            cost_usd += d_res.cost_usd
            credits += d_res.credits
        except RuntimeStoppedError as exc:
            return {
                "passed": False,
                "cost_usd": cost_usd,
                "credits": credits,
                "findings": [{"kind": "script-failure", "message": str(exc)}],
            }
        finally:
            adapter.cleanup_session_transcript(dev_work)

        # Hidden tests are copied in ONLY after Developer has exited!
        check = run_script_checks(
            temp_repo=dev_work,
            base_practice_dir=base_practice,
            scope_paths=task_plan["scope_paths"],
            expected_test_changes=task_plan.get("expected_test_changes", []),
            hidden_tests_dir=hidden_dir,
        )
        if not check.passed:
            return {
                "passed": False,
                "cost_usd": cost_usd,
                "credits": credits,
                "findings": check.issues,
            }

        # Blind Reviewer: receives task, plan, and diff ONLY — NOT hidden tests, NOT old/new label!
        rev_work = tmp_root / "rev_work"
        materialize_throwaway_copy(base_practice, check.diff_text, rev_work)
        rev_prompt = (
            "Blind evaluation: review the workspace and unified diff strictly against the task "
            "specification and approved plan:\n\n"
            f"## Task Specification\n{json.dumps(task_plan, indent=2)}\n\n"
            f"## Approved Plan\n{plan_md}\n\n"
            f"## Unified Diff\n```diff\n{check.diff_text[:16000]}\n```"
        )
        try:
            r_res = adapter.run_role(
                role="reviewer",
                prompt=rev_prompt,
                work_dir=rev_work,
                session_meta_dir=meta_dir / "rev",
                resume=False,
                json_schema=CHECKER_SCHEMA,
                validator=validate_checker_output,
                extra_deny_paths=[dev_work],
            )
            cost_usd += r_res.cost_usd
            credits += r_res.credits
            assert r_res.structured is not None
            if not r_res.structured["passed"]:
                return {
                    "passed": False,
                    "cost_usd": cost_usd,
                    "credits": credits,
                    "findings": r_res.structured["issues"],
                }
        except RuntimeStoppedError as exc:
            return {
                "passed": False,
                "cost_usd": cost_usd,
                "credits": credits,
                "findings": [{"kind": "script-failure", "message": str(exc)}],
            }
        finally:
            adapter.cleanup_session_transcript(rev_work)

        # Tester runs only when ui_check_required is True
        if task_plan.get("ui_check_required"):
            test_work = tmp_root / "test_work"
            materialize_throwaway_copy(base_practice, check.diff_text, test_work)
            t_prompt = (
                "Exercise the running Mini-ROLL app in headless Chrome Playwright (`--no-sandbox`) "
                "against all UI acceptance criteria, then shut down the server:\n\n"
                f"{json.dumps(task_plan, indent=2)}"
            )
            try:
                t_res = adapter.run_role(
                    role="tester",
                    prompt=t_prompt,
                    work_dir=test_work,
                    session_meta_dir=meta_dir / "tester",
                    resume=False,
                    json_schema=CHECKER_SCHEMA,
                    validator=validate_checker_output,
                    extra_deny_paths=[dev_work],
                )
                cost_usd += t_res.cost_usd
                credits += t_res.credits
                assert t_res.structured is not None
                if not t_res.structured["passed"]:
                    return {
                        "passed": False,
                        "cost_usd": cost_usd,
                        "credits": credits,
                        "findings": t_res.structured["issues"],
                    }
            except RuntimeStoppedError as exc:
                return {
                    "passed": False,
                    "cost_usd": cost_usd,
                    "credits": credits,
                    "findings": [{"kind": "script-failure", "message": str(exc)}],
                }
            finally:
                adapter.cleanup_session_transcript(test_work)

    return {
        "passed": True,
        "cost_usd": round(cost_usd, 6),
        "credits": round(credits, 4),
        "findings": findings,
    }


def evaluate_acceptance_rule(
    old_train_passes: dict[str, int],
    new_train_passes: dict[str, int],
    old_holdout_passes: dict[str, int],
    new_holdout_passes: dict[str, int],
    old_cost: float,
    new_cost: float,
    runs_per_task: int = 3,
    tiebreaker_passes: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Evaluate Section 3.3 acceptance & G3 regression rule."""
    old_train_score = sum(1 for v in old_train_passes.values() if v >= runs_per_task)
    new_train_score = sum(1 for v in new_train_passes.values() if v >= runs_per_task)

    old_holdout_score = sum(1 for v in old_holdout_passes.values() if v >= runs_per_task)
    new_holdout_score = sum(1 for v in new_holdout_passes.values() if v >= runs_per_task)

    regressions: list[str] = []
    all_old = {**old_train_passes, **old_holdout_passes}
    all_new = {**new_train_passes, **new_holdout_passes}
    ties = tiebreaker_passes or {}

    for case_id, old_p in all_old.items():
        if old_p < runs_per_task:
            continue
        new_p = all_new.get(case_id, 0)
        if runs_per_task == 3:
            if new_p <= 1:
                regressions.append(case_id)
            elif new_p == 2 and ties.get(case_id, 0) < 3:
                regressions.append(case_id)
        elif new_p < runs_per_task:
            regressions.append(case_id)

    reasons: list[str] = []
    if new_train_score <= old_train_score:
        reasons.append(f"train_score_not_up ({old_train_score} -> {new_train_score})")
    if regressions:
        reasons.append(f"regressions: {regressions}")
    if old_holdout_passes and new_holdout_score < old_holdout_score:
        reasons.append(f"holdout_dropped ({old_holdout_score} -> {new_holdout_score})")
    if old_cost > 0 and new_cost > old_cost * 1.20:
        reasons.append(f"cost_exceeded_20pct ({old_cost:.4f} -> {new_cost:.4f})")

    return {
        "accepted": len(reasons) == 0,
        "old_train_score": old_train_score,
        "new_train_score": new_train_score,
        "old_holdout_score": old_holdout_score,
        "new_holdout_score": new_holdout_score,
        "regressions": regressions,
        "old_cost": round(old_cost, 6),
        "new_cost": round(new_cost, 6),
        "reasons": reasons,
    }


def run_calibration(repo_root: Path, adapter: Any, calibration_dir: Path) -> dict[str, Any]:
    """Run Reviewer and Tester against hand-labelled examples; require >= 9/10 agreement."""
    examples = sorted(
        p for p in calibration_dir.iterdir() if p.is_dir() and (p / "example.json").is_file()
    )
    if not examples:
        raise RuntimeError(f"No calibration examples found in {calibration_dir}")

    agreed = 0
    total_cost = 0.0
    details: list[dict[str, Any]] = []

    for ex_dir in examples:
        spec = json.loads((ex_dir / "example.json").read_text(encoding="utf-8"))
        role = spec["role"]  # "reviewer" or "tester"
        expected_passed = bool(spec["expected_passed"])
        base_commit = spec["base_commit"]
        task_plan = spec["task"]
        patch_text = (ex_dir / "candidate.patch").read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            base_practice = tmp_root / "base"
            export_practice_repo_at_commit(repo_root, base_commit, base_practice)
            work = tmp_root / "work"
            materialize_throwaway_copy(base_practice, patch_text, work)

            if role == "reviewer":
                prompt = (
                    "Review this workspace and diff strictly against the task specification:\n\n"
                    f"## Task\n{json.dumps(task_plan, indent=2)}\n\n"
                    f"## Diff\n```diff\n{patch_text[:12000]}\n```"
                )
            else:
                prompt = (
                    "Exercise the running Mini-ROLL server in this workspace against the task "
                    "acceptance criteria (use HTTP and Playwright Chrome `--no-sandbox` when "
                    "ui_check_required is true), then stop the server:\n\n"
                    f"{json.dumps(task_plan, indent=2)}"
                )
            res = adapter.run_role(
                role=role,
                prompt=prompt,
                work_dir=work,
                session_meta_dir=tmp_root / "meta",
                resume=False,
                json_schema=CHECKER_SCHEMA,
                validator=validate_checker_output,
            )
            adapter.cleanup_session_transcript(work)

        assert res.structured is not None
        actual_passed = bool(res.structured["passed"])
        match = actual_passed == expected_passed
        if match:
            agreed += 1
        total_cost += res.cost_usd
        details.append(
            {
                "id": ex_dir.name,
                "role": role,
                "expected_passed": expected_passed,
                "actual_passed": actual_passed,
                "agreed": match,
                "summary": res.structured["summary"],
            }
        )

    ratio = agreed / len(examples)
    return {
        "total": len(examples),
        "agreed": agreed,
        "agreement_ratio": round(ratio, 4),
        "calibrated": agreed >= 9 and ratio >= 0.90,
        "total_cost_usd": round(total_cost, 6),
        "details": details,
    }


def run_suite_for_playbook(
    repo_root: Path,
    adapter: Any,
    cases: list[Path],
    playbook_text: str,
    runs_per_task: int = 3,
) -> dict[str, Any]:
    passes: dict[str, int] = {}
    all_findings: list[dict[str, Any]] = []
    total_cost = 0.0
    for case_dir in cases:
        case_passes = 0
        for run_idx in range(1, runs_per_task + 1):
            trial = run_single_replay_trial(repo_root, adapter, case_dir, playbook_text)
            total_cost += float(trial["cost_usd"])
            if trial["passed"]:
                case_passes += 1
            else:
                for f in trial["findings"]:
                    all_findings.append({**f, "case_id": case_dir.name, "run": run_idx})
        passes[case_dir.name] = case_passes
    return {
        "passes": passes,
        "task_score": sum(1 for v in passes.values() if v >= runs_per_task),
        "task_total": len(cases),
        "total_cost_usd": round(total_cost, 6),
        "findings": all_findings,
    }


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
    parser = argparse.ArgumentParser(description="Validate exams, calibrate checkers, or replay.")
    parser.add_argument("--runtime", choices=["claude", "copilot"], default="claude")
    parser.add_argument("--model", default=None)
    parser.add_argument("--exam-dir", type=Path, default=ROOT / "exams" / "developer")
    parser.add_argument("--validate-exams", action="store_true")
    parser.add_argument("--prove-isolation", action="store_true")
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--compare", type=Path, default=None, help="Candidate SKILL.md path.")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--session-budget-usd", type=float, default=1.25)
    args = parser.parse_args()

    cases = verify_locked_exam(ROOT, args.exam_dir)
    holdouts = list_case_dirs(args.exam_dir / "holdout")

    if args.validate_exams:
        for c in [*cases, *holdouts]:
            validate_exam_case(ROOT, c)
        print(f"OK: Validated {len(cases)} train case(s) and {len(holdouts)} hold-out case(s).")
        return 0

    if args.prove_isolation:
        proof = prove_developer_cannot_read_answers(ROOT, args.exam_dir)
        print(json.dumps(proof, indent=2))
        return 0 if all(proof.values()) else 1

    adapter = build_adapter(args.runtime, args.model, args.session_budget_usd)

    if args.calibrate:
        cal = run_calibration(ROOT, adapter, args.exam_dir / "calibration")
        out_path = ROOT / "results" / "developer" / f"calibration-{args.runtime}.json"
        out_path.write_text(json.dumps(cal, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(cal, indent=2))
        return 0 if cal["calibrated"] else 1

    live_pb = (ROOT / "kit" / "skills" / "developer-playbook" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    live_hash = hashlib.sha256(live_pb.encode("utf-8")).hexdigest()

    if args.baseline:
        train_res = run_suite_for_playbook(ROOT, adapter, cases, live_pb, runs_per_task=args.runs)
        out = {
            "runtime": args.runtime,
            "cli_version": adapter.get_cli_version(),
            "model": adapter.model,
            "playbook_hash": live_hash,
            "runs_per_task": args.runs,
            "train": train_res,
        }
        out_path = ROOT / "results" / "developer" / f"baseline-{args.runtime}.json"
        out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(out, indent=2))
        return 0

    if args.compare:
        cand_pb = args.compare.read_text(encoding="utf-8")
        old_train = run_suite_for_playbook(ROOT, adapter, cases, live_pb, runs_per_task=args.runs)
        new_train = run_suite_for_playbook(ROOT, adapter, cases, cand_pb, runs_per_task=args.runs)
        old_hold = (
            run_suite_for_playbook(ROOT, adapter, holdouts, live_pb, runs_per_task=args.runs)
            if holdouts
            else {"passes": {}, "total_cost_usd": 0.0}
        )
        new_hold = (
            run_suite_for_playbook(ROOT, adapter, holdouts, cand_pb, runs_per_task=args.runs)
            if holdouts
            else {"passes": {}, "total_cost_usd": 0.0}
        )
        verdict = evaluate_acceptance_rule(
            old_train_passes=old_train["passes"],
            new_train_passes=new_train["passes"],
            old_holdout_passes=old_hold["passes"],
            new_holdout_passes=new_hold["passes"],
            old_cost=old_train["total_cost_usd"] + old_hold["total_cost_usd"],
            new_cost=new_train["total_cost_usd"] + new_hold["total_cost_usd"],
            runs_per_task=args.runs,
        )
        print(
            json.dumps(
                {"verdict": verdict, "old_train": old_train, "new_train": new_train},
                indent=2,
            )
        )
        return 0 if verdict["accepted"] else 1

    parser.error(
        "Specify one of --validate-exams, --prove-isolation, --calibrate, --baseline, --compare"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
