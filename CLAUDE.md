# Self-Improving Agent Pipeline - Project Rules

Active design and build order: `docs/04-pipeline-plan.md`.

## Roles & Entry Skill
- **Planner** (`pipeline/agents/pipeline-planner.md`): writes the implementation plan and acceptance criteria, and drafts past-task hidden tests into `drafts/past-tasks/`. Never edits app code.
- **Analyzer** (`pipeline/agents/pipeline-analyzer.md`): checks the plan for blockers (at most one fix round). Never edits files.
- **Developer** (`pipeline/agents/pipeline-developer.md`): builds and fixes Python code in `practice-repo/` (Mini-ROLL) following its playbook (`pipeline/skills/developer-playbook/SKILL.md`). This playbook is the skill being improved.
- **Reviewer** (`pipeline/agents/pipeline-reviewer.md`, *locked*): strictly read-only reviewer of the Developer's work against acceptance criteria, and blind grader during replay (never told whether output is LIVE or CANDIDATE). Never edits files.
- **Tester** (`pipeline/agents/pipeline-tester.md`): runs the app and tests the Developer's work as a real user in a browser (Playwright). Never edits app code.
- **Advisor** (`pipeline/agents/pipeline-advisor.md`): proposes **one** change per round (with a written reason) to a copy in `candidates/developer-playbook/`. Never reads `pipeline-checks/*/holdout/`.
- **Manager**: human owner at Level 2 — approves plans (GO), merges delivered branches, locks past tasks, and approves or rejects playbook upgrades at `/pipeline` (`tools/pipeline.py`) pause checkpoints.
- **`/pipeline`** (`pipeline/skills/pipeline/SKILL.md`): start-button skill that invokes `tools/pipeline.py`.

## Hard Locks (Never Violate)
1. Never edit, write, delete, or move anything under `pipeline-checks/`, `tools/decide.py`, `tools/checksum.py`, or the Reviewer agent files (`pipeline/agents/pipeline-reviewer.md`, `.claude/agents/pipeline-reviewer.md`, `.github/agents/pipeline-reviewer.agent.md`).
2. Always verify `python3 tools/checksum.py --verify pipeline-checks/developer` before trusting any check or replay run.
3. Keep `pipeline/` as the single canonical source of agents and skills; run `python3 tools/sync_runtimes.py` after approved edits so `.claude/` and `.github/` stay in parity.
4. **Synthetic data only:** `practice-repo/` and `pipeline-checks/` model ROLL by ADP's architecture (Conversations, Events, OpenAPI Actions, Indicatives, Facts, Knowledge) using 100% synthetic data - never real ADP customer records, internal prompts, or internal schemas.
