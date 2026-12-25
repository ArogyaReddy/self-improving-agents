"""Report a miss on a finished run, then approve or reject the Advisor's one rule (3.6 Run B)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.support import needs_host
from tests.test_pipeline import init_mini_repo
from tests.test_project_run import small_js_repo
from tests.test_self_change import small_repo
from tools.pipeline import report_miss, run_pipeline_continue, run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter, RuntimeStoppedError

OK = {"passed": True, "summary": "ok", "issues": []}


def advisor_fn(role: str = "developer", rule: str = "Always double check scope paths.") -> Any:
    def fn(work_dir: Path) -> dict[str, Any]:
        return {
            "summary": "Add a scope double-check",
            "rationale": "The miss slipped through with no second look at scope.",
            "role": role,
            "rule": rule,
        }

    return fn


def note_dev(work: Path, call: int, resume: bool) -> dict[str, Any]:
    (work / "tools" / "note.py").write_text("X = 1\n", encoding="utf-8")
    return {"text": "done"}


def done_repo_run(tmp: str) -> tuple[Path, dict[str, Any]]:
    repo = small_repo(tmp)
    adapter = FakeRuntimeAdapter(developer_fn=note_dev, reviewer_outputs=[OK], tester_outputs=[OK])
    state = run_pipeline_start(repo, adapter, goal="Add a note.", lite=True, target="repo")
    assert state["status"] == "DONE", state.get("findings")
    return repo, state


def stopped_repo_run(tmp: str) -> tuple[Path, dict[str, Any]]:
    repo = small_repo(tmp)

    def protected_dev(work: Path, call: int, resume: bool) -> dict[str, Any]:
        (work / "conftest.py").write_text("X = 1\n", encoding="utf-8")
        return {"text": "done"}

    adapter = FakeRuntimeAdapter(developer_fn=protected_dev)
    state = run_pipeline_start(
        repo, adapter, goal="Touch a protected file.", lite=True, target="repo"
    )
    assert state["status"] == "STOPPED", state
    return repo, state


def done_practice_run(tmp: str) -> tuple[Path, dict[str, Any]]:
    repo = init_mini_repo(Path(tmp))

    def data_dev(work: Path, call: int, resume: bool) -> dict[str, Any]:
        data_py = work / "mini_roll" / "data.py"
        data_py.write_text(data_py.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        return {"text": "done"}

    adapter = FakeRuntimeAdapter(developer_fn=data_dev, reviewer_outputs=[OK], tester_outputs=[OK])
    state = run_pipeline_start(repo, adapter, goal="Tweak a knowledge topic.", lite=True)
    assert state["status"] == "DONE", state.get("findings")
    return repo, state


class ReportMissTests(unittest.TestCase):
    def test_records_finding_and_pauses_with_a_rule_proposal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = done_repo_run(tmp)
            with tempfile.TemporaryDirectory() as pr_tmp:
                pipeline_root = Path(pr_tmp)
                adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn())
                result = report_miss(
                    repo_root=repo,
                    adapter=adapter,
                    run_id=state["run_id"],
                    kind="missed-requirement",
                    goal="A secret file leaked into the diff.",
                    pipeline_root=pipeline_root,
                )

                self.assertEqual(result["status"], "WAITING_FOR_APPROVAL")
                finding = result["findings"][-1]
                self.assertEqual(
                    finding,
                    {
                        "kind": "missed-requirement",
                        "message": "A secret file leaked into the diff.",
                        "location": "manager-report",
                        "source": "manager",
                    },
                )
                proposal = result["rule_proposal"]
                self.assertEqual(proposal["role"], "developer")
                self.assertEqual(proposal["rule"], "Always double check scope paths.")
                self.assertTrue(proposal["summary"])
                self.assertTrue(proposal["rationale"])

                run_dir = repo / "pipeline-runs" / "developer" / state["run_id"]
                on_disk = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
                self.assertEqual(on_disk["status"], "WAITING_FOR_APPROVAL")
                findings_text = (run_dir / "findings.json").read_text(encoding="utf-8")
                findings_on_disk = json.loads(findings_text)
                self.assertIn(finding, findings_on_disk)

    def test_a_stopped_run_can_also_report_a_miss(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = stopped_repo_run(tmp)
            with tempfile.TemporaryDirectory() as pr_tmp:
                adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn(role="tester"))
                result = report_miss(
                    repo_root=repo,
                    adapter=adapter,
                    run_id=state["run_id"],
                    kind="script-failure",
                    goal="The protected-file stop was never explained to the user.",
                    pipeline_root=Path(pr_tmp),
                )
                self.assertEqual(result["status"], "WAITING_FOR_APPROVAL")
                self.assertEqual(result["rule_proposal"]["role"], "tester")

    def test_records_finding_and_pauses_for_a_practice_target_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = done_practice_run(tmp)
            with tempfile.TemporaryDirectory() as pr_tmp:
                adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn(role="planner"))
                result = report_miss(
                    repo_root=repo,
                    adapter=adapter,
                    run_id=state["run_id"],
                    kind="made-up-answer",
                    goal="The topic answer referenced a policy that does not exist.",
                    pipeline_root=Path(pr_tmp),
                )
                self.assertEqual(result["status"], "WAITING_FOR_APPROVAL")
                self.assertEqual(result["rule_proposal"]["role"], "planner")

    @needs_host
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_records_finding_for_a_project_target_run_found_under_its_runs_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_js_repo(tmp)
            runs_root = Path(tmp) / "runs"

            def patch_lib(work: Path, call: int, resume: bool) -> dict[str, Any]:
                (work / "lib.js").write_text(
                    "exports.add = (a, b) => a + b;\n// patched\n", encoding="utf-8"
                )
                return {"text": "done"}

            adapter = FakeRuntimeAdapter(
                developer_fn=patch_lib, reviewer_outputs=[OK], tester_outputs=[OK]
            )
            state = run_pipeline_start(
                repo, adapter, goal="Patch lib.js.", lite=True, target="project",
                runs_root=runs_root,
            )
            self.assertEqual(state["status"], "DONE", state.get("findings"))

            with tempfile.TemporaryDirectory() as pr_tmp:
                miss_adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn())
                result = report_miss(
                    repo_root=repo,
                    adapter=miss_adapter,
                    run_id=state["run_id"],
                    kind="missed-requirement",
                    goal="The library change had no changelog entry.",
                    runs_root=runs_root,
                    pipeline_root=Path(pr_tmp),
                )
                self.assertEqual(result["status"], "WAITING_FOR_APPROVAL")
                self.assertTrue((runs_root / state["run_id"] / "findings.json").is_file())


class ContinueRuleProposalTests(unittest.TestCase):
    def _report(self, repo: Path, run_id: str, pipeline_root: Path) -> dict[str, Any]:
        adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn())
        return report_miss(
            repo_root=repo,
            adapter=adapter,
            run_id=run_id,
            kind="missed-requirement",
            goal="A secret file leaked into the diff.",
            pipeline_root=pipeline_root,
        )

    def test_continue_yes_writes_the_rule_and_restores_the_earlier_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = done_repo_run(tmp)
            with tempfile.TemporaryDirectory() as pr_tmp:
                pipeline_root = Path(pr_tmp)
                self._report(repo, state["run_id"], pipeline_root)

                result = run_pipeline_continue(
                    repo_root=repo,
                    adapter=FakeRuntimeAdapter(),
                    run_id=state["run_id"],
                    decision_yes=True,
                )

                self.assertEqual(result["status"], "DONE")
                self.assertNotIn("rule_proposal", result)
                rule_file = pipeline_root / "pipeline" / "rules" / "developer.md"
                self.assertIn("Always double check scope paths.", rule_file.read_text())

    def test_continue_no_logs_the_rejection_and_writes_no_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = done_repo_run(tmp)
            with tempfile.TemporaryDirectory() as pr_tmp:
                pipeline_root = Path(pr_tmp)
                self._report(repo, state["run_id"], pipeline_root)

                result = run_pipeline_continue(
                    repo_root=repo,
                    adapter=FakeRuntimeAdapter(),
                    run_id=state["run_id"],
                    decision_yes=False,
                )

                self.assertEqual(result["status"], "DONE")
                self.assertNotIn("rule_proposal", result)
                rule_file = pipeline_root / "pipeline" / "rules" / "developer.md"
                self.assertFalse(rule_file.is_file())
                rejected = pipeline_root / "pipeline-rejected-changes" / "rules.md"
                self.assertIn("Always double check scope paths.", rejected.read_text())

    def test_continue_restores_stopped_status_too(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = stopped_repo_run(tmp)
            with tempfile.TemporaryDirectory() as pr_tmp:
                self._report(repo, state["run_id"], Path(pr_tmp))

                result = run_pipeline_continue(
                    repo_root=repo,
                    adapter=FakeRuntimeAdapter(),
                    run_id=state["run_id"],
                    decision_yes=True,
                )
                self.assertEqual(result["status"], "STOPPED")

    def test_existing_developer_playbook_round_is_dispatched_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = done_repo_run(tmp)
            run_dir = repo / "pipeline-runs" / "developer" / state["run_id"]
            on_disk = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
            on_disk["status"] = "WAITING_FOR_APPROVAL"
            on_disk["improvement_proposal"] = {"summary": "s", "verdict": {}}
            (run_dir / "state.json").write_text(json.dumps(on_disk), encoding="utf-8")

            with mock.patch(
                "tools.improve.resume_improvement_checkpoint",
                return_value={"status": "UPGRADE_COMMITTED"},
            ) as mocked:
                result = run_pipeline_continue(
                    repo_root=repo,
                    adapter=FakeRuntimeAdapter(),
                    run_id=state["run_id"],
                    decision_yes=True,
                )
            mocked.assert_called_once()
            self.assertEqual(result["status"], "UPGRADE_COMMITTED")


class ReportMissFailureCaseTests(unittest.TestCase):
    def test_an_unknown_run_id_stops_before_any_agent_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn())
            with self.assertRaises(FileNotFoundError):
                report_miss(
                    repo_root=repo,
                    adapter=adapter,
                    run_id="no-such-run",
                    kind="missed-requirement",
                    goal="Something was missed.",
                )
            self.assertEqual(adapter.calls, [])

    def test_an_invalid_kind_stops_before_any_agent_call(self) -> None:
        adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn())
        with self.assertRaises(ValueError):
            report_miss(
                repo_root=Path("/does/not/matter"),
                adapter=adapter,
                run_id="whatever",
                kind="not-a-real-kind",
                goal="Something was missed.",
            )
        self.assertEqual(adapter.calls, [])

    def test_an_empty_goal_stops_before_any_agent_call(self) -> None:
        adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn())
        with self.assertRaises(ValueError):
            report_miss(
                repo_root=Path("/does/not/matter"),
                adapter=adapter,
                run_id="whatever",
                kind="missed-requirement",
                goal="   ",
            )
        self.assertEqual(adapter.calls, [])

    def test_a_running_or_checkpointed_run_refuses_and_keeps_its_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            run_dir = repo / "pipeline-runs" / "developer" / "mid-flight"
            run_dir.mkdir(parents=True)
            before = {
                "run_id": "mid-flight",
                "status": "WAITING_FOR_GO",
                "findings": [],
            }
            (run_dir / "state.json").write_text(json.dumps(before), encoding="utf-8")

            adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn())
            with self.assertRaises(RuntimeError):
                report_miss(
                    repo_root=repo,
                    adapter=adapter,
                    run_id="mid-flight",
                    kind="missed-requirement",
                    goal="Something was missed.",
                )
            self.assertEqual(adapter.calls, [])
            after = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(after, before)

    def test_advisor_failure_keeps_the_finding_and_the_runs_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = done_repo_run(tmp)

            def failing_advisor(work_dir: Path) -> dict[str, Any]:
                raise RuntimeStoppedError("timeout: advisor exceeded its budget")

            with tempfile.TemporaryDirectory() as pr_tmp:
                adapter = FakeRuntimeAdapter(advisor_fn=failing_advisor)
                result = report_miss(
                    repo_root=repo,
                    adapter=adapter,
                    run_id=state["run_id"],
                    kind="missed-requirement",
                    goal="A secret file leaked into the diff.",
                    pipeline_root=Path(pr_tmp),
                )

                self.assertEqual(result["status"], "DONE")
                self.assertNotIn("rule_proposal", result)
                self.assertEqual(
                    result["findings"][-1]["message"], "A secret file leaked into the diff."
                )

    def test_an_invalid_rule_from_the_advisor_keeps_the_finding_and_the_runs_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = done_repo_run(tmp)

            def bad_role_advisor(work_dir: Path) -> dict[str, Any]:
                return {
                    "summary": "s",
                    "rationale": "r",
                    "role": "reviewer",  # not an allowed rule role
                    "rule": "Some rule.",
                }

            with tempfile.TemporaryDirectory() as pr_tmp:
                adapter = FakeRuntimeAdapter(advisor_fn=bad_role_advisor)
                result = report_miss(
                    repo_root=repo,
                    adapter=adapter,
                    run_id=state["run_id"],
                    kind="missed-requirement",
                    goal="A secret file leaked into the diff.",
                    pipeline_root=Path(pr_tmp),
                )

                self.assertEqual(result["status"], "DONE")
                self.assertNotIn("rule_proposal", result)
                self.assertEqual(len(result["findings"]), 1)


if __name__ == "__main__":
    unittest.main()
