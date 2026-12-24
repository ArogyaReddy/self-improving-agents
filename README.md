# Self-Improving Agent Pipeline

A multi-agent software delivery and self-improvement pipeline across **Claude Code** and **GitHub Copilot** (CLI, VS Code, and VS Code Insiders), where the Developer's playbook (`SKILL.md`) improves measurably over time on fixed models using blind A/B replay.

- **Current Plan (Source of Truth):** [`docs/04-pipeline-plan.md`](docs/04-pipeline-plan.md) ([HTML](docs/html/04-pipeline-plan.html))
- **Review & Execution Log:** [`docs/04-review-log.md`](docs/04-review-log.md) ([HTML](docs/html/04-review-log.html))
- **Earlier Background & Superseded Docs:** [`01`](docs/01-self-improving-agents-analysis.md), [`02`](docs/02-how-each-role-knows-what-to-do.md), [`03 (superseded)`](docs/03-plan-self-improving-agent-kit.md)

## Roles & Entry Skill

| Role | Canonical File (`kit/`) | Purpose |
|---|---|---|
| **Planner** | `kit/agents/axon-planner.md` | Writes task plan, acceptance criteria, and drafted past-task hidden tests |
| **Analyzer** | `kit/agents/axon-analyzer.md` | Checks the plan for blockers before Manager GO |
| **Developer** | `kit/agents/axon-developer.md` + `kit/skills/developer-playbook/SKILL.md` | Implements and fixes code in `practice-repo/`; its playbook is the skill improved over time |
| **Reviewer** | `kit/agents/axon-reviewer.md` *(locked)* | Strictly read-only acceptance reviewer and blind replay grader |
| **Tester** | `kit/agents/axon-tester.md` | Browser & HTTP acceptance tester via headless Chrome Playwright (`--no-sandbox`) |
| **Advisor** | `kit/agents/axon-advisor.md` | Proposes one generalizable edit to a candidate copy of `developer-playbook/SKILL.md` |
| **Manager** | Human operator | Approves plans (GO), merges task branches, locks exams, approves/rejects playbook upgrades |
| **`/pipeline`** | `kit/skills/pipeline/SKILL.md` | Entry command that starts or continues `tools/pipeline.py` |

## Repository Layout

- `kit/` — single canonical source for `agents/` and `skills/` (synced to `.claude/` and `.github/` with per-runtime frontmatter by `tools/sync_runtimes.py`)
- `practice-repo/` — synthetic Python target app (**Mini-ROLL**, 100% synthetic data)
- `exams/developer/` — locked 20-task benchmark (`14` train in `cases/`, `6` unseen in `holdout/`, `10` Reviewer/Tester examples in `calibration/`, `120` files locked in `CHECKSUMS`)
- `results/developer/` — per-run state, diffs, findings, calibration, baseline, noise-check, and M3 rehearsal reports
- `rejected/developer.md` — history of rejected Advisor playbook proposals
- `tools/` — zero-token Python & Node scripts (`pipeline.py`, `replay.py`, `improve.py`, `runtimes.py`, `sandbox_profile.py`, `workspace_checks.py`, `schemas.py`, `sync_runtimes.py`, `checksum.py`, `md2html.mjs`)
- `tests/` — 29 unit and sandbox-integration tests covering every script and hook

## Core Commands

```bash
# Use the external Python 3.12 environment (installed outside the repo so sandbox-exec allows it)
PY=~/.axon/envs/self-improving-agents/bin/python

# 1. Start a planned task (pauses at WAITING_FOR_GO) and resume after reviewing plan.md
$PY tools/pipeline.py --goal "Add a read-only payroll summary endpoint"
$PY tools/pipeline.py --continue <run-id> --yes

# 2. Run a --quick fix from a task JSON spec (or select --runtime copilot)
$PY tools/pipeline.py --quick --task path/to/task.json

# 3. Verify exam locks, answer isolation, calibration, baseline, or candidate comparison
$PY tools/checksum.py --verify exams/developer
$PY tools/replay.py --validate-exams
$PY tools/replay.py --prove-isolation
$PY tools/replay.py --runtime claude --calibrate
$PY tools/replay.py --runtime claude --baseline --runs 1
$PY tools/replay.py --runtime claude --compare candidates/developer-playbook/<round>/SKILL.md --runs 3

# 4. Check 3-task issue trigger status or run Advisor rehearsal
$PY tools/improve.py --status

# 5. Lint, test, sync runtimes, and rebuild HTML docs
$PY tools/sync_runtimes.py --check
~/.axon/envs/self-improving-agents/bin/ruff check tools tests practice-repo
~/.axon/envs/self-improving-agents/bin/pytest
node tools/md2html.mjs docs/*.md
```
