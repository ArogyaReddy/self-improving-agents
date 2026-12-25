# Plan: Finish the Self-Improving Agent Pipeline's open items (ISS-0038, spend caps, learning, visibility, autostart, plugin blocker, Copilot)

> **Draft, not yet approved.** Written by the Planner and Analyzer, run `20261225-115824AM-acc854`, 2026-12-25. Source: the Progress tracker in `04-pipeline-plan.md`.
>
> **Review notes (read before approving):**
> 1. **Plugin (Task 9) is wrong.** It only documents a blocker, and that blocker is out of date: `--project` runs already use the target project's own test and lint commands (`tools/workspace_checks.py`). No plugin would be built.
> 2. **Automatic start (Task 8) is instructions only.** Nothing enforces it, so it can be skipped.
> 3. **Copilot (Tasks 10, 11)** adds a readiness check and written steps. The real runs still need a person.


**Requirement:** Finish the pipeline's own open items (not the Mini-ROLL app), using docs/04-pipeline-plan.md's Progress tracker as the source of truth, in this order: (1) unify the duplicated flat and tree Developer/Reviewer/Tester build loops into one shared implementation (ISS-0038); (2) make a session's own spend cap resume the same session automatically instead of stopping the run, keep showing accumulated spend, and only stop on a total limit the Manager set explicitly, while retry limits still apply; (3) make every stopped, failed or hand-fixed run automatically propose an Advisor rule without a manual report, still subject to the Manager's accept/reject; (4) add one status command and a notification whenever a run pauses or ends; (5) let an ordinary build or fix request start the pipeline without /pipeline, with a documented opt-out, in any project where it is installed; (6) record the real, person-and-external-repo blocker on turning the pipeline into the reusable axon-pipeline plugin (docs/05-axon-pipeline-plugin-plan.md), rather than claiming false progress; (7) make the Copilot CLI path fail fast and clearly when not logged in, and write the exact person-required runbook for one live Copilot CLI run plus one check each in VS Code and VS Code Insiders. Work stays inside tools/, tests/, pipeline/ and docs/, never touching .claude/, .github/ copies, pipeline-checks/, pipeline-runs/, or tools/workspace_checks.py, and every task adds a direct test under tests/.
**Counts:** 7 feature(s), 7 story/ies, 11 task(s)
**Max total spend:** $20.00

## Tree
- [ ] Feature: Shared build loop (ISS-0038)
  - [ ] Story: Unify the flat and tree build loops into one implementation
    - AC: tools/pipeline.py contains exactly one Developer→checks→Reviewer→Tester retry-loop implementation, shared by the flat task path and the tree task path.
    - AC: Every existing test in tests/test_loop.py, tests/test_plan_tree.py, tests/test_pipeline.py, tests/test_scope_checkpoint.py and tests/test_project_run.py still passes unmodified.
    - AC: A direct test demonstrates a flat run and an equivalent single-task tree run take the same call sequence through the shared loop.
    - AC: Failure case: exhausting MAX_FIX_TRIES still ends the run STOPPED with partial work saved, for both the flat and tree paths.
    - AC: Failure case: an out-of-scope file written by the Developer still pauses the run at WAITING_FOR_SCOPE, unchanged for both paths.
    - [ ] Task 1: Extract one shared Developer/checks/Reviewer/Tester loop for flat and tree tasks
      - AC: tools/pipeline.py has exactly one implementation of the Developer-attempt / script-checks / scope-wait / Reviewer / Tester retry loop, used by both the flat task path and the tree task path (no duplicated attempt-loop code block).
      - AC: The full existing pytest suite (tests/test_loop.py, tests/test_plan_tree.py, tests/test_pipeline.py, tests/test_scope_checkpoint.py, tests/test_project_run.py and the rest) passes unmodified.
      - AC: A new direct test proves the shared helper is used by both code paths and that a flat run and an equivalent single-feature/single-story/single-task tree run, given identical Developer/Reviewer/Tester fakes, produce the same ordered call sequence.
      - AC: Failure case: a task whose script checks never pass within MAX_FIX_TRIES still ends the whole run STOPPED with partial work saved via `_keep_partial_work`, identically for a flat task and for a tree's last task.
      - AC: Failure case: an out-of-scope file written by the Developer still pauses the run at WAITING_FOR_SCOPE for both the flat and tree paths, unchanged.
      - scope: `tools/pipeline.py`
      - scope: `tests/test_build_loop_unified.py`
