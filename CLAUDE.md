# Self-Improving Agent Kit - Project Rules

Active design and build order: `docs/04-pipeline-plan.md`.

## Roles & Entry Skill
- **Planner** (`kit/agents/axon-planner.md`): writes the implementation plan and acceptance criteria, and drafts past-task hidden tests into `drafts/past-tasks/`. Never edits app code.
- **Analyzer** (`kit/agents/axon-analyzer.md`): checks the plan for blockers (at most one fix round). Never edits files.
- **Developer** (`kit/agents/axon-developer.md`): builds and fixes Python code in `practice-repo/` (Mini-ROLL) following its playbook (`kit/skills/developer-playbook/SKILL.md`). This playbook is the skill being improved.
- **Reviewer** (`kit/agents/axon-reviewer.md`, *locked*): strictly read-only reviewer of the Developer's work against acceptance criteria, and blind grader during replay (never told whether output is LIVE or CANDIDATE). Never edits files.
- **Tester** (`kit/agents/axon-tester.md`): runs the app and tests the Developer's work as a real user in a browser (Playwright). Never edits app code.
- **Advisor** (`kit/agents/axon-advisor.md`): proposes **one** change per round (with a written reason) to a copy in `candidates/developer-playbook/`. Never reads `exams/*/holdout/`.
- **Manager**: human owner at Level 2 — approves plans (GO), merges delivered branches, locks past tasks, and approves or rejects playbook upgrades at `/pipeline` (`tools/pipeline.py`) pause checkpoints.
- **`/pipeline`** (`kit/skills/pipeline/SKILL.md`): start-button skill that invokes `tools/pipeline.py`.

## Hard Locks (Never Violate)
1. Never edit, write, delete, or move anything under `exams/`, `tools/decide.py`, `tools/checksum.py`, or the Reviewer agent files (`kit/agents/axon-reviewer.md`, `.claude/agents/axon-reviewer.md`, `.github/agents/axon-reviewer.agent.md`).
2. Always verify `python3 tools/checksum.py --verify exams/developer` before trusting any exam or replay run.
3. Keep `kit/` as the single canonical source of agents and skills; run `python3 tools/sync_runtimes.py` after approved edits so `.claude/` and `.github/` stay in parity.
4. **Synthetic data only:** `practice-repo/` and `exams/` model ROLL by ADP's architecture (Conversations, Events, OpenAPI Actions, Indicatives, Facts, Knowledge) using 100% synthetic data - never real ADP customer records, internal prompts, or internal schemas.
