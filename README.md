# Self-Improving Agent Pipeline

A multi-agent software delivery and self-improvement pipeline across **Claude Code** and **GitHub Copilot** (CLI, VS Code, and VS Code Insiders), where the Developer's playbook (`SKILL.md`) improves measurably over time on fixed models using blind A/B replay.

- **Current Plan (Source of Truth):** [`docs/04-pipeline-plan.md`](docs/04-pipeline-plan.md) ([HTML](docs/html/04-pipeline-plan.html))
- **Review Log:** [`docs/04-review-log.md`](docs/04-review-log.md) ([HTML](docs/html/04-review-log.html))
- **Earlier Background & Superseded Docs:** [`01`](docs/01-self-improving-agents-analysis.md), [`02`](docs/02-how-each-role-knows-what-to-do.md), [`03 (superseded)`](docs/03-plan-self-improving-agent-kit.md)

## Roles

| Role | Canonical File (`kit/`) | Purpose |
|---|---|---|
| **Planner** | `kit/agents/axon-planner.md` *(planned — M1b)* | Writes task plan, acceptance criteria, and drafted past-task hidden tests |
| **Analyzer** | `kit/agents/axon-analyzer.md` *(planned — M1b)* | Checks the plan for blockers before GO |
| **Developer** | `kit/agents/axon-developer.md` + `kit/skills/developer-playbook/SKILL.md` *(planned — M1b)* | Implements and fixes code in `practice-repo/`; its playbook is the skill improved over time |
| **Reviewer** | `kit/agents/axon-reviewer.md` *(planned — M1b, locked)* | Read-only acceptance reviewer and blind replay grader |
| **Tester** | `kit/agents/axon-tester.md` *(planned — M1b)* | Browser acceptance tester via `@playwright/cli` |
| **Advisor** | `kit/agents/axon-advisor.md` *(planned — M3)* | Proposes one targeted edit to a candidate copy of `developer-playbook/SKILL.md` |
| **Manager** | Human operator | Approves plans (GO), merges task branches, locks exams, approves/rejects playbook upgrades |
| **`/pipeline`** | `kit/skills/pipeline/SKILL.md` *(planned — M1b)* | Entry command that starts or continues `tools/pipeline.py` |

## Repository Layout

- `kit/` — single canonical source for `agents/` and `skills/` (synced to `.claude/` and `.github/` by `tools/sync_runtimes.py`)
- `practice-repo/` — synthetic Python target app (**Mini-ROLL**, built in M1b; 100% synthetic data)
- `exams/developer/` — locked past-task benchmark (`cases/`, `holdout/`, `CHECKSUMS` verified by `tools/checksum.py`)
- `results/developer/` — per-run state, diffs, findings, playbook hashes, CLI versions, and token/credit metrics
- `rejected/` — history of rejected Advisor playbook proposals
- `tools/` — zero-token Python and Node utilities (`checksum.py`, `sync_runtimes.py`, `md2html.mjs`, and in M1b/M2 `pipeline.py` and `replay.py`)
- `tests/` — automated unit tests for pipeline tools and hooks

## Core Commands

```bash
# Verify locked exam checksums
python3 tools/checksum.py --verify exams/developer

# Check or sync kit/ into .claude/ and .github/
python3 tools/sync_runtimes.py --check
python3 tools/sync_runtimes.py

# Run tool unit tests
pytest

# Rebuild HTML documentation
node tools/md2html.mjs docs/*.md
```
