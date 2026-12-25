# Task Plan: Report a miss, let the Advisor propose a role rule, Manager approves

**Goal:** Implement 'Run B - learn from every miss' from section 3.6 of docs/04-pipeline-plan.md. (1) `python3 tools/pipeline.py --report-miss <run-id> --kind <issue kind> --goal "<what was missed>"` (with --project PATH for a project run) appends a finding {kind, message, location: 'manager-report', source: 'manager'} to that run's state.json and findings.json, then runs the Advisor once. (2) The Advisor works in a throwaway folder holding only the miss, the run's task.json and the rejected-rules log, and returns JSON {summary, rationale, role, rule}, where role is one of planner, analyzer, developer, tester and rule is one short generalizable line. Use a new schema and validator for this; keep the existing developer-playbook improvement loop unchanged. The Advisor agent file gets a short section for this second job. (3) The run pauses at WAITING_FOR_APPROVAL with the proposal saved in its state. `--continue <run-id> --yes` appends the rule to pipeline/rules/<role>.md of this repo and prints that it needs committing; `--no` appends it to pipeline-rejected-changes/rules.md. In both cases the run goes back to the status it had before the report. (4) Both ClaudeAdapter and CopilotAdapter add pipeline/rules/<role>.md, when it exists, to that role's system prompt, for every target. Put the new logic in a new module under tools/.
**UI Check Required:** `False`

## Acceptance Criteria
- Reporting a miss on a DONE or STOPPED run of target practice, repo or project records the finding and pauses at WAITING_FOR_APPROVAL with role, rule, summary and rationale
- --continue --yes writes the rule to pipeline/rules/<role>.md and a later session of that role receives it in its system prompt; other roles do not
- --continue --no leaves pipeline/rules unchanged, records the rule in pipeline-rejected-changes/rules.md, and the next Advisor session is given that log
- An existing developer-playbook WAITING_FOR_APPROVAL round still behaves as before
- Failure case: an unknown run id, an invalid --kind, or an empty --goal stops with a clear message before any agent call
- Failure case: a run that is RUNNING or waiting at a checkpoint refuses a miss report and keeps its status
- Failure case: an Advisor reply naming the reviewer or another unknown role, a multi-line rule, or a rule longer than 300 characters is rejected, nothing is written under pipeline/rules, and the finding stays recorded
- Failure case: the same rule approved twice is written once
- Every existing test passes and ruff check . is clean, with new direct tests using FakeRuntimeAdapter

## Allowed Scope Paths
- `tools/pipeline.py`
- `tools/learn.py`
- `tools/runtimes.py`
- `tools/schemas.py`
- `tools/progress.py`
- `pipeline/agents/pipeline-advisor.md`
- `.claude/agents/pipeline-advisor.md`
- `.github/agents/pipeline-advisor.agent.md`
- `pipeline/skills/pipeline/SKILL.md`
- `.claude/skills/pipeline/SKILL.md`
- `.github/skills/pipeline/SKILL.md`
- `README.md`
- `docs/04-pipeline-plan.md`
- `tests/test_learn.py`

## Expected Existing Test Changes
- *(none)*

## Assumptions
- *(none)*

## Implementation Steps
1. Add the schema and validator in tools/schemas.py.
2. Add tools/learn.py: record the miss, run the Advisor, apply or reject the rule.
3. Wire --report-miss, --kind and the new checkpoint into tools/pipeline.py, without changing the playbook loop.
4. Load pipeline/rules/<role>.md in both adapters in tools/runtimes.py.
5. Update the Advisor agent file, the pipeline skill and README, and write tests/test_learn.py.