- [ ] Feature: Spend caps that never stop work
  - [ ] Story: A session budget cap triggers an automatic resume, never a stop by itself
    - AC: A session hitting its own spend cap is resumed automatically on the same session id rather than stopping the run, up to MAX_BUDGET_RESUMES, with MAX_FIX_TRIES for Reviewer/Tester feedback unaffected.
    - AC: Total spend is accumulated and displayed/stored after every session, including a resumed one, whether or not a total cap is set.
    - AC: A run only stops for an exceeded total spend when the Manager passed --max-task-usd explicitly; the previous implicit default total cap no longer applies.
    - AC: Failure case: a session that keeps hitting its cap past MAX_BUDGET_RESUMES still ends the run STOPPED with partial work saved.
    - AC: Failure case: an explicit --max-task-usd is still enforced even when every individual session stayed under its own cap.
    - [ ] Task 2: Distinguish a session's own spend-cap stop with a dedicated exception
      - AC: tools.runtimes.SessionBudgetExceeded is a subclass of RuntimeStoppedError carrying the session's already-spent cost on `.cost_usd`.
      - AC: ClaudeAdapter.run_role raises SessionBudgetExceeded (not the plain base class) when the CLI reports `error_max_budget_usd`, with `.cost_usd` equal to the envelope's `total_cost_usd`.
      - AC: CopilotAdapter.run_role raises SessionBudgetExceeded when its process output indicates the `--max-ai-credits` cap was hit, and a plain RuntimeStoppedError for every other non-zero exit.
      - AC: Failure case: a Claude envelope with `is_error: true` for an unrelated reason (e.g. rate limit, auth) still raises InfraError/RuntimeStoppedError, never SessionBudgetExceeded.
      - AC: Failure case: a Copilot non-zero exit with ordinary error text (no credit/limit wording) still raises the plain RuntimeStoppedError, not SessionBudgetExceeded.
      - scope: `tools/runtimes.py`
      - scope: `tests/test_runtimes.py`
    - [ ] Task 3: Auto-resume on a session budget cap and make the total-spend cap opt-in only
      - AC: A session that raises SessionBudgetExceeded is resumed automatically on the same session id, and the run's stored `total_cost_usd` includes that session's spend both before and after the resume.
      - AC: No run stops solely because a session hit its own budget/credit cap, up to MAX_BUDGET_RESUMES consecutive hits on the same task; MAX_FIX_TRIES for Reviewer/Tester feedback is unaffected and still applies on top.
      - AC: `default_limits()`'s second element (the total task cap) is `None` by default; a run only ends STOPPED for `task_budget_exceeded` when the Manager passed `--max-task-usd` explicitly on the command line.
      - AC: Failure case: a session that keeps hitting its own budget cap past MAX_BUDGET_RESUMES still ends the run STOPPED, with partial work saved, instead of looping forever.
      - AC: Failure case: an explicit --max-task-usd set by the Manager still stops a run whose total spend exceeds it, even if every individual session call stayed under its own per-session cap.
      - scope: `tools/pipeline.py`
      - scope: `tests/test_project_limits.py`
      - scope: `tests/test_scope_checkpoint.py`
      - scope: `tests/test_plan_tree.py`
      - scope: `tests/test_spend_cap_resume.py`
