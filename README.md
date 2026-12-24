# Self-Improving Agent Pipeline

A multi-agent software delivery and self-improvement pipeline across **Claude Code** and **GitHub Copilot** (CLI, VS Code, and VS Code Insiders), where the Developer's playbook (`SKILL.md`) improves measurably over time on fixed models using blind A/B replay.

- **Start here:** [`docs/README.md`](docs/README.md), what each document is and the reading order
- **Current Plan (Source of Truth):** [`docs/04-pipeline-plan.md`](docs/04-pipeline-plan.md) ([HTML](docs/html/04-pipeline-plan.html))
- **Review & Execution Log:** [`docs/04-review-log.md`](docs/04-review-log.md) ([HTML](docs/html/04-review-log.html))
- **Earlier Background & Superseded Docs:** [`01`](docs/01-self-improving-agents-analysis.md), [`02`](docs/02-how-each-role-knows-what-to-do.md), [`03 (superseded)`](docs/03-plan-self-improving-agent-kit.md)

## Roles & Entry Skill

| Role | Canonical File (`pipeline/`) | Purpose |
|---|---|---|
| **Planner** | `pipeline/agents/pipeline-planner.md` | Writes task plan, acceptance criteria, and drafted past-task hidden tests |
| **Analyzer** | `pipeline/agents/pipeline-analyzer.md` | Checks the plan for blockers before Manager GO |
| **Developer** | `pipeline/agents/pipeline-developer.md` + `pipeline/skills/developer-playbook/SKILL.md` | Implements and fixes code in `practice-repo/`; its playbook is the skill improved over time |
| **Reviewer** | `pipeline/agents/pipeline-reviewer.md` *(locked)* | Strictly read-only acceptance reviewer and blind replay grader |
| **Tester** | `pipeline/agents/pipeline-tester.md` | Browser & HTTP acceptance tester via headless Chrome Playwright (`--no-sandbox`) |
| **Advisor** | `pipeline/agents/pipeline-advisor.md` | Proposes one generalizable edit to a candidate copy of `developer-playbook/SKILL.md` |
| **Manager** | Human operator | Approves plans (GO), merges task branches, locks checks, approves/rejects playbook upgrades |
| **`/pipeline`** | `pipeline/skills/pipeline/SKILL.md` | Entry command that starts or continues `tools/pipeline.py` |

## Repository Layout

- `pipeline/` — single canonical source for `agents/` and `skills/` (synced to `.claude/` and `.github/` with per-runtime frontmatter by `tools/sync_runtimes.py`)
- `practice-repo/` — synthetic Python target app (**Mini-ROLL**, 100% synthetic data)
- `pipeline-checks/developer/` — locked 20-task benchmark (`14` train in `cases/`, `6` unseen in `holdout/`, `10` Reviewer/Tester examples in `calibration/`, `120` files locked in `CHECKSUMS`)
- `pipeline-runs/developer/` — per-run state, diffs, findings, calibration, baseline, noise-check, and M3 rehearsal reports
- `pipeline-rejected-changes/developer.md` — history of rejected Advisor playbook proposals
- `tools/` — zero-token Python & Node scripts (`pipeline.py`, `replay.py`, `improve.py`, `runtimes.py`, `sandbox_profile.py`, `egress_proxy.py`, `prompts.py`, `interpreter.py`, `workspace_checks.py`, `schemas.py`, `sync_runtimes.py`, `checksum.py`, `review_doc.py`, `md2html.mjs`)
- `tests/` — unit and sandbox-integration tests for the scripts, the hook and the chat page layout

## Core Commands

```bash
# Use the external Python 3.12 environment (installed outside the repo so sandbox-exec allows it)
PY=~/.axon/envs/self-improving-agents/bin/python

# 1. Lite run (default, cheapest, no GO)
$PY tools/pipeline.py --goal "Add a read-only payroll summary endpoint"
# Change the pipeline itself instead of Mini-ROLL: add --target repo
# Planned run: pauses at WAITING_FOR_GO, resume after reviewing plan.md
$PY tools/pipeline.py --full --goal "Add a read-only payroll summary endpoint"
$PY tools/pipeline.py --continue <run-id> --yes

# 2. Run a --quick fix from a task JSON spec (or select --runtime copilot)
$PY tools/pipeline.py --quick --task path/to/task.json

# 3. Verify check locks, answer isolation, calibration, baseline, or candidate comparison
$PY tools/checksum.py --verify pipeline-checks/developer
$PY tools/replay.py --validate-checks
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
