# Plan: Self-Improving QA Agent Kit (ROLL Multi-Turn Agentic Testing)

> [!WARNING]
> **SUPERSEDED (history):** Do not build from this document. It proposed a QA testing agent; the built pipeline improves a Developer playbook instead. It has been replaced by [04-pipeline-plan.md](04-pipeline-plan.md) (and its review history in [04-review-log.md](04-review-log.md)).

> **Status:** SUPERSEDED by `docs/04-pipeline-plan.md` · **Owner:** You (**Manager**) · **Workspace:** `/Users/arog/02-ai/self-improving-agents`
> **Stack:** Python 3 (`pytest` + Playwright CLI) · **Runtimes:** Claude Code / Claude Code CLI + VS Code & VS Code Insiders Copilot
> **Constraint:** Every skill, agent, and harness script here is **new** and uses **strictly synthetic data** modeled on ROLL by ADP's architecture (never real ADP customer data, prompts, or internal schemas).

---

## 1. Goal

Build a self-improving QA kit in which a **QA Engineer** agent's testing playbook gets measurably better at testing multi-turn, event-driven LLM applications modeled on **ROLL by ADP** (Conversations, async Events, OpenAPI Actions, Indicatives, Facts, and Knowledge):

- **QA Engineer** writes and runs multi-turn `pytest` + Playwright CLI tests against a local **Mini-ROLL** sandbox by following its playbook (`SKILL.md`).
- **Evaluator** grades the QA Engineer's output blind, against locked answer keys (seeded bugs + clean flows).
- **Coach** inspects failed train runs and proposes **one** change at a time to a **copy** of the playbook.
- **Gatekeeper** (you at Levels 1–2, or locked `tools/decide.py` at Level 3) approves or rejects based on before/after scores.

**End goal:** a versioned QA playbook with a locked exam and scorecard. Every change earns its way in with measured improvement, full history lives in git, and every real bug that escapes becomes a new locked exam case.

---

## 2. Definition of done (for the whole kit)

| # | Check | How we verify |
|---|---|---|
| D1 | A LIVE scorecard exists for the QA Engineer playbook on 20 locked Mini-ROLL cases (14 train + 6 hold-out) | File in `results/qa-engineer/` with `pass^3` per case |
| D2 | The Evaluator cannot edit anything | Read-only tools only (`Read, Grep, Glob`); a test prompt asking it to edit fails |
| D3 | The exam cannot be altered by any agent (Claude Code or Copilot) | `.claude/settings.json` deny rules + `PreToolUse` Bash guard hook + `tools/checksum.py` verification before every run |
| D4 | Cross-runtime parity | `tools/sync_runtimes.py` keeps `.claude/` (Claude Code) and `.github/` (VS Code & Insiders Copilot) synced from canonical `kit/` |
| D5 | At least 3 Coach rounds completed at Level 2, each approved or rejected by you, with `rejected/qa-engineer.md` updated | Git log + `rejected/qa-engineer.md` |
| D6 | At least 1 approved change raised the train score with 0 regressions and an unchanged/higher hold-out score | Scorecard comparison (`tools/compare.py`) |
| D7 | Rollback works | `git revert` of the last approval restores the previous score |
| D8 | Docs readable as HTML at zero token cost | `node tools/md2html.mjs docs/*.md` |

---

## 3. Architecture (Two Loops + Tiered QA Grading)

