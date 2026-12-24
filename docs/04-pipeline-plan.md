# Plan: Self-Improving Agent Pipeline

**Status:** IMPLEMENTED through M4 (M0–M4 code, 20-task locked benchmark, 10/10 Claude calibration, live M1b/M2/M3 proofs complete; live Copilot runs ready once `copilot /login` + `COPILOT_GITHUB_TOKEN` are signed in). Reviewed through round 9 (see `04-review-log.md`). **Replaces:** doc 03.

## 1. Goal

Agents that do software work (feature, fix, enhancement, automation, idea), checked by others, whose instructions get measurably better over time. The model never changes.

**Scope of what is measured:** Python tasks in one synthetic app (Mini-ROLL). A better score there does not prove better work everywhere.

## 2. Roles

| Role | Does | When | Session | Changes |
|---|---|---|---|---|
| Planner | Writes the plan and acceptance criteria. Drafts past tasks | Every task unless `--quick`, and past tasks | New, resumed once to fix blockers | Nothing in the code |
| Analyzer | Finds blockers in the plan | Every task unless `--quick` | New, resumed once to re-check its blockers | Nothing |
| Developer | Does the work, fixes reported issues | Every task | One per task, resumed for fixes | Code |
| Reviewer | Reviews the change against the criteria. In replay it grades blind: it is not told old or new | Every task | New every time | Nothing |
| Tester | Uses the running app as a real user would | Every task | New every time | Nothing |
| Advisor | Proposes one change to the Developer's instructions | After repeated issues | New | A copy of `SKILL.md` |
| Manager (you) | Write or approve the criteria, merge the result, yes or no on a change | - | - | Approval |

**Names, agents and skills:** the roles are Planner, Analyzer, Developer, Reviewer, Tester, Advisor and Manager. The Analyzer was called "Plan Reviewer", and the Tester was called "QA". Every agent role uses the `axon-` prefix so personal agents (such as `~/.copilot/agents/reviewer.agent.md`) never override the kit:

| Role / Entry | Agent file (`kit/agents/`) | Skill (`kit/skills/`) | Notes |
|---|---|---|---|
| Planner | `axon-planner.md` | none yet | Could get its own playbook later |
| Analyzer | `axon-analyzer.md` | none | Checks the plan for blockers |
| Developer | `axon-developer.md` | `developer-playbook/SKILL.md` | The playbook skill being improved |
| Reviewer | `axon-reviewer.md` | none | Locked: no agent may edit it |
| Tester | `axon-tester.md` | none | Drives the browser with Playwright CLI |
| Advisor | `axon-advisor.md` | none | Edits a copy of `developer-playbook/SKILL.md` |
| Manager | none | none | **You**: pauses in `tools/pipeline.py` and `git merge` |
| `/pipeline` | none | `pipeline/SKILL.md` | Start button skill that runs `tools/pipeline.py` |

## 3. Flow

You start one command, `/pipeline`. It is the start button, not an agent. Every task is planned and the plan reviewed first. `--quick` skips that for small fixes. The improvement step starts by itself, only when the same kind of issue has appeared in 3 tasks (a setting).

```mermaid
flowchart TB
  C["You: /pipeline"] --> B{"--quick? You choose"}
  B -->|yes: small fix| T["You: task file with criteria"]
  B -->|no: default| P["Planner: plan and criteria"]
  P --> PR{Analyzer: blockers?}
  PR -->|yes| PF["Planner fixes, blockers re-checked once"]
  PF --> G
  PR -->|no| G{You: GO?}
  T --> D
  G -->|yes, frozen| D[Developer]
  G -->|no| Z["Stopped: comes to you"]
  D --> S{Tests, lint, scope pass?}
  S -->|no| F
  S -->|yes| R{"Reviewer, on a copy: issues?"}
  R -->|yes| F["Same Developer session fixes (max 3)"]
  R -->|no| Q{"Tester, on a copy: issues?"}
  Q -->|yes| F
  F --> S
  F -->|3 tries used| Z
  Q -->|no| OK["Done: branch and diff for you to merge"]
  OK --> N{Same kind of issue in 3 tasks?}
  Z --> N
  N -->|no| E[Save findings, end]
  N -->|yes| L["Planner drafts past tasks, you check and lock"]
  L --> A[Advisor: one change to a copy]
  A --> RP[Replay past tasks: old vs new, no fixing]
  RP --> AR{Passes the acceptance rule?}
  AR -->|no| X[Log in rejected/]
  AR -->|yes| M{You: yes or no}
  M -->|yes| V[Script commits the new version]
  M -->|no| X
```

