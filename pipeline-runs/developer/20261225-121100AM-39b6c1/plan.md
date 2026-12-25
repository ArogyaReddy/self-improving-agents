# Task Plan: Report a miss and approve or reject the proposed rule

**Goal:** Second half of 'Run B' in section 3.6 of docs/04-pipeline-plan.md. tools/learn.py already has propose_rule, approve_rule and reject_rule: use them, do not rewrite them. In tools/pipeline.py add `--report-miss <run-id> --kind <issue kind> --goal "<what was missed>"` (with --project PATH the run is found under that project's runs folder). It appends a finding {kind, message, location: 'manager-report', source: 'manager'} to the run's state.json and findings.json, calls propose_rule with this repo (ROOT) as repo_root, saves the proposal and the previous status in the state, and pauses at WAITING_FOR_APPROVAL. `--continue <run-id> --yes` calls approve_rule and prints that pipeline/rules must be committed; `--no` calls reject_rule; both restore the previous status. A pending rule proposal must be told apart from the existing developer-playbook WAITING_FOR_APPROVAL round, which stays unchanged. Update pipeline/skills/pipeline/SKILL.md, the README and section 3.6 of the doc with the command. Be economical: tools/pipeline.py is large, read only the parts you need.
**UI Check Required:** `False`

## Acceptance Criteria
- Reporting a miss on a DONE or STOPPED run of target practice, repo or project records the finding and pauses at WAITING_FOR_APPROVAL with role, rule, summary and rationale printed
- --continue --yes writes the rule and restores the run's earlier status; --continue --no logs it and writes no rule
- An existing developer-playbook approval round behaves as before
- Failure case: an unknown run id, an invalid --kind or an empty --goal stops with a clear message before any agent call
- Failure case: a run that is RUNNING or at a checkpoint refuses a miss report and keeps its status
- Failure case: if the Advisor fails or returns an invalid rule, the finding stays recorded and the run keeps its status
- All tests and ruff pass, with direct tests in tests/test_report_miss.py using FakeRuntimeAdapter

## Allowed Scope Paths
- `tools/pipeline.py`
- `tools/learn.py`
- `pipeline/skills/pipeline/SKILL.md`
- `README.md`
- `docs/04-pipeline-plan.md`
- `tests/test_report_miss.py`

## Expected Existing Test Changes
- *(none)*

## Assumptions
- *(none)*

## Implementation Steps
1. Add report_miss and the rule checkpoint in tools/pipeline.py.
2. Add the CLI flags and output.
3. Write tests/test_report_miss.py and update the docs.