```mermaid
flowchart LR
  subgraph EXAM["exams/qa-engineer (LOCKED, human-owned)"]
    C["cases/ 14 train<br/>(seeded bugs + clean flows)"]
    H["holdout/ 6"]
    K["CHECKSUMS"]
  end
  PB["kit/skills/qa-engineer-playbook<br/>LIVE SKILL.md"] --> QA["agent: qa-engineer<br/>fresh per case, per run"]
  C --> QA
  H --> QA
  QA --> OUT["pytest + Playwright CLI tests<br/>+ execution transcript"]
  OUT --> T1["Tier 1: tools/grade.py<br/>pytest trajectory, Action/Event/Fact checks"]
  T1 -->|passes Tier 1| T2["Tier 2: Playwright CLI<br/>headless browser E2E on UI cases"]
  T2 --> EV["agent: evaluator<br/>read-only rubric check"]
  T1 --> SC["tools/score.py<br/>scorecard pass^3"]
  EV --> SC
  SC --> CO["agent: coach<br/>1 change to candidates/ copy"]
  CO --> RUN2["run-exam on candidate"]
  RUN2 --> CMP["tools/compare.py"]
  CMP --> GK{"Gatekeeper<br/>you (L2) or decide.py (L3)"}
  GK -->|approve| GIT["git commit: candidate becomes LIVE"]
  GK -->|reject| RJ["rejected/qa-engineer.md"]
```

**Tiered QA grading rule (fast & cost-controlled):**
1. **Tier 1 (fast, deterministic):** Headless Python `pytest` checks conversation trajectories, OpenAPI Action payloads, async Event handling, and Indicative/Fact/Knowledge state. Kills ~80% of bad candidates in seconds.
2. **Tier 2 (real browser):** **Playwright CLI** runs headless browser E2E tests against the local Mini-ROLL chat UI only for UI cases that pass Tier 1.
3. **Tier 3 (computer-use / desktop-use):** Reserved for targeted visual/OS-level checks without DOM hooks (or inner-loop verification), never 60× per Coach round.
4. **LLM Evaluator:** Only grades qualitative rubric items that code cannot check (e.g., assertion quality, avoiding brittle phrasing checks).

**Token-saving design rule:** Everything deterministic is Python code (`grade.py`, `score.py`, `compare.py`, `decide.py`, `checksum.py`, `sync_runtimes.py`). Agents are used only where judgement is required.

---

## 4. Components (All New, Dual-Runtime)

Canonical definitions live in `kit/` and are synced to both `.claude/` (Claude Code / CLI) and `.github/` (VS Code & VS Code Insiders Copilot) via `python3 tools/sync_runtimes.py`.

### 4.1 Agents (`kit/agents/` → `.claude/agents/` & `.github/agents/`)

| File | Role | Tools | Reads | Writes |
|---|---|---|---|---|
| `qa-engineer.md` | **QA Engineer**: writes & runs `pytest` + Playwright CLI tests for one Mini-ROLL exam case in an isolated worktree, following the given playbook path | Read, Grep, Glob, Edit, Write, Bash | Playbook, case `requirement.md`, Mini-ROLL snapshot | Only inside its case worktree |
| `evaluator.md` | **Evaluator**: blind PASS/FAIL + one-line reason per rubric item. Never told which playbook version ran | Read, Grep, Glob | Test diff, grade output, case `rubric.md` | Nothing (strictly read-only) |
| `coach.md` | **Coach**: finds the single failure pattern costing the most train cases and makes **one** change (with a written reason) to the candidate copy | Read, Grep, Glob, Edit, Write | LIVE scorecard, failed train transcripts, `rejected/` | Only `candidates/qa-engineer-playbook/` |

The **Gatekeeper** is **not** an LLM agent: at Levels 1–2 it is **you**, and at Level 3 it is `tools/decide.py` (locked).

### 4.2 Skills (`kit/skills/` → `.claude/skills/` & `.github/skills/`)

| Skill | Purpose | Invoked by |
|---|---|---|
| `qa-engineer-playbook/` | **The skill being self-improved.** How to test multi-turn agentic apps: trajectory assertions, OpenAPI Actions, async Events, Indicatives/Facts/Knowledge verification, Playwright CLI selectors & traces, zero brittle wording checks | QA Engineer agent |
| `build-playbook/` | Interview you once and generate playbook v1 | You, once |
| `run-exam/` | Verify `CHECKSUMS`, run each case × 3 in fresh worktrees, run Tier 1 (`grade.py`) + Tier 2 (Playwright CLI) + Evaluator rubric, output scorecard via `score.py` | You, Coach |
| `coach-round/` | Run one Coach round: inspect scorecard → 1 change to candidate → `run-exam` → `compare.py` → present summary → wait for Gatekeeper approve/reject → commit or log to `rejected/` | You (L2), `/goal` (L3) |
| `add-case/` | Turn a real escaped bug or git commit into a synthetic exam case draft for your manual review before locking | You |
| `note-feedback/` | Level 1: turn an in-session correction into a proposed playbook rule, shown for approval before saving | You |

