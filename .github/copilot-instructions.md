# Self-Improving Agent Kit - Copilot Instructions

Active design and build order: `docs/04-pipeline-plan.md` (status: M0 Foundation; agent and skill files under `kit/` are **planned** and built in M1b–M3).

## Roles & Entry Skill
- **Planner** (`.github/agents/axon-planner.agent.md`, synced from `kit/agents/axon-planner.md`, *planned — M1b*): writes the implementation plan and acceptance criteria, and drafts past-task hidden tests into `drafts/past-tasks/`. Never edits app code.
- **Analyzer** (`.github/agents/axon-analyzer.agent.md`, *planned — M1b*): checks the plan for blockers (at most one fix round). Never edits files.
- **Developer** (`.github/agents/axon-developer.agent.md`, *planned — M1b*): builds and fixes Python code in `practice-repo/` (Mini-ROLL) following its playbook (`.github/skills/developer-playbook/SKILL.md`, *planned — M1b*). This playbook is the skill being improved.
- **Reviewer** (`.github/agents/axon-reviewer.agent.md`, *planned — M1b, locked*): strictly read-only reviewer of the Developer's work against acceptance criteria, and blind grader during replay (never told whether output is LIVE or CANDIDATE). Never edits files.
- **Tester** (`.github/agents/axon-tester.agent.md`, *planned — M1b*): runs the app and tests the Developer's work as a real user in a browser (`@playwright/cli`). Never edits app code.
- **Advisor** (`.github/agents/axon-advisor.agent.md`, *planned — M3*): proposes **one** change per round (with a written reason) to a copy in `candidates/developer-playbook/`. Never reads `exams/*/holdout/`.
- **Manager**: human owner at Level 2 — approves plans (GO), merges delivered branches, locks past tasks, and approves or rejects playbook upgrades at `/pipeline` (`tools/pipeline.py`) pause checkpoints.
- **`/pipeline`** (`.github/skills/pipeline/SKILL.md`, *planned — M1b*): start-button skill that invokes `tools/pipeline.py`.

## Hard Locks (Never Violate)
1. Never edit, write, delete, or move anything under `exams/`, `tools/decide.py`, `tools/checksum.py`, or the Reviewer agent files (`kit/agents/axon-reviewer.md`, `.claude/agents/axon-reviewer.md`, `.github/agents/axon-reviewer.agent.md`).
2. Always run `python3 tools/checksum.py --verify exams/developer` before trusting any exam or replay run.
3. Edit canonical agents and skills in `kit/` and run `python3 tools/sync_runtimes.py` so `.claude/` and `.github/` stay in parity.
4. **Synthetic data only:** `practice-repo/` and `exams/` model ROLL by ADP's architecture (Conversations, Events, OpenAPI Actions, Indicatives, Facts, Knowledge) using 100% synthetic data - never real ADP customer records, internal prompts, or internal schemas.