### 3.1 Task rules

- **Command:** `/pipeline` plans first. `/pipeline --quick` is for a small fix. You choose, so no session is spent deciding. `--runtime claude|copilot` picks who runs the agent sessions (section 4.1). Until M1a proves the command works, run `python3 tools/pipeline.py` in your terminal.
- **Pauses:** where the flow needs you (GO, locking tasks, yes or no), the script saves its state to `results/developer/<run-id>/`, prints what to inspect, and exits. `/pipeline --continue <run-id> --yes|--no` (or `python3 tools/pipeline.py --continue <run-id> --yes|--no`) carries on.
- **Task file:** what you want, how to check it, which paths may change, and which existing tests are expected to change (each with a reason). The Planner writes it and you approve it. For a quick task you write it from a template. The same file goes to Developer, Reviewer and Tester.
- **Start:** the script records the base commit. It refuses to start if `practice-repo/` has uncommitted changes.
- **Delivery:** agents work in a separate temporary git repo holding only `practice-repo/`. The diff is taken when the Developer exits, and only that diff is delivered. Reviewer and Tester get a throwaway copy. Done means the change is applied to a new branch here (`git apply --directory=practice-repo`, because the temporary repo has no `practice-repo/` prefix), and you merge it.
- **Stopped, never Done:** budget hit, timeout, crash, unreadable findings, or an app that will not start all end as "Stopped" with the reason.
- **Checks:** the tests from the base commit must also pass, so weakening a test does not help. The only exceptions are the tests the task file lists as expected to change, which you approved at GO (or wrote, for a quick task). Any other base test that fails goes back to the Developer. The scope check allows only the paths in the task file. A change to an existing test is shown to you.
- **Findings format:** Analyzer, Reviewer and Tester answer in a fixed JSON shape (`--json-schema`).

### 3.2 Plan review rules

- **Only blockers send a plan back.** A blocker is: a criterion that cannot be checked, a step that cannot work, a contradiction, a missing step, a risk of data loss or exposure, or an assumption the design depends on with no test step. Everything else is listed for you and does not loop.
- **One fix round.** The Planner fixes, and the Analyzer re-checks only those blockers. Anything still open comes to you.
- **Assumptions are labelled** by the Planner as "checked" (with how) or "untested" (with the step that tests it).
- **A clean review is not proof.** It lowers the risk. Tests and the M1a proofs settle what reading cannot.

### 3.3 Improvement rules

