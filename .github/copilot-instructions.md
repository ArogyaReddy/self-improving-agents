# Self-Improving Agent Pipeline - Copilot Instructions

Active design and build order: `docs/04-pipeline-plan.md`.

## Roles & Entry Skill
- **Planner** (`.github/agents/pipeline-planner.agent.md`, synced from `pipeline/agents/pipeline-planner.md`): writes the implementation plan and acceptance criteria, and drafts past-task hidden tests into `drafts/past-tasks/`. Never edits app code.
- **Analyzer** (`.github/agents/pipeline-analyzer.agent.md`): checks the plan for blockers (at most one fix round). Never edits files.
- **Developer** (`.github/agents/pipeline-developer.agent.md`): builds and fixes Python code in `practice-repo/` (Mini-ROLL) following its playbook (`.github/skills/developer-playbook/SKILL.md`). This playbook is the skill being improved.
- **Reviewer** (`.github/agents/pipeline-reviewer.agent.md`, *locked*): strictly read-only reviewer of the Developer's work against acceptance criteria, and blind grader during replay (never told whether output is LIVE or CANDIDATE). Never edits files.
- **Tester** (`.github/agents/pipeline-tester.agent.md`): runs the app and tests the Developer's work as a real user in a browser (Playwright). Never edits app code.
- **Advisor** (`.github/agents/pipeline-advisor.agent.md`): proposes **one** change per round (with a written reason) to a copy in `candidates/developer-playbook/`. Never reads `pipeline-checks/*/holdout/`.
- **Manager**: human owner at Level 2 — approves plans (GO), merges delivered branches, locks past tasks, and approves or rejects playbook upgrades at `/pipeline` (`tools/pipeline.py`) pause checkpoints.
- **`/pipeline`** (`.github/skills/pipeline/SKILL.md`): start-button skill that invokes `tools/pipeline.py`.

## Hard Locks (Never Violate)
1. Never edit, write, delete, or move anything under `pipeline-checks/`, `tools/decide.py`, `tools/checksum.py`, or the Reviewer agent files (`pipeline/agents/pipeline-reviewer.md`, `.claude/agents/pipeline-reviewer.md`, `.github/agents/pipeline-reviewer.agent.md`).
2. Always run `python3 tools/checksum.py --verify pipeline-checks/developer` before trusting any check or replay run.
3. Edit canonical agents and skills in `pipeline/` and run `python3 tools/sync_runtimes.py` so `.claude/` and `.github/` stay in parity.
4. **Synthetic data only:** `practice-repo/` and `pipeline-checks/` model ROLL by ADP's architecture (Conversations, Events, OpenAPI Actions, Indicatives, Facts, Knowledge) using 100% synthetic data - never real ADP customer records, internal prompts, or internal schemas.
