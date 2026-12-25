# Task Plan: Role rules and the Advisor's rule proposal

**Goal:** First half of 'Run B' in section 3.6 of docs/04-pipeline-plan.md. Add a new small module tools/learn.py and keep the change small. (1) A schema and validator in tools/schemas.py for a rule proposal {summary, rationale, role, rule}: role is one of planner, analyzer, developer, tester; rule is one line of at most 300 characters. (2) tools/learn.py: propose_rule(repo_root, adapter, miss: str, task_plan: dict) runs the advisor role once through tools.progress.run_agent in a throwaway folder that holds only the miss, the task and pipeline-rejected-changes/rules.md, and returns the validated proposal; approve_rule(repo_root, role, rule) appends the line to pipeline/rules/<role>.md once; reject_rule(repo_root, role, rule) records it in pipeline-rejected-changes/rules.md. (3) ClaudeAdapter and CopilotAdapter in tools/runtimes.py add pipeline/rules/<role>.md, when it exists, to that role's system prompt. Add a short section to pipeline/agents/pipeline-advisor.md for this job. Do not touch tools/pipeline.py or tools/improve.py. Be economical: read only what you need.
**UI Check Required:** `False`

## Acceptance Criteria
- propose_rule returns the validated proposal and its workspace holds only the three inputs
- an approved rule appears in that role's system prompt and not in other roles'
- a rejected rule is logged and the next proposal's workspace contains the log
- Failure case: role reviewer or unknown, a multi-line rule, or a rule over 300 characters is rejected and nothing is written
- Failure case: approving the same rule twice writes it once
- All tests and ruff pass, with direct tests in tests/test_learn.py using FakeRuntimeAdapter

## Allowed Scope Paths
- `tools/learn.py`
- `tools/schemas.py`
- `tools/runtimes.py`
- `pipeline/agents/pipeline-advisor.md`
- `.claude/agents/pipeline-advisor.md`
- `.github/agents/pipeline-advisor.agent.md`
- `tests/test_learn.py`

## Expected Existing Test Changes
- *(none)*

## Assumptions
- *(none)*

## Implementation Steps
1. Add the schema and validator.
2. Add tools/learn.py.
3. Load rules in the adapters and write the tests.