- **Kinds of issue:** `missed-requirement`, `broke-existing`, `stale-state`, `wrong-action`, `missing-confirmation`, `made-up-answer`, `test-gap`, `ui-defect`, `script-failure`, `other`. `other` never triggers. Scripts label their own failures: a failing new or hidden test is `missed-requirement`, a failing base test not listed as expected to change is `broke-existing`, and lint, scope, timeout and crash are `script-failure`. Reviewer and Tester label the rest.
- **Trigger:** 3 tasks of one kind since the last Advisor round, on the current playbook version.
- **Past tasks:** base commit, task file (and plan, if any), hidden tests and a reference solution. A script collects the first two, the Planner writes the tests into `drafts/past-tasks/`, you check them, move them into `exams/developer/cases/` and lock them. The Advisor waits until then. A task is valid only if its tests fail on the base commit and pass on the reference solution. Triggering tasks go to the train set, never the hold-out.
- **Reference solution:** for a task that ended Done, the diff you merged. For a task that ended Stopped, a solution you write or approve, made outside the measured flow. If there is none, the task is dropped, and the script says so. If that leaves the triggering kind with no past task, the Advisor does not run.
- **Replay** starts each task from its saved, approved task file and plan. It does not run the Planner again. The Reviewer gets the task file, plan and diff, not the hidden tests, so its judgment stays separate from the test result.
- **Pass:** hidden tests, lint, scope check and a calibrated Reviewer all pass. Tasks with a UI check also need a calibrated Tester. Each task runs 3 times, old and new, and counts only if all 3 pass.
- **Acceptance rule:** score up, no regression, unseen (hold-out) score not lower, cost rise at most 20%. A gain of one task is re-run once. Your yes is still required. M3 has no hold-out tasks yet, so that part is skipped there; M3 keeps nothing.
- **Regression:** a task that passed 3 of 3 on the old version and passes at most 1 of 3 on the new one. A task at 2 of 3 on the new version is run 3 more times, and is a regression if any of those fail. This stops one unlucky run from blocking every change. M2 measures how often the same version flips on the same task, and the rule is revisited with that number.
- **Later:** the Advisor improves only the Developer. The Planner can be improved the same way once that works.
- **Versions:** after your yes, the script copies the candidate `SKILL.md` into `kit/` and commits it with both scores. It never pushes. Undo with `git revert`, then `sync_runtimes.py`.
- **Level:** Level 2 (the Advisor suggests, you approve). Full auto is out of scope.
- **Outside the command:** a normal chat, or calling an agent directly, does not go through this flow.

## 4. Pipeline

Plain Python scripts control the order, retries and records. They use no tokens. Each agent is a CLI session of the chosen runtime (section 4.1): new with `claude -p` or `copilot -p`, fixes by resuming that session.

| Part | Does |
|---|---|
| `/pipeline` (skill) | What you type. Starts `pipeline.py` |
| `tools/pipeline.py` | Runs the whole flow for one task, and starts the improvement step when due |
| `tools/replay.py` | Checks the past tasks are unchanged, runs old and new, prints both scores |

**Isolated run profile** (the same for every agent session):

- Each agent session gets its own new, empty Claude config folder (`CLAUDE_CONFIG_DIR`, a resumed session keeps its own) and `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`. So your global setup, memory and earlier transcripts are not there. `--setting-sources`, `--settings`, `--agents` and `--strict-mcp-config` set the rest. {NOT SURE: login with a new config folder is not tried. M1a tries two ways: a long-lived token from `claude setup-token` passed as `CLAUDE_CODE_OAUTH_TOKEN`, or `--bare` with an API key. `--bare` also skips hooks, CLAUDE.md, auto memory and the keychain}
- The model is pinned with `--model` and a full ID. A new model means a new baseline.
- Both CLIs update themselves by default, which could change a score with no change to the playbook. Updates are switched off for pipeline runs (`DISABLE_AUTOUPDATER=1` for Claude, `COPILOT_AUTO_UPDATE=false` for Copilot). The CLI version is saved with each result, and a new version means a new baseline.
- The script reads the playbook and agent files from the paths it is given and passes them in as text (`--append-system-prompt`, `--agents`), because the session cannot read the project folder. The playbook hash is saved with each result.
- The **whole `claude` process** runs inside `sandbox-exec`, not only its Bash commands. The built-in sandbox covers Bash only, so Read and Grep would still open the answers. The profile denies this project folder, `~/.claude`, `~/.copilot`, `~/.agents` and other runs' folders. It allows outbound network only to the model provider and to localhost (for the Tester). Permission deny rules on Read and Edit are the second layer. Apple marks `sandbox-exec` as deprecated. It still works on this Mac, and is a risk to watch. {NOT SURE: not tried}
- Hidden tests are copied in only after the Developer has exited.
- The Advisor gets the same profile. The script copies in `SKILL.md`, the train findings and `rejected/`, and copies out only `SKILL.md`. It never gets hold-out results.
- Python 3.12, pytest, ruff and Playwright are installed in an environment outside this project folder, made with `uv` from the pinned versions, so the sandbox does not block them. The system Python here is 3.9.6 and is not used.
- Claude's own Bash sandbox and the browser's sandbox are switched off inside `sandbox-exec`, because sandboxes cannot be nested. The outer profile is the boundary. {NOT SURE: a browser inside `sandbox-exec` is not tried}
- `pipeline.py` and `replay.py` run from your own terminal. `sandbox-exec` cannot start inside Claude Code's sandbox (tried: "Operation not permitted").