- [ ] Feature: Automatic learning from every stopped, failed or hand-fixed run
  - [ ] Story: Propose a rule automatically; the Manager still decides
    - AC: Every run that ends STOPPED, ends with at least one recorded finding, or had its scope hand-extended by the Manager automatically proposes exactly one Advisor rule and pauses WAITING_FOR_APPROVAL, with no --report-miss call.
    - AC: A run with zero findings, not stopped, and no scope extension ends normally (DONE) with no rule proposal and no extra pause.
    - AC: The Manager's --continue <run-id> --yes|--no on an auto-proposed rule writes pipeline/rules/<role>.md on yes or logs to pipeline-rejected-changes/rules.md on no, exactly like the existing --report-miss path.
    - AC: tools/pipeline.py main()'s summary output never raises an exception when printing a run that is WAITING_FOR_APPROVAL for an auto-proposed rule.
    - AC: Failure case: if the Advisor call itself fails, the run keeps its original DONE/STOPPED status and findings, with no crash and no silent rule.
    - AC: Failure case: --report-miss on an already auto-handled run is still accepted and adds its own separate finding/rule proposal, never silently dropped.
    - [ ] Task 4: Auto-propose an Advisor rule for every stopped, failed or hand-fixed run
      - AC: Every run that ends STOPPED, ends with at least one recorded finding, or had its scope hand-extended by the Manager automatically proposes exactly one Advisor rule and pauses WAITING_FOR_APPROVAL, with no --report-miss call needed.
      - AC: A run with zero findings, not stopped, and no scope extension ends normally (DONE) with no rule proposal and no extra pause.
      - AC: The Manager's --continue <run-id> --yes|--no on an auto-proposed rule behaves identically to today's manually reported one (writes pipeline/rules/<role>.md on yes, logs to pipeline-rejected-changes/rules.md on no).
      - AC: tools/pipeline.py main()'s summary output never raises an exception when printing a run that is WAITING_FOR_APPROVAL for an auto-proposed rule.
      - AC: Failure case: if the Advisor call itself fails (budget, bad JSON), the run keeps its original DONE/STOPPED status and findings, with no crash and no silent rule.
      - AC: Failure case: --report-miss on an already auto-handled run is still accepted and adds its own separate finding/rule proposal, never silently dropped.
      - AC: Failure case: calling --continue twice in a row on the same already-resolved auto-proposal never re-triggers a second proposal.
      - scope: `tools/pipeline.py`
      - scope: `tests/test_auto_rule_proposal.py`
    - [ ] Task 5: Document the automatic rule-proposal behaviour
      - AC: The Progress tracker row for 'Learning from misses (3.6)' in docs/04-pipeline-plan.md reflects the automatic-proposal behaviour built in Task 4, truthfully (describing it as built and tested with a stand-in adapter, not claiming a live-agent-verified state beyond what was actually run).
      - AC: pipeline/skills/pipeline/SKILL.md documents that a rule is now proposed automatically whenever a run stops, needs a fix, or has its scope hand-extended, in addition to the existing --report-miss command.
      - AC: No other row or section of docs/04-pipeline-plan.md changes.
      - AC: Failure case: the updated tracker wording does not claim a status better than what Task 4's tests actually demonstrate (a stand-in FakeRuntimeAdapter, not a live agent round).
      - scope: `docs/04-pipeline-plan.md`
      - scope: `pipeline/skills/pipeline/SKILL.md`
      - scope: `tests/test_pipeline_skill_docs.py`
- [ ] Feature: Visible pipeline status and notifications
  - [ ] Story: One status command and a pause/end notification
    - AC: python3 tools/pipeline.py --status lists every run's id, status and cost with no agent session started.
    - AC: python3 tools/pipeline.py --status <run-id> shows that run's full detail with no agent session started.
    - AC: A notification fires exactly once whenever main() finishes with DONE, STOPPED, or any WAITING_FOR_* pause, naming the run id and status.
    - AC: A notification failure or absence never changes a run's own outcome or exit code.
    - AC: Failure case: --status on an unknown run id, or with no runs directory at all, reports that plainly instead of raising.
    - [ ] Task 6: Add a `--status` command listing and detailing runs
      - AC: python3 tools/pipeline.py --status lists every run under the runs directory with its status and total cost, starting no agent session.
      - AC: python3 tools/pipeline.py --status <run-id> prints that one run's full detail (status, cost, calls, branch/stop-reason as applicable) without starting a new session.
      - AC: The same fields are shown whether a run just finished live or is inspected later via --status.
      - AC: Failure case: --status <run-id> for a run ID that does not exist on disk prints a clear 'unknown run' message and exits non-zero, without a traceback.
      - AC: Failure case: --status with an empty or missing runs directory (no run has ever happened) exits 0 with an empty listing, not an error.
      - scope: `tools/pipeline.py`
      - scope: `tests/test_status_command.py`
    - [ ] Task 7: Notify when a run pauses or ends
      - AC: A notification is sent exactly once whenever main() finishes with DONE, STOPPED, or any WAITING_FOR_* pause status, naming the run id and status.
      - AC: A machine with no osascript (or not on macOS) runs the pipeline to the same DONE/STOPPED/pause result with no notification attempt and no error.
      - AC: Failure case: osascript exiting non-zero or raising is caught inside the notification call and never changes the run's own DONE/STOPPED outcome or exit code.
      - AC: Failure case: no notification (and no crash) fires for a run still actively RUNNING when the process is interrupted before reaching a pause or end.
      - scope: `tools/pipeline.py`
      - scope: `tests/test_notify.py`
