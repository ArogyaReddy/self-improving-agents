"""Unit tests for tools/improve.py (M3 trigger counting, G2 gate, Advisor, decision)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tools.improve import (
    append_rejected_log,
    apply_approved_playbook,
    evaluate_trigger_status,
    run_advisor_proposal,
    should_run_advisor_for_kind,
)
from tools.runtimes import FakeRuntimeAdapter

ROOT = Path(__file__).resolve().parents[1]


def setup_improve_repo(tmp_dir: Path) -> tuple[Path, str]:
    repo = tmp_dir / "repo"
    repo.mkdir(parents=True)
    shutil.copytree(ROOT / "pipeline", repo / "pipeline")
    shutil.copytree(ROOT / "practice-repo", repo / "practice-repo")
    (repo / "pipeline-runs" / "developer").mkdir(parents=True)
    (repo / "pipeline-rejected-changes").mkdir(parents=True)
    log = "pipeline-rejected-changes/developer.md"
    shutil.copy2(ROOT / log, repo / log)
    (repo / "pipeline-checks" / "developer" / "cases").mkdir(parents=True)

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@local"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

    pb_bytes = (repo / "pipeline" / "skills" / "developer-playbook" / "SKILL.md").read_bytes()
    pb_hash = hashlib.sha256(pb_bytes).hexdigest()
    return repo, pb_hash


def write_fake_run(
    repo: Path,
    run_id: str,
    pb_hash: str,
    kinds: list[str],
    status: str = "DONE",
    has_diff: bool = True,
) -> Path:
    rdir = repo / "pipeline-runs" / "developer" / run_id
    rdir.mkdir(parents=True, exist_ok=True)
    findings = [{"kind": k, "message": f"issue {k}", "location": "engine.py"} for k in kinds]
    state = {
        "run_id": run_id,
        "status": status,
        "playbook_hash": pb_hash,
        "findings": findings,
    }
    (rdir / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (rdir / "findings.json").write_text(json.dumps(findings), encoding="utf-8")
    if has_diff:
        (rdir / "diff.patch").write_text("--- a/x\n+++ b/x\n", encoding="utf-8")
    return rdir


class ImproveLoopTests(unittest.TestCase):
    def test_trigger_counts_3_tasks_per_kind_ignores_other_and_resets_after_round(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, pb_hash = setup_improve_repo(Path(tmp))

            # 3 tasks with 'other' must NEVER trigger
            for idx in range(1, 4):
                write_fake_run(repo, f"20261224-01000{idx}-aaa", pb_hash, ["other"])
            t0 = evaluate_trigger_status(repo, pb_hash)
            self.assertFalse(t0["triggered"])

            # 2 tasks with 'stale-state' -> not yet triggered
            write_fake_run(repo, "20261224-020001-bbb", pb_hash, ["stale-state", "stale-state"])
            write_fake_run(repo, "20261224-020002-bbb", pb_hash, ["stale-state"])
            t1 = evaluate_trigger_status(repo, pb_hash)
            self.assertFalse(t1["triggered"])
            self.assertEqual(t1["counts"]["stale-state"], 2)

            # 3rd task with 'stale-state' -> triggers!
            write_fake_run(repo, "20261224-020003-bbb", pb_hash, ["stale-state"])
            t2 = evaluate_trigger_status(repo, pb_hash)
            self.assertTrue(t2["triggered"])
            self.assertEqual(t2["trigger_kind"], "stale-state")
            self.assertEqual(len(t2["trigger_runs"]), 3)

            # Recording a completed advisor round resets counts for runs up to that round
            rounds_file = repo / "pipeline-runs" / "developer" / "advisor-rounds.json"
            rounds_file.write_text(
                json.dumps(
                    [
                        {
                            "round_id": "round-1",
                            "playbook_hash": pb_hash,
                            "covered_runs": [
                                "20261224-020001-bbb",
                                "20261224-020002-bbb",
                                "20261224-020003-bbb",
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            t3 = evaluate_trigger_status(repo, pb_hash)
            self.assertFalse(t3["triggered"])

    def test_g2_skips_advisor_when_stopped_tasks_lack_reference_and_no_past_task_exists(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, pb_hash = setup_improve_repo(Path(tmp))
            for idx in range(1, 4):
                write_fake_run(
                    repo,
                    f"20261224-03000{idx}-stp",
                    pb_hash,
                    ["missing-confirmation"],
                    status="STOPPED",
                    has_diff=False,
                )
            trig = evaluate_trigger_status(repo, pb_hash)
            self.assertTrue(trig["triggered"])
            eligibility = should_run_advisor_for_kind(
                repo, "missing-confirmation", trig["trigger_runs"]
            )
            self.assertFalse(eligibility["can_run"])
            self.assertEqual(len(eligibility["dropped_runs"]), 3)

    def test_advisor_copies_only_train_inputs_and_outputs_candidate_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, pb_hash = setup_improve_repo(Path(tmp))
            for idx in range(1, 4):
                write_fake_run(repo, f"20261224-04000{idx}-ok", pb_hash, ["stale-state"])

            seen_files: list[str] = []

            def advisor_fn(work_dir: Path) -> dict[str, Any]:
                seen_files.extend(sorted(p.name for p in work_dir.iterdir()))
                skill = work_dir / "SKILL.md"
                skill.write_text(
                    skill.read_text(encoding="utf-8")
                    + "\n4. **Refresh Conversation Snapshots**\n"
                    "   - Refresh `indicatives_snapshot` across all active conversations.\n",
                    encoding="utf-8",
                )
                return {
                    "summary": "Add conversation snapshot refresh rule",
                    "rationale": (
                        "Prevents stale-state across multi-conversation indicative updates."
                    ),
                }

            fake = FakeRuntimeAdapter(advisor_fn=advisor_fn)
            proposal = run_advisor_proposal(
                repo_root=repo,
                adapter=fake,
                round_id="round-test",
                trigger_kind="stale-state",
                trigger_runs=[
                    "20261224-040001-ok",
                    "20261224-040002-ok",
                    "20261224-040003-ok",
                ],
            )
            # Only SKILL.md, findings.json, rejected.md were copied into Advisor workspace
            self.assertEqual(seen_files, ["SKILL.md", "findings.json", "rejected.md"])
            cand_path = Path(proposal["candidate_path"])
            self.assertTrue(cand_path.is_file())
            self.assertIn("Refresh Conversation Snapshots", cand_path.read_text(encoding="utf-8"))

            # Test rejection logging
            append_rejected_log(
                repo_root=repo,
                summary=proposal["summary"],
                train_score="4/5 -> 4/5",
                holdout_score="n/a",
                regressions=[],
                why="train_score_not_up",
            )
            log = repo / "pipeline-rejected-changes" / "developer.md"
            rej_md = log.read_text(encoding="utf-8")
            self.assertIn("Add conversation snapshot refresh rule", rej_md)

            # Test approval commit + runtime sync
            commit_sha = apply_approved_playbook(
                repo_root=repo,
                candidate_path=cand_path,
                summary=proposal["summary"],
                score_note="train 4/5 -> 5/5 (M3 rehearsal)",
            )
            self.assertTrue(len(commit_sha) >= 7)
            skill = Path("skills") / "developer-playbook" / "SKILL.md"
            live_text = (repo / "pipeline" / skill).read_text(encoding="utf-8")
            self.assertIn("Refresh Conversation Snapshots", live_text)
            claude_synced = (
                repo / ".claude" / "skills" / "developer-playbook" / "SKILL.md"
            ).read_text(encoding="utf-8")
            self.assertEqual(live_text, claude_synced)


if __name__ == "__main__":
    unittest.main()