Each run saves its task file, plan, **base commit, diff**, findings, tries, result, **runtime, CLI version**, model, playbook hash and token use under `results/developer/`.

### 4.1 Runtimes: Claude Code and Copilot

The plan covers both runtimes, in VS Code and VS Code Insiders. Two different things happen in a runtime:

| | Claude Code | GitHub Copilot |
|---|---|---|
| **Where you type** (chat, `/pipeline`, using an agent by hand) | Terminal, and the Claude Code extension in VS Code and VS Code Insiders | Copilot Chat in VS Code and VS Code Insiders |
| **Where pipeline agents run** (started by the script, no window) | `claude -p` | Copilot CLI, `copilot -p` |
| **Files it reads** (written from `kit/` by `sync_runtimes.py`) | `.claude/agents/`, `.claude/skills/`, `CLAUDE.md` | `.github/agents/*.agent.md`, `.github/skills/`, `.github/copilot-instructions.md` |

- **One source:** `kit/` stays the only place agents and skills are edited. `sync_runtimes.py` writes each runtime's own format, because tool names and read-only settings differ (F23). The Reviewer must be read-only in both, and this is tested.
- **VS Code and Insiders:** the same for this plan. Both run the same extensions and read the same project files. Each is still checked once in M1a.
- **`/pipeline`:** a skill in both runtimes that starts the same `pipeline.py`. `--runtime` defaults to the runtime you typed it in.
- **Adapter:** the script talks to each runtime through a small adapter: start, resume, pin the model, pass the prompt, read the findings, cap the cost. The flow, checks, records and replay are shared.
- **Copilot adapter** (options checked in Copilot CLI 1.0.129 help, and the login check was run):
  - New config folder per session with `COPILOT_HOME`. A new folder has no login (tried), so the script passes a token in `COPILOT_GITHUB_TOKEN`.
  - Copilot has no `--agents` or `--append-system-prompt`. The script writes the agent file into that session's `COPILOT_HOME/agents/` and starts it with `--agent`. The playbook goes in the same way, so nothing extra lands in the diff.
  - `--model` pins the model, `--session-id` sets the session ID, and `--resume <id>` resumes it.
  - No `--json-schema`. The script asks for JSON, reads `--output-format json`, and checks the findings itself. A bad answer ends as Stopped.
  - `--max-ai-credits` caps each session (soft cap, at least 30 credits). `--usage-output-file` records credits, premium requests and tokens.
  - In `-p` mode, a tool with no allow rule is denied, so the script passes `--allow-tool` and `--deny-tool` rules for each role. The Reviewer and Tester get no write tools (`--available-tools`).
  - `--no-custom-instructions`, `--disable-builtin-mcps`, and memory left off (it is off by default in `-p`). Copilot memory belongs to your GitHub account, not the config folder, so `--excluded-tools=store_memory,vote_memory` is also passed.
  - Copilot's own command sandbox (`--sandbox`) stays off inside `sandbox-exec`, like Claude's.
  - {NOT SURE: no model call tried yet, because the Copilot CLI is not logged in}