- [ ] Feature: Automatic pipeline start with an opt-out
  - [ ] Story: Let an ordinary build/fix request start the pipeline, with an opt-out
    - AC: tools.pipeline.autostart_opt_out(repo_root) returns True exactly when a `.pipeline-no-autostart` marker exists at repo_root or PIPELINE_AUTOSTART is 0/false, and False otherwise.
    - AC: python3 tools/pipeline.py --check-autostart reports the opt-out state without starting any agent session.
    - AC: pipeline/skills/pipeline/SKILL.md documents that the skill should be used automatically for an ordinary build/fix request and exactly how a project opts out.
    - AC: Failure case: a project with the opt-out marker present is documented as never having the pipeline auto-started by the skill's own instructions.
    - [ ] Task 8: Add an autostart opt-out check and document automatic invocation
      - AC: tools.pipeline.autostart_opt_out(repo_root) returns True exactly when a `.pipeline-no-autostart` file exists at repo_root or the PIPELINE_AUTOSTART env var is '0' or 'false' (case-insensitive), and False otherwise.
      - AC: python3 tools/pipeline.py --check-autostart prints 'on' or 'off' and exits 0, starting no agent session.
      - AC: pipeline/skills/pipeline/SKILL.md documents both that the skill should be used automatically for an ordinary build/fix/feature request and exactly how a project's Manager opts out (the marker file and the env var).
      - AC: Failure case: a project with `.pipeline-no-autostart` present is, per the SKILL.md instructions, never auto-invoked for an ordinary request; the user can still type `/pipeline` explicitly regardless of the opt-out.
      - AC: Failure case: --check-autostart on a read-only project directory still reports the state correctly; it never attempts to create, remove or write the marker file itself.
      - scope: `tools/pipeline.py`
      - scope: `pipeline/skills/pipeline/SKILL.md`
      - scope: `tests/test_autostart.py`
- [ ] Feature: Plugin readiness: document the real blocker honestly
  - [ ] Story: Record the plugin's real blocker instead of claiming false progress
    - AC: The Progress tracker's plugin row and section 8's pending list in docs/04-pipeline-plan.md state plainly that an external axon marketplace repo and edits to tools/workspace_checks.py are required, and that both are outside any pipeline Developer session's current scope in this repo.
    - AC: No heading or sentence in docs/04-pipeline-plan.md sections 1-7, 9 changes; only the Progress tracker row and section 8's pending list change.
    - AC: docs/05-axon-pipeline-plugin-plan.md is not modified.
    - AC: Failure case: the update does not claim any plugin code was written or installed anywhere; it only documents the blocker and the next person-required step.
    - [ ] Task 9: Document why the plugin stays blocked and what a person must do next
      - AC: The Progress tracker row for 'Plugin: install once, use anywhere' in docs/04-pipeline-plan.md explains, in its Status cell or a short note beside it, that it needs a separate axon marketplace repository (doc 05 section 1 decision 3) this workspace has no access to, and that doc 05's own buildable phases 1-2 inside this repo require editing tools/workspace_checks.py, which is permanently excluded from every pipeline task's scope_paths here.
      - AC: Section 8 'Setup & manual steps status' gains one new bullet under 'Still pending' naming the exact person-required next step: create/own the axon marketplace repo, then port the orchestration and check-runner genericization doc 05 sections 3-4 and 10 describe, since no Developer session here may edit tools/workspace_checks.py.
      - AC: No sentence outside the Progress tracker row and section 8's pending list changes in docs/04-pipeline-plan.md.
      - AC: docs/05-axon-pipeline-plugin-plan.md is byte-for-byte unchanged.
      - AC: Failure case: the new wording does not claim any plugin code was written, installed, or made runnable anywhere; it only names the blocker and the next step.
      - scope: `docs/04-pipeline-plan.md`
      - scope: `tests/test_plugin_status_doc.py`