### 4.3 Python Harness Scripts (`tools/`, zero LLM tokens)

| Script | Does |
|---|---|
| `checksum.py` | ✅ Generates (`--write`) and verifies (`--verify`) SHA-256 `CHECKSUMS` for locked exams (enforces integrity across both Claude Code and Copilot) |
| `sync_runtimes.py` | ✅ Syncs canonical `kit/` agents & skills into `.claude/` and `.github/` |
| `grade.py` | Runs Tier 1 (`pytest` against buggy & clean Mini-ROLL mutants, `ruff`, scope check) and Tier 2 (Playwright CLI headless E2E on UI cases) → JSON |
| `score.py` | Merges Tier 1 + Tier 2 + Evaluator results across 3 runs → Markdown scorecard (`pass^3`, train vs hold-out, catch rate, false alarms, tokens, time) |
| `compare.py` | Compares LIVE vs CANDIDATE: score delta, regressions, hold-out delta, cost delta |
| `decide.py` | Locked Gatekeeper rule (L3): approve only if train ↑, regressions = 0, hold-out ≥ baseline, cost increase ≤ 20% |
| `md2html.mjs` | ✅ Converts `docs/*.md` → styled HTML in `docs/html/` at zero token cost |

### 4.4 Guards (The Lock)

| Layer | Protection |
|---|---|
| Claude Code permissions | `.claude/settings.json` denies `Edit`/`Write` on `exams/**`, `tools/decide.py`, `tools/checksum.py`, and `evaluator` agent files |
| Claude Code Bash hook | `.claude/hooks/guard-exams.sh` (`PreToolUse` on `Bash`) blocks shell writes/moves/deletes targeting locked paths |
| Cross-tool checksum | `tools/checksum.py --verify` runs at the start of every exam; catches any tamper from Copilot, manual mistakes, or shell bypasses |
| Blindness | QA Engineer never sees hidden verification oracles/mutants; Coach never sees `holdout/`; Evaluator never knows whether output is LIVE or CANDIDATE |

### 4.5 Folder Layout

```
self-improving-agents/
  CLAUDE.md                          # Shared project rules (Claude Code)
  .github/
    copilot-instructions.md          # Shared project rules (VS Code / Insiders Copilot)
    agents/                          # Synced from kit/agents/ (*.agent.md)
    skills/                          # Synced from kit/skills/
  .claude/
    agents/                          # Synced from kit/agents/
    skills/                          # Synced from kit/skills/
    hooks/guard-exams.sh             # PreToolUse Bash guard
    settings.json                    # Deny rules + hook registration
  kit/                               # Single canonical source of truth
    agents/                          # qa-engineer.md  evaluator.md  coach.md
    skills/                          # qa-engineer-playbook/ build-playbook/ run-exam/ coach-round/ add-case/ note-feedback/
  practice-repo/                     # Local synthetic "Mini-ROLL" app (FastAPI + chat UI + pytest)
  exams/qa-engineer/
    cases/case-01..14/               # Locked train cases (seeded ROLL bugs + clean flows)
    holdout/case-15..20/             # Locked hold-out cases (Coach never reads)
    CHECKSUMS                        # SHA-256 manifest verified by checksum.py
  candidates/                        # Coach's working copy (gitignored)
  results/qa-engineer/               # LIVE-*.md and CANDIDATE-*.md scorecards
  rejected/qa-engineer.md            # Log of rejected playbook edits
  tools/                             # checksum.py sync_runtimes.py grade.py score.py compare.py decide.py md2html.mjs
  docs/                              # *.md + docs/html/*.html
```