- **Agent discovery and name clashes:** Copilot (CLI and VS Code) also reads `.claude/agents/`, `.claude/skills/` and `.claude/commands/`. For two files with the same name, `.github/` wins inside the project, so both copies keep the same names. All kit agents use the `axon-` prefix (`axon-planner`, `axon-analyzer`, `axon-developer`, `axon-reviewer`, `axon-tester`, `axon-advisor`) so personal agents such as `~/.copilot/agents/reviewer.agent.md` never override the kit's Reviewer when you use Copilot by hand. Pipeline runs also use a fresh `COPILOT_HOME`.
- **Scores are per runtime and model.** A Developer playbook change is kept only if it passes the acceptance rule on every runtime in use. This doubles replay cost (section 6).
- **Copilot Chat versus Copilot CLI:** pipeline runs use the Copilot CLI, because a script cannot drive the chat window. They share agent files and models, so a CLI score is a close stand-in for Copilot Chat, not proof.
- **Outside the command:** using an agent by hand in either chat is not measured (3.3).

## 5. Build order

| Milestone | Build | Done when |
|---|---|---|
| **M0 Foundation** | First git commit (`.gitignore` adds `.claude/settings.local.json`, `.claude/.cc-writes/` and `drafts/`), folder rename, lock names, roles in `CLAUDE.md` and the Copilot instructions (add Planner and Analyzer, rename QA to Tester), Python 3.12 environment outside the project (`uv`), `pyproject.toml`, pinned Playwright CLI (`package.json`), `tests/` for the two existing scripts, sync fixes, `README.md`, mark doc 03 superseded, mark unbuilt agents as planned | Tests pass, checksum verify passes, the Reviewer file is protected |
| **M1a Proofs** | From your terminal, for `claude` and for `copilot`: login with a new config folder, the CLI inside `sandbox-exec`, your global setup absent, neither Read nor Bash opens a denied file, network limited to the provider and localhost, the Tester starts a browser and reaches a page. Whether `/pipeline` can start the script from: the terminal, the Claude Code extension and Copilot Chat, each in VS Code and in VS Code Insiders | Each one passes, or the design is changed before M1b |
| **M1b One task, end to end (Claude Code)** | Tiny Mini-ROLL (one conversation, one event, one action, one chat page), Developer, Reviewer and Tester agents, `/pipeline`, `pipeline.py` with the Claude Code adapter, failure handling. Then Planner and Analyzer | One planned and one quick task each reach a merged branch, one with a fix round |
| **M1c Copilot** | Copilot adapter, per-runtime agent files from `sync_runtimes.py`, read-only Reviewer test in both | The M1b tasks pass the same way with `--runtime copilot`, and `/pipeline` works from Copilot Chat |
| **M2 Measure** | 5 past tasks with hidden tests and reference solutions, `replay.py`, pinned model, Reviewer and Tester calibration (10 hand-labelled examples, 9 must agree), noise check (same version, same task, how often it flips) | A baseline score per runtime, and a test showing the Developer cannot read the answers in either |
| **M3 Improve** | Advisor, issue counting, acceptance rule, approval, rejected log | One change proposed, replayed and decided. M3 is a rehearsal: a kept change is reverted |
| **M4 Grow** | 20 tasks (14 to learn from, 6 unseen) | The first change kept on a score worth trusting |
| **Later** | Computer-use | After the first trusted score |

Every script gets a failing test first.

## 6. Cost control

A **session** is a new agent with a fresh memory. A **call** is each time an agent runs, including when an existing session is resumed. Both cost tokens. Sessions also show how many separate agents read the work.

| Step | New sessions | Calls |
|---|---|---|
| Default, task passes first time: Planner, Analyzer, Developer, Reviewer, Tester | 5 | 5 |
| Plan fix round: Planner and Analyzer resumed | 0 | 2 |
| Each fix try: Developer resumed, new Reviewer, new Tester | 2 | 3 |
| **Default worst case:** 5 + plan fix + 3 fix tries | 5 + 0 + 6 = **11** | 5 + 2 + 9 = **16** |
| `--quick`, passes first time: Developer, Reviewer, Tester | 3 | 3 |
| **Quick worst case:** 3 + 3 fix tries | 3 + 6 = **9** | 3 + 9 = **12** |