- [ ] Feature: Copilot CLI and VS Code / VS Code Insiders readiness
  - [ ] Story: Make the Copilot path fail clearly, and hand the rest to a person
    - AC: python3 tools/pipeline.py --runtime copilot prints a clear, actionable reason and exits 1 before starting any session when Copilot CLI is missing or unauthenticated.
    - AC: The same command proceeds normally, unchanged, once copilot is on PATH and COPILOT_GITHUB_TOKEN is set; --runtime claude is entirely unaffected.
    - AC: docs/04-pipeline-plan.md's section 8 lists, in order, the exact commands and GUI steps a person must perform for one live Copilot CLI run and one VS Code and one VS Code Insiders check.
    - AC: Progress tracker rows 9 and 10 point at that checklist and do not claim a live run or GUI check has already happened.
    - AC: Failure case: no step instructs committing a token or secret to the repository.
    - [ ] Task 10: Fail fast and clearly when Copilot CLI is not ready
      - AC: python3 tools/pipeline.py --runtime copilot ... prints a clear, actionable reason and exits 1 before starting any session when Copilot CLI is missing from PATH or COPILOT_GITHUB_TOKEN is unset or empty.
      - AC: The same command proceeds normally (unchanged from today) once copilot is on PATH and COPILOT_GITHUB_TOKEN is a non-empty string.
      - AC: --runtime claude is entirely unaffected by this check.
      - AC: Failure case: COPILOT_GITHUB_TOKEN set to an empty or whitespace-only string is treated the same as unset (not 'ready').
      - scope: `tools/pipeline.py`
      - scope: `tests/test_copilot_preflight.py`
    - [ ] Task 11: Write the person-required Copilot CLI and VS Code/Insiders runbook
      - AC: Section 8 'Setup & manual steps status' of docs/04-pipeline-plan.md lists, in order, the exact commands and GUI steps for: logging into Copilot CLI, exporting a usable COPILOT_GITHUB_TOKEN, running one real --runtime copilot task, and checking /pipeline from both VS Code and VS Code Insiders.
      - AC: Progress tracker rows 9 and 10 reference this checklist and do not claim a live run or GUI check has already happened.
      - AC: No step instructs storing a token or secret in a file that gets committed; COPILOT_GITHUB_TOKEN is exported in the shell only.
      - AC: Failure case: the checklist does not silently skip the VS Code Insiders check as 'the same as VS Code' without still listing it as its own explicit step.
      - scope: `docs/04-pipeline-plan.md`
      - scope: `tests/test_copilot_runbook_doc.py`

## Analyzer Verdict
- **Approved:** `True`
- **Note:** Verified against the actual tools/pipeline.py: the described duplicate loop regions (tree ~987-1146, flat ~1238-1416) match the real line ranges and structure, and the listed differences (lite-only model/effort selection, story-level vs per-task Reviewer/Tester gating) are accurate.
- **Note:** Task 1's illustrative `_run_task_attempts(...)` signature (marked 'e.g.') does not list a separate parameter for the Reviewer/Tester's review subject (task-level in flat vs. the broadened `_story_task_plan` in tree); the Developer will need to add one beyond the example signature to keep criteria review-scope unchanged. Not a blocker since the signature is explicitly illustrative and the acceptance criteria (identical call-sequence test, unmodified existing suite) will catch any slip.
- **Note:** Verified tests/test_project_limits.py, tests/test_scope_checkpoint.py and tests/test_plan_tree.py line-by-line against the listed `expected_test_changes`; each cited assertion/simulated stoppage is exactly as described.
- **Note:** Verified docs/05-axon-pipeline-plugin-plan.md's section 3/10 content matches Task 9's blocker claims (tools/workspace_checks.py's PYTEST_CMD/RUFF_BIN named as what must change), and that tests/test_axon_pipeline_plugin_plan_doc.py locks content Task 9 does not touch, so the 'byte-for-byte unchanged' criterion is realistic.
- **Note:** Traced Task 4's auto-rule-proposal trigger against existing FakeRuntimeAdapter-based tests (test_report_miss.py, test_improve.py): since most existing tests configure no `advisor_fn`, the automatic attempt hits `assert res.structured is not None` in `propose_rule`, which Task 4's own try/except swallows, leaving original DONE/STOPPED status, findings and existing assertions intact (no test does strict full-dict equality that new state keys like `rule_auto_checked` would break).
- **Note:** Minor: resolving ISS-0038 in Task 1 does not update the stale 'Open defects: ISS-0038 (...)' line in docs/04-pipeline-plan.md's Progress tracker header; worth a one-line fix but not a blocker under the plan's own scope rules.
- **Note:** Confirmed tools/pipeline.py and tools/runtimes.py are outside tools/workspace_checks.py's PROTECTED_STEMS/EDITABLE_TOP restrictions, so every task's scope_paths are legally editable under the requirement's own repo-change constraints.