---

## 5. Practice Domain: Local "Mini-ROLL" Sandbox (Phase 1)

Instead of invoicing/pricing, `practice-repo/` is a lightweight, 100% synthetic Python app (FastAPI + minimal HTML chat UI + deterministic mock LLM engine) that models ROLL by ADP's core primitives:

- **Conversations:** Multi-turn session state, turn history, context carryover, and slot filling.
- **Async Events:** Domain events (`IndicativeUpdated`, `PayrollRunSubmitted`, `TaxWithholdingChanged`, `DirectDepositFailed`) injected mid-conversation.
- **OpenAPI Actions:** Typed tool calls (`run_payroll`, `update_indicative`, `get_pay_stub`, `add_earning`) with schema validation, confirmation gates, and idempotency.
- **Indicatives:** Employee & company profile records (pay rate, state, filing status, active/terminated status).
- **Facts:** Session-extracted truths that must update when new turns or Events arrive.
- **Knowledge:** Policy/compliance reference snippets (e.g., overtime thresholds, cutoff deadlines) that must not be hallucinated or confused with stale Facts.

Each of the 20 exam cases tests a real class of agentic QA trap (e.g., stale Indicative after an async Event, wrong Action argument order, missing confirmation before a destructive Action, hallucinated Knowledge, UI streaming/race condition caught via Playwright CLI, or a **clean** flow to catch false alarms).

---

## 6. Phases

| Phase | Deliverable | Done when |
|---|---|---|
| **P0 Foundation** | Folder layout, `CLAUDE.md` & `.github/copilot-instructions.md`, `.claude/settings.json` deny rules, `guard-exams.sh`, `checksum.py`, `sync_runtimes.py`, git init | Deliberate write to `exams/` is blocked by hook AND caught by `checksum.py`; `.claude/` and `.github/` sync cleanly |
| **P1 Mini-ROLL + Exam** | Synthetic Python Mini-ROLL app (API + minimal chat UI) + 20 locked cases (14 train + 6 hold-out: seeded bugs + clean flows) | Every seeded bug fails the reference test and passes on the fixed app; `CHECKSUMS` written |
| **P2 QA Engineer + Evaluator** | Playbook v1 (`qa-engineer-playbook`), `qa-engineer.md`, `evaluator.md`, `grade.py` (Tier 1 `pytest` + Tier 2 Playwright CLI), `run-exam`, `score.py` | One full exam produces a LIVE scorecard |
| **P3 Calibration + Baseline** | Evaluator checked against 10 hand-labelled PASS/FAIL examples; baseline run | Evaluator agrees with you on ≥ 9/10; baseline LIVE scorecard saved |
| **P4 Coach + Gatekeeper (L2)** | `coach.md`, `coach-round`, `compare.py`, `decide.py` (advisory), `rejected/qa-engineer.md` | 3+ Coach rounds completed; D5 and D6 met |
| **P5 Level 1 + Real Escapes** | `note-feedback`, `add-case` (converts real ROLL bug patterns into synthetic locked cases) | 5 new cases reviewed by you and locked into `exams/` |
| **P6 Level 3 (optional)** | Unattended ratchet with `decide.py` as Gatekeeper, max 10 rounds, cost cap | Unattended run completes with git commits per approval and clean summary |

---

## 7. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Overfitting to 14 train cases | 6 hidden hold-out cases the Coach never reads; Gatekeeper blocks any hold-out drop |
| Playwright/UI slowness in `pass^3` | Tiered grading: fast headless `pytest` first; Playwright CLI only on UI cases passing Tier 1; computer-use reserved for targeted checks |
| LLM noise (±1–2 cases) | `pass^3` per case; strict regression check; re-run once on a +1 gain |
| Reward hacking across IDEs | Claude Code deny + Bash hook + cross-tool `checksum.py` verification before every exam |
| Corporate data leakage | Strict synthetic-data boundary in `practice-repo/` and `exams/`—architecture mirrors ROLL, zero real ADP data |