- A fix try that stops at the Reviewer skips the Tester, so it costs less.
- Script checks run first. The Reviewer runs only when they pass, the Tester only when the Reviewer passes.
- Each session has a spending cap (`--max-budget-usd` for Claude, `--max-ai-credits` for Copilot), and each task and each replay has a total cap.
- A replay runs each task once as a check, then 3 times only to compare a change. Each run is Developer, Reviewer and Tester, with no fixing.

| Comparing a change | Tasks | × versions | × runs | × sessions | Total |
|---|---|---|---|---|---|
| M3, one runtime | 5 | 2 (old, new) | 3 | 3 | **90** |
| M4, one runtime | 20 | 2 | 3 | 3 | **360** |
| M4, Claude Code and Copilot | 20 | 2 | 3 | 3 | **720** (360 each) |

- These are upper limits. The Tester runs only on tasks with a UI check, and re-runs for a one-task gain or a 2-of-3 task add a little. M4 needs a real cost figure from M2 before it starts.
- Real token use is recorded in M1b before any larger run.

## 7. Limits

- 5 past tasks show the machinery works. They are too few to prove a change is better.
- Mini-ROLL uses a scripted stand-in for the LLM, so it does not show real LLM randomness.
- Not yet tried: the run profile in section 4, starting it from `/pipeline`, and a model call in Copilot. Copilot CLI 1.0.129 is installed and its options are checked, but it is not logged in.
- Pipeline scores on Copilot come from the Copilot CLI, not Copilot Chat (4.1).
- Only synthetic data.

## 8. Your steps (your project rules block these for the agent)

1. Rename the exam folder: `mv exams/qa-engineer exams/developer`
2. In `.claude/settings.json` and `.claude/hooks/guard-exams.sh`, protect the `axon-reviewer` agent files (`kit/agents/axon-reviewer.md`, `.claude/agents/axon-reviewer.md`, `.github/agents/axon-reviewer.agent.md`) in place of `evaluator`. In `settings.json` also add `sandbox.filesystem.denyWrite` for `exams/`, the locked tools and the `axon-reviewer` files, so your normal chat cannot change them through Bash.
3. In M1b, read the drafted Reviewer agent in `drafts/` (`axon-reviewer.md`, it does not exist yet) and move it into `kit/agents/`.
4. From M2, check each drafted past task, move it from `drafts/past-tasks/` into `exams/developer/cases/` (hold-out into `holdout/`), and lock it (`tools/checksum.py --write exams/developer`).
5. Commit `CHECKSUMS` after locking.
6. In M0, change `exams/qa-engineer` to `exams/developer` in `.claude/settings.local.json`, and apply the narrowed guard hook (F19 in the review log).
7. In M0 and after each approved change, run `sync_runtimes.py` from your terminal: the sandbox blocks writes to `.claude/skills/`.
8. In M3, check the hidden tests of each triggering task before you lock it. For a triggering task that ended Stopped, write or approve its reference solution, or drop it.
9. In M0, install `uv`. Before M1a: log in to the Copilot CLI (run `copilot`, then `/login`). Make a GitHub fine-grained token for pipeline runs, to pass as `COPILOT_GITHUB_TOKEN` {NOT SURE: the permission it needs is not checked; GitHub's docs name a "Copilot Requests" permission}. Run `claude setup-token`. If you want to start VS Code Insiders from a terminal, add the `code-insiders` command to PATH.

## 9. Decisions (resolved before M0)

1. **Measure on both runtimes:** yes — playbook changes are replayed and gated on both Claude Code and Copilot.
2. **Agent file prefix:** `axon-` (`axon-planner`, `axon-analyzer`, `axon-developer`, `axon-reviewer`, `axon-tester`, `axon-advisor`), avoiding any clash with `~/.copilot/agents/reviewer.agent.md`.
3. **Start command name:** `/pipeline` (skill `kit/skills/pipeline/SKILL.md`), driving `tools/pipeline.py`.
