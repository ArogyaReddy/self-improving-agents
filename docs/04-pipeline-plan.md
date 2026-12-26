# Plan: Self-Improving Agent Pipeline

**Status:** see the Progress tracker below. **Replaces:** doc 03. History of reviews and changes: `04-review-log.md`.

## Progress tracker (updated 2026-12-25)

The one place for what is done and what is left. An item is Done only when its "Done when" has been seen with real agents.

| # | Item | Done when | Status |
|---|---|---|---|
| 1 | Seven roles in one flow, you approve and merge | A real task goes from goal to merged branch | ✅ Done |
| 2 | Claude Code CLI and VS Code, from this repo | A real run finishes on each | ✅ Done |
| 3 | Other git projects (`--project`) | A real run delivers a branch there | ✅ Done (small tasks on Axon) |
| 4 | Features, stories and tasks planning (3.2a) | A plan with 2 or more stories is built by real agents | ⚠️ Built, tested with stand-in agents only |
| 5 | Learning from misses (3.6) | Every stopped, failed or hand-fixed run proposes a rule without being reported | ⚠️ Built, tested with a stand-in `FakeRuntimeAdapter` only, not a live agent round |
| 6 | Progress and status | One status command, and a notification when a run pauses or ends | ⚠️ Built: `--status` and the pause/end desktop notification are both in, tested with a mocked notifier only, not yet seen on a person's own desktop |
| 7 | Starts without `/pipeline` | An ordinary build request starts it, with an opt-out | ⚠️ Built and tested with a fake runtime against temporary projects: `pipeline/hooks/pipeline-autostart.sh`, `autostart_opt_out()` and `--check-autostart` are in, but the hook only injects mandatory context (it cannot force a tool call); proving it with a live agent session in a real external project still needs a person |
| 8 | Plugin: install once, use anywhere (`05-axon-pipeline-plugin-plan.md`) | Installed from the marketplace and run in another project | ⚠️ Built and tested with a fake runtime against temporary projects: `tools/build_plugin.py`'s `build()` (Claude Code plugin bundle) and `install_copilot_kit()` (Copilot's `.github/`-based equivalent) both run a lite task to `DONE` from their own vendored `lib/`; proving it with a live agent session in a real external project, and publishing to the shared axon marketplace, both still need a person |
| 9 | Copilot CLI | A real run finishes with `--runtime copilot` | ❌ Not yet run — see the ordered checklist in section 8 (steps 1–3) |
| 10 | Copilot in VS Code and VS Code Insiders | A real run started from each window | ❌ Not yet tested — see the ordered checklist in section 8 (steps 5–6) |

Open defects: none. ISS-0038 (the story build loop copied the flat build loop) is fixed: both now share `_run_attempt_loop`.

## 1. Goal

Agents that do software work (feature, fix, enhancement, automation, idea), checked by others, whose instructions get measurably better over time. The model never changes.

**Scope of what is measured:** Python tasks in one synthetic app (Mini-ROLL). A better score there does not prove better work everywhere.

## 2. Roles

| Role | Does | When | Session | Changes |
|---|---|---|---|---|
| Planner | Writes the plan and acceptance criteria. Drafts past tasks | `--full` runs, and past tasks | New, resumed once to fix blockers | Nothing in the code |
| Analyzer | Finds blockers in the plan | `--full` runs | New, resumed once to re-check its blockers | Nothing |
| Developer | Does the work, fixes reported issues | Every task | One per task, resumed for fixes | Code |
| Reviewer | Reviews the change against the criteria. In replay it grades blind: it is not told old or new | Every task | New every time | Nothing |
| Tester | Uses the running app as a real user would | Every task, after the Reviewer passes | New every time | Nothing |
| Advisor | Proposes one change to the Developer's instructions | After repeated issues | New | A copy of `SKILL.md` |
| Manager (you) | Write or approve the criteria, merge the result, yes or no on a change | - | - | Approval |

**Names, agents and skills:** the roles are Planner, Analyzer, Developer, Reviewer, Tester, Advisor and Manager. The Analyzer was called "Plan Reviewer", and the Tester was called "QA". Every agent role uses the `pipeline-` prefix so personal agents (such as `~/.copilot/agents/reviewer.agent.md`) never override the kit:

| Role / Entry | Agent file (`pipeline/agents/`) | Skill (`pipeline/skills/`) | Notes |
|---|---|---|---|
| Planner | `pipeline-planner.md` | none yet | Could get its own playbook later |
| Analyzer | `pipeline-analyzer.md` | none | Checks the plan for blockers |
| Developer | `pipeline-developer.md` | `developer-playbook/SKILL.md` | The playbook skill being improved |
| Reviewer | `pipeline-reviewer.md` | none | Locked: no agent may edit it |
| Tester | `pipeline-tester.md` | none | Drives the browser with Playwright CLI |
| Advisor | `pipeline-advisor.md` | none | Edits a copy of `developer-playbook/SKILL.md` |
| Manager | none | none | **You**: pauses in `tools/pipeline.py` and `git merge` |
| `/pipeline` | none | `pipeline/SKILL.md` | Start button skill that runs `tools/pipeline.py` |

## 3. Flow

You start one command, `/pipeline`. It is the start button, not an agent. By default it is a lite run: no plan and no GO (section 3.5). `--full` plans and reviews the plan first. `--quick` takes a task file you wrote. The improvement step starts by itself, only when the same kind of issue has appeared in 3 tasks (a setting).

```mermaid
flowchart TB
  C["You: /pipeline"] --> B{"Which run? You choose"}
  B -->|default: lite| LT["Script: task spec from your goal"]
  B -->|"--quick"| T["You: task file with criteria"]
  B -->|"--full"| P["Planner: plan and criteria"]
  LT --> D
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
  AR -->|no| X[Log in pipeline-rejected-changes/]
  AR -->|yes| M{You: yes or no}
  M -->|yes| V[Script commits the new version]
  M -->|no| X
```

### 3.1 Task rules

- **Command:** `/pipeline --goal` is a lite run. `--full` plans first. `--quick --task` runs a task file. You choose, so no session is spent deciding. `--runtime claude|copilot` picks who runs the agent sessions (section 4.1). You can run `/pipeline` in chat (via `sandbox.excludedCommands` in `.claude/settings.json`, proven in M1a) or run `python3 tools/pipeline.py` directly in your terminal.
- **Pauses:** where the flow needs you (GO, locking tasks, yes or no), the script saves its state to `pipeline-runs/developer/<run-id>/`, prints what to inspect, and exits. `/pipeline --continue <run-id> --yes|--no` (or `python3 tools/pipeline.py --continue <run-id> --yes|--no`) carries on.
- **Task file:** what you want, how to check it, which paths may change, and which existing tests are expected to change (each with a reason). The Planner writes it and you approve it. For a quick task you write it from a template. The same file goes to Developer, Reviewer and Tester.
- **Start:** the script records the base commit. It refuses to start if `practice-repo/` has uncommitted changes. Run IDs use local 12-hour time, `YYYYMMDD-HHMMSSAM|PM-<suffix>`.
- **Delivery:** agents work in a separate temporary git repo holding only `practice-repo/`. The diff is taken when the Developer exits, and only that diff is delivered. Reviewer and Tester get a throwaway copy. Done means the change is applied to a new branch here (`git apply --directory=practice-repo`, because the temporary repo has no `practice-repo/` prefix), and you merge it.
- **Stopped, never Done:** budget hit, timeout, crash, unreadable findings, or an app that will not start all end as "Stopped" with the reason.
- **Checks:** the tests from the base commit must also pass, so weakening a test does not help. The only exceptions are the tests the task file lists as expected to change, which you approved at GO (or wrote, for a quick task). Any other base test that fails goes back to the Developer. The scope check allows only the paths in the task file. A change to an existing test is shown to you.
- **Findings format:** Analyzer, Reviewer and Tester answer in a fixed JSON shape (`--json-schema`).

### 3.2 Plan review rules

- **Only blockers send a plan back.** A blocker is: a criterion that cannot be checked, a step that cannot work, a contradiction, a missing step, a risk of data loss or exposure, or an assumption the design depends on with no test step. Everything else is listed for you and does not loop.
- **One fix round.** The Planner fixes, and the Analyzer re-checks only those blockers. Anything still open comes to you.
- **Assumptions are labelled** by the Planner as "checked" (with how) or "untested" (with the step that tests it).
- **A clean review is not proof.** It lowers the risk. Tests and the M1a proofs settle what reading cannot.

### 3.2a The requirement -> feature -> story -> task hierarchy (`--full`)

A `--full` plan is a tree, not a single task: `title`, `requirement`, and a non-empty `features` list, each feature a non-empty `stories` list, each story a non-empty `acceptance_criteria` list plus a non-empty `tasks` list, and each task today's flat task fields plus a plan-wide integer `order` (`validate_plan_tree` in `tools/schemas.py`). Small work is exactly one feature, one story and one task (`order: 1`), at today's cost; only genuinely separable work gets more than one.

- **Build order:** tasks build in ascending `order` across the whole plan, in one workspace; each task after the first starts with every earlier task's change already applied, under a fresh (not resumed) Developer session. A story's tasks must be contiguous in that `order` sequence.
- **One dispatch point:** `tools/pipeline.py --continue` (at WAITING_FOR_GO and WAITING_FOR_SCOPE) and `run_pipeline_start`'s `--auto-approve` path all load the saved `task.json` through one helper, `_load_validated_plan`, which detects a tree (a `features` key) and calls `validate_plan_tree`/`_execute_tree_build_phase` instead of `validate_task_plan`/`_execute_build_phase`. Lite and `--quick` runs never produce or load a tree, so they are unaffected.
- **Whole-tree protected-path check:** before task 1's Developer session starts, a `--target repo` run checks every task's `scope_paths` across the *entire* tree (not just the first task's) and stops immediately, naming the offending task and path, if any of them is protected.
- **Checkpoint per story, not per task:** every task runs the free script checks (tests, lint, scope) on its own, retried like today up to `MAX_FIX_TRIES` on the same Developer session. Only once every task of a story has passed its checks does one Reviewer and one Tester run, against that story's `acceptance_criteria` (broadened to the whole plan's acceptance criteria only for the plan's last story, which doubles as the final whole-result confirmation). A Reviewer/Tester failure goes back to that story's last task's Developer session, under the same retry cap.
- **One merge:** the whole plan delivers to one branch with one `deliver_diff_to_branch` call, after the last story's Reviewer and Tester pass, carrying every task's change. No story delivers on its own.
- **Stuck story:** a story whose tasks never pass Reviewer/Tester within `MAX_FIX_TRIES` ends the whole run STOPPED with that story's findings recorded; it never marks the story or feature done, and never moves on to the next story.
- **Visible before GO:** the Manager sees the plan's feature/story/task counts and the run's maximum total spend in both the saved state and `plan.md`, before deciding GO.
- **plan.md as a tree:** `plan.md` renders the requirement and every feature/story/task with a done/running/pending marker, updated as the run progresses from WAITING_FOR_GO through DONE.
- **Resumable at the task level:** a run stopped partway through the task list (budget, timeout, or `MAX_FIX_TRIES` exhausted on one task) keeps every already-completed task's work. `--continue <run_id> --yes` on a STOPPED tree run (one that got as far as building at least part of the task list) resumes at the first unfinished task, re-checking its saved diff before any new Developer session, without re-running the Developer, Reviewer or Tester of a task already completed.

### 3.3 Improvement rules

- **Kinds of issue:** `missed-requirement`, `broke-existing`, `stale-state`, `wrong-action`, `missing-confirmation`, `made-up-answer`, `test-gap`, `ui-defect`, `script-failure`, `other`. `other` never triggers. Scripts label their own failures: a failing new or hidden test is `missed-requirement`, a failing base test not listed as expected to change is `broke-existing`, and lint, scope, timeout and crash are `script-failure`. Reviewer and Tester label the rest.
- **Trigger:** 3 tasks of one kind since the last Advisor round, on the current playbook version.
- **Past tasks:** base commit, task file (and plan, if any), hidden tests and a reference solution. A script collects the first two, the Planner writes the tests into `drafts/past-tasks/`, you check them, move them into `pipeline-checks/developer/cases/` and lock them. The Advisor waits until then. A task is valid only if its tests fail on the base commit and pass on the reference solution. Triggering tasks go to the train set, never the hold-out.
- **Reference solution:** for a task that ended Done, the diff you merged. For a task that ended Stopped, a solution you write or approve, made outside the measured flow. If there is none, the task is dropped, and the script says so. If that leaves the triggering kind with no past task, the Advisor does not run.
- **Replay** starts each task from its saved, approved task file and plan. It does not run the Planner again. The Reviewer gets the task file, plan and diff, not the hidden tests, so its judgment stays separate from the test result.
- **Pass:** hidden tests, lint, scope check and a calibrated Reviewer all pass. Tasks with a UI check also need a calibrated Tester. Each task runs 3 times, old and new, and counts only if all 3 pass.
- **Acceptance rule:** score up, no regression, unseen (hold-out) score not lower, cost rise at most 20%. A gain of one task is re-run once. Your yes is still required. M3 has no hold-out tasks yet, so that part is skipped there; M3 keeps nothing.
- **Regression:** a task that passed 3 of 3 on the old version and passes at most 1 of 3 on the new one. A task at 2 of 3 on the new version is run 3 more times, and is a regression if any of those fail. This stops one unlucky run from blocking every change. M2 measures how often the same version flips on the same task, and the rule is revisited with that number.
- **Later:** the Advisor improves only the Developer. The Planner can be improved the same way once that works.
- **Versions:** after your yes, the script copies the candidate `SKILL.md` into `pipeline/` and commits it with both scores. It never pushes. Undo with `git revert`, then `sync_runtimes.py`.
- **Level:** Level 2 (the Advisor suggests, you approve). Full auto is out of scope.
- **Outside the command:** a normal chat, or calling an agent directly, does not go through this flow.

### 3.4 Changing the pipeline itself (`--target repo`)

By default agents see only `practice-repo/`. `--target repo` lets them change the pipeline's own code.

- **Clean start:** the whole repository must be committed (run records excepted), so the base commit is what you see.
- **Workspace:** the files of the base commit, without history, `pipeline-checks/` or `pipeline-runs/`.
- **Never changed, or the scope check fails:** `pipeline-checks/`, `pipeline-runs/`, `pipeline-rejected-changes/`, the Reviewer files, `.claude/`, the sandbox, proxy, check-gate, interpreter, sync and checksum scripts, the sandbox tests, and the test and lint settings (`pyproject.toml`, `conftest.py` and the like). Matched without regard to case. Only `tools/`, `tests/`, `pipeline/`, `docs/`, `practice-repo/`, `.github/` (not workflows), `README.md`, `CLAUDE.md` and `.gitignore` can change.
- **Checks get a fresh environment:** no token or key of the host reaches agent-written code.
- **No symlinks:** a diff that adds or changes a symbolic link fails in every target.
- **Checks:** scope, ruff, pytest, base-commit tests. Checks run inside `sandbox-exec`, which cannot be nested: inside it, `PIPELINE_CONFINED` is set, nested runs execute directly, and tests that need the host (sandbox, browser, system Python) are skipped.
- **Prompts:** repo runs get their own prompts, the Tester exercises commands and tests in place of the web app, and the Mini-ROLL playbook is not injected.
- **Delivery:** the branch is built from a temporary git index, so no file of the repository, the locked answers included, is written to disk. Runtime copies of changed agents and skills are rendered by the installed `sync_runtimes.py`.
- **Same checkpoints:** you give GO and you merge the branch.
- **Not measured:** repo runs never count toward the Advisor trigger.
- **Review doc:** every run that pauses or ends rewrites the "Pipeline runs" table in `~/.axon/docs/reports/*-<repo name>-pipeline-review.md`. The location is not configurable, so agent code cannot redirect it.
- **Risk:** agents now edit the code that runs them. Read the diff before you merge; merged code runs outside the sandbox.
- **Not tested:** a Copilot repo run (the workspace also holds `.github/agents/`).

### 3.5 Cost: lite runs are the default

`--goal` alone runs Developer, the free script checks and Reviewer, with no plan and no GO. The Developer starts on Haiku at low effort and moves to the default model after a failed check; the Reviewer runs at low effort unless the change is risky (pipeline core, data, more than 5 files) or a check has failed. The Tester runs after the Reviewer passes, for every change. `docs/` is left out of repo workspaces unless the goal names it. `--full` gives the planned flow. Lite runs do not count toward the Advisor trigger, because the playbook is measured on the default model. The Haiku start applies to Claude only.

Measured, one run each: a skill-documentation change went from $1.07 to $0.10, and the run-ID change from $2.28 to $0.19. Planner alone had cost $0.42, which is why it is no longer a default step.

**Consequence:** the improvement loop now learns only from `--full` and `--quick` runs.

### 3.6 Catching misses and learning from them

Added after the `--project` work: an approved plan shipped a file leak that the Reviewer passed, the Tester never ran and the Advisor learned nothing. Built as two pipeline runs.

**Run A - catch more before the Manager sees it**

| Role | Change | Done when |
|---|---|---|
| Planner | Every plan lists failure cases (bad input, unsafe files, errors) as acceptance criteria that start with `Failure case:` | The Planner instructions require it for every target |
| Analyzer | Reports missing requirements as blockers, including a plan with no failure case for a risk the change has | The Analyzer instructions list it as a blocker kind |
| Tester | Runs on every change, for every target, after the Reviewer passes. With no web page it runs the changed code and tries to break it on a throwaway copy | A run with no web change calls the Tester, and a failing Tester verdict goes back to the Developer |

**Run B - learn from every miss**

| Role | Change | Done when |
|---|---|---|
| Manager | `tools/pipeline.py --report-miss <run-id> --kind <issue kind> --goal "<what was missed>"` records a miss found after a run, for any target | The miss is stored with the run as a finding |
| Advisor | After a reported miss, proposes one short rule for the Planner, Analyzer, Developer or Tester, and pauses | The run is `WAITING_FOR_APPROVAL` with the rule and its reason |
| Manager | `--continue <run-id> --yes` adds the rule to `pipeline/rules/<role>.md`; `--no` records it in `pipeline-rejected-changes/` | Later sessions of that role receive accepted rules; rejected ones do not come back |

Command: `python3 tools/pipeline.py --report-miss <run-id> --kind <issue kind> --goal "<what was missed>"`, then `--continue <run-id> --yes|--no`.

Limits: these rules are approved by the Manager only, with no benchmark replay (there is no benchmark for the Planner, Analyzer or Tester). The benchmarked Developer playbook loop in 3.3 is unchanged. The Reviewer file stays locked and gets no rules. Cost and time per run go up, because the Tester now always runs.

## 4. Pipeline

Plain Python scripts control the order, retries and records. They use no tokens. Each agent is a CLI session of the chosen runtime (section 4.1): new with `claude -p` or `copilot -p`, fixes by resuming that session.

| Part | Does |
|---|---|
| `/pipeline` (`pipeline/skills/pipeline/SKILL.md`) | What you type. Starts `tools/pipeline.py` |
| `tools/pipeline.py` | Runs the whole flow for one task, pauses at Manager checkpoints, and checks the 3-task improvement trigger |
| `tools/replay.py` | Verifies locked `CHECKSUMS` against git `HEAD`, proves answer isolation, calibrates checkers, and runs blind A/B replay |
| `tools/improve.py` | Counts issues per playbook hash, enforces G2 Stopped-task gate, runs isolated Advisor, applies acceptance rule, and logs rejections |
| `tools/runtimes.py`, `tools/sandbox_profile.py` & `tools/egress_proxy.py` | Claude Code and Copilot CLI adapters, `sandbox-exec` profiles and the provider-only proxy |
| `tools/workspace_checks.py` & `tools/schemas.py` | Isolated temp git repos, base-test & scope gates, branch delivery, and strict JSON validators |

**Isolated run profile** (the same for every agent session):

- Each agent session runs with `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `--setting-sources ""`, `--strict-mcp-config`, and `--settings '{"sandbox":{"enabled":false}}'`, so your global setup, plugins, hooks, memory and `CLAUDE.md` are absent (**proven in M1a**). When `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` is set, the session also gets an empty `CLAUDE_CONFIG_DIR`; otherwise it uses macOS Keychain OAuth while `sandbox-exec` denies `~/.claude` except that single session's `~/.claude/projects/<cwd-slug>` transcript folder (deleted after the session exits). The script also removes `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` (it blocks all edits), hides the personal git config and drops `~/.claude` shell wrappers from `PATH`.
- The model is pinned with `--model` and a full ID. A new model means a new baseline.
- Both CLIs update themselves by default, which could change a score with no change to the playbook. Updates are switched off for pipeline runs (`DISABLE_AUTOUPDATER=1` for Claude, `COPILOT_AUTO_UPDATE=false` for Copilot). The CLI version is saved with each result, and a new version means a new baseline.
- The script reads the playbook and agent files from the paths it is given and passes them in as text (`--append-system-prompt`, `--agents`), because the session cannot read the project folder. The playbook hash is saved with each result.
- The **whole CLI process** runs inside `sandbox-exec` (`tools/sandbox_profile.py`). Your home folder, this project, `/private/tmp` and `/Users/Shared` are unreadable except what the CLI needs to start and sign in (Keychain, CLI and Python installs, Playwright browsers). Writes are allowed only in the session workspace, its scratch folder, the CLI's own state folders and Chrome's lock and crash folders. Outbound network is localhost only; the model provider is reached through `tools/egress_proxy.py`, which tunnels to the provider's hosts and no others. Script checks run agent-written code under a stricter profile with no internet. Known limits: any localhost port is reachable, and temporary folders of unrelated programs under `/private/var/folders` are readable. Tool permission rules are the second layer. Apple marks `sandbox-exec` as deprecated.
- Hidden tests are copied in only after the Developer has exited.
- The Advisor gets the same profile. The script copies in `SKILL.md`, the train findings and `pipeline-rejected-changes/`, and copies out only `SKILL.md`. It never gets hold-out results.
- Python 3.12, pytest, ruff and Playwright are installed in an environment outside this project folder, made with `uv` from the pinned versions, so the sandbox does not block them. The system Python here is 3.9.6 and is not used.
- Claude's own Bash sandbox and Chrome's browser sandbox (`--no-sandbox`) are switched off inside `sandbox-exec`, because sandboxes cannot be nested. The outer profile is the boundary (**proven in M1a and live M1b/M2 Playwright runs**).
- `pipeline.py` and `replay.py` can be run directly from your terminal, or started from `/pipeline` inside Claude Code because `.claude/settings.json` lists them in `sandbox.excludedCommands` (**proven in M1a**).

Each run saves its task file, plan, **base commit, diff**, findings, tries, result, **runtime, CLI version**, model, playbook hash and token use under `pipeline-runs/developer/`.

### 4.1 Runtimes: Claude Code and Copilot

The plan covers both runtimes, in VS Code and VS Code Insiders. Two different things happen in a runtime:

| | Claude Code | GitHub Copilot |
|---|---|---|
| **Where you type** (chat, `/pipeline`, using an agent by hand) | Terminal, and the Claude Code extension in VS Code and VS Code Insiders | Copilot Chat in VS Code and VS Code Insiders |
| **Where pipeline agents run** (started by the script, no window) | `claude -p` | Copilot CLI, `copilot -p` |
| **Files it reads** (written from `pipeline/` by `sync_runtimes.py`) | `.claude/agents/`, `.claude/skills/`, `CLAUDE.md` | `.github/agents/*.agent.md`, `.github/skills/`, `.github/copilot-instructions.md` |

- **One source:** `pipeline/` stays the only place agents and skills are edited. `sync_runtimes.py` writes each runtime's own format, because tool names and read-only settings differ (F23). The Reviewer must be read-only in both, and this is tested.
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
  - **Pending external sign-in:** `copilot` inside `sandbox-exec` launches cleanly and `CopilotAdapter` halts cleanly as `STOPPED (copilot_not_authenticated)` (**proven in M1c**), but no live Copilot model call has run yet because Copilot CLI is not logged in on this Mac.
- **Agent discovery and name clashes:** Copilot (CLI and VS Code) also reads `.claude/agents/`, `.claude/skills/` and `.claude/commands/`. For two files with the same name, `.github/` wins inside the project, so both copies keep the same names. All kit agents use the `pipeline-` prefix (`pipeline-planner`, `pipeline-analyzer`, `pipeline-developer`, `pipeline-reviewer`, `pipeline-tester`, `pipeline-advisor`) so personal agents such as `~/.copilot/agents/reviewer.agent.md` never override the kit's Reviewer when you use Copilot by hand. Pipeline runs also use a fresh `COPILOT_HOME`.
- **Scores are per runtime and model.** A Developer playbook change is kept only if it passes the acceptance rule on every runtime in use. This doubles replay cost (section 6).
- **Copilot Chat versus Copilot CLI:** pipeline runs use the Copilot CLI, because a script cannot drive the chat window. They share agent files and models, so a CLI score is a close stand-in for Copilot Chat, not proof.
- **Outside the command:** using an agent by hand in either chat is not measured (3.3).

## 5. Build order

| Milestone | Build | Done when | Status |
|---|---|---|---|
| **M0 Foundation** | First git commit (`.gitignore` adds `.claude/settings.local.json`, `.claude/.cc-writes/` and `drafts/`), folder rename, lock names, roles in `CLAUDE.md` and Copilot instructions, Python 3.12 env outside the project (`~/.axon/envs/self-improving-agents`), `pyproject.toml`, pinned `@playwright/cli` (`package.json`), `tests/`, sync fixes, `README.md`, doc 03 superseded | Tests pass, checksum verify passes, the Reviewer file is protected | **DONE** (`831bccc`) |
| **M1a Proofs** | Isolated login & `sandbox-exec` profile (`tools/sandbox_profile.py`), global setup absent, Read & Bash blocked (`EPERM`) on repo/`pipeline-checks/`, outbound network restricted to `*:443` + `localhost`, Playwright Chrome (`--no-sandbox`) reaching localhost, `/pipeline` invoking `sandbox-exec` via `excludedCommands` | Each one passes, or the design is changed before M1b | **DONE** (`e470cb0`; Copilot awaits `/login` for live model call) |
| **M1b One task, end to end (Claude Code)** | Synthetic Mini-ROLL (`practice-repo/`), all `pipeline-*` agents, `developer-playbook`, `/pipeline`, `tools/pipeline.py` with `ClaudeAdapter`, workspace gates, failure handling | One planned and one quick task each reach a merged branch, one with a fix round | **DONE** (planned `20261224-045545-36c264` with fix round + quick UI `20261224-045818-79b641`, both merged) |
| **M1c Copilot** | `CopilotAdapter`, per-runtime agent frontmatter from `sync_runtimes.py`, read-only Reviewer test in both runtimes | Adapter & sync tests pass; live M1b tasks pass with `--runtime copilot` once signed in | **CODE DONE / LIVE RUN BLOCKED ON LOGIN** (`20261224-045816-884819` verified clean `STOPPED` until `copilot /login`) |
| **M2 Measure** | 5 past tasks with hidden tests and reference solutions, `tools/replay.py`, pinned `claude-sonnet-5`, 10-example Reviewer/Tester calibration, 3-run noise check, answer-isolation test | Baseline score per active runtime, >=9/10 calibration, and Developer answer-read block proven | **DONE on Claude** (10/10 calibration, 5/5 baseline, 3/3 noise check, isolation proven; Copilot baseline pending login) |
| **M3 Improve** | `tools/improve.py` (Advisor, 3-task issue counter, G2 Stopped-task gate, acceptance rule, approval, `pipeline-rejected-changes/developer.md` log) | One change proposed, replayed and decided (rehearsal keeps nothing) | **DONE**: rehearsal `m3-rehearsal-adfa12`; the pipeline now starts the round itself, pauses for the lock and for approval (tested with a fake runtime, not yet with a live round) |
| **M4 Grow** | 20 locked synthetic tasks (14 train in `cases/`, 6 unseen in `holdout/`, 120 files in `CHECKSUMS`) | All 20 tasks validated; first real playbook change kept across both runtimes once 3 real failures trigger Advisor | **BENCHMARK DONE (20/20 validated)**; first kept dual-runtime upgrade pending Copilot login + real task trigger |
| **M5 Self-change** | `--target repo`, protected paths, review-doc update (section 3.4) | One change to the pipeline's own code goes from plan to a delivered branch | **DONE**: runs `20261224-161640-18080b` (skill documentation) and `20261224-163400-cd32af` (run IDs), both merged |
| **M6 Cost** | Lite runs, cheaper models, fewer agents (section 3.5) | The same two tasks cost less and pass the same checks | **DONE** (`94f665a`) |
| **Later** | Computer-use, Planner playbook improvement | After the first trusted dual-runtime kept change | **LATER** (out of current scope) |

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
| **Lite, passes first time:** Developer, Reviewer, Tester | 3 | 3 |
| **Quick worst case:** 3 + 3 fix tries | 3 + 6 = **9** | 3 + 9 = **12** |

- A fix try that stops at the Reviewer skips the Tester, so it costs less.
- The default step counts above apply to `--full`. A lite run is the last row.
- Script checks run first. The Reviewer runs only when they pass, the Tester only when the Reviewer passes.
- Each session has a spending cap (`--max-budget-usd` for Claude, `--max-ai-credits` for Copilot), and each task and each replay has a total cap.
- A replay runs each task once as a check, then 3 times only to compare a change. Each run is Developer, Reviewer and Tester, with no fixing.

| Comparing a change | Tasks | × versions | × runs | × sessions | Total |
|---|---|---|---|---|---|
| M3, one runtime | 5 | 2 (old, new) | 3 | 3 | **90** |
| M4, one runtime | 20 | 2 | 3 | 3 | **360** |
| M4, Claude Code and Copilot | 20 | 2 | 3 | 3 | **720** (360 each) |

- These are upper limits. The Tester runs only on tasks with a UI check, and re-runs for a one-task gain or a 2-of-3 task add a little.
- **Measured costs on `claude-sonnet-5` (recorded in M1b, M2, M3):**
  - Planned task with 1 fix round (5 sessions, 6 calls): **\$0.85**
  - `--quick` UI task passing first time (3 sessions, 3 calls): **\$0.46**
  - 10-example Reviewer + Tester calibration: **\$1.25**
  - 5-task single-shot baseline replay (`--runs 1`): **\$1.87** (~**\$0.37/task** single-shot, so a 20-task × 2-version × 3-run M4 comparison costs ~**\$45** on Claude Code).
  - Single Advisor proposal call: **\$0.09**

## 7. Limits

- Mini-ROLL uses a scripted stand-in for the LLM, so it does not show real LLM randomness (M2 3-run noise check on `claude-sonnet-5` showed 3/3 passes, 0% flip rate).
- Not yet tried live: a model call in Copilot CLI (including whether the proxy host list is complete for it), a full improvement round, calibration and replay under the tightened sandbox, and `/pipeline` typed in the VS Code windows.
- Replay compares only when the runtime's Reviewer and Tester calibration passed, stops at `--max-replay-usd`, re-runs a 2-of-3 task and a one-task gain, and requires every calibrated runtime to accept. Agent replies are saved in each run's `replies/` folder.
- Pipeline scores on Copilot come from the Copilot CLI, not Copilot Chat (4.1).
- Not re-reviewed: the last round of containment fixes.
- Accepted: a session can reach any localhost port; a process that detaches from its session survives, still sandboxed; agents cannot use shell heredocs inside the sandbox.
- Only synthetic data.

## 8. Setup & manual steps status

**Completed during M0–M4 implementation:**
1. **Done:** Renamed `pipeline-checks/qa-engineer` → `pipeline-checks/developer`.
2. **Done:** Updated `.claude/settings.json` (`pipeline-reviewer` deny rules, `sandbox.filesystem.denyWrite`, and `sandbox.excludedCommands`) and `.claude/hooks/guard-checks.sh` (narrowed per-segment guard tested by `tests/test_guard_checks.py`).
3. **Done:** Created canonical `pipeline/agents/pipeline-reviewer.md` and synced read-only copies to `.claude/` and `.github/`.
4. **Done:** Built, validated, and locked 20 synthetic past tasks (14 train in `pipeline-checks/developer/cases/`, 6 unseen in `pipeline-checks/developer/holdout/`) plus 10 calibration examples in `pipeline-checks/developer/calibration/`.
5. **Done:** Committed `pipeline-checks/developer/CHECKSUMS` (120 locked files verified).
6. **Done:** Updated `.claude/settings.local.json` and applied the narrowed guard hook.
7. **Done:** Synced all 16 runtime mappings across `.claude/` and `.github/` (`tools/sync_runtimes.py --check` passes).
8. **Done:** Verified hidden tests and reference solutions across all 20 check tasks (`tools/replay.py --validate-checks`) and ran M3 rehearsal.
9. **Done (local tooling):** Installed `uv` and created `~/.axon/envs/self-improving-agents` (Python 3.12.16, `pytest==8.3.5`, `ruff==0.9.10`, `playwright==1.51.0`).

**Still pending (requires your personal account login / GUI) — do these in order:**

1. **[command]** Sign in to the Copilot CLI: run `copilot` in your terminal, then type `/login` and follow its browser prompt.
2. **[command, shell-only]** Create a GitHub fine-grained personal access token with the `Copilot Requests` permission, then export it for the current shell session only — never write it to a file that gets committed (not `.env`, not a config file checked into git):
   ```
   export COPILOT_GITHUB_TOKEN=<paste the token here>
   ```
   This variable is read fresh from your shell each run; nothing in this repo persists it to disk.
3. **[command]** Run one real live task with `--runtime copilot` to confirm item 9 of the Progress tracker, e.g.:
   ```
   python3 tools/pipeline.py --runtime copilot --goal "<a small real goal>"
   ```
   and watch it reach `DONE` or a clean `STOPPED`.
4. **[command]** Install the plugin/kit built in `05-axon-pipeline-plugin-plan.md` (`tools/build_plugin.py`) into a separate real project (not this repo) and try it there, confirming item 8 of the Progress tracker with a live agent instead of the fake-runtime tests.
5. **[GUI]** Open that separate project in **VS Code** and run `/pipeline` from its chat panel, confirming the first half of item 10 of the Progress tracker.
6. **[GUI]** Open the same project in **VS Code Insiders** (a separate build from VS Code, so this is its own explicit check, not assumed identical to step 5) and run `/pipeline` from its chat panel, confirming the second half of item 10 of the Progress tracker.

**Optional, not required for the above:**
- **Optional CLI token for empty `CLAUDE_CONFIG_DIR`:** Claude pipeline runs already work out-of-the-box via Keychain OAuth + `sandbox-exec` project-slug isolation; run `claude setup-token` (`CLAUDE_CODE_OAUTH_TOKEN`) only if you also want a separate `CLAUDE_CONFIG_DIR`.
- **Optional PATH alias:** add `code-insiders` to `PATH` from VS Code Insiders (`Shell Command: Install 'code-insiders' command in PATH`) if you want to launch Insiders from a terminal.

## 9. Decisions (resolved before M0)

1. **Measure on both runtimes:** yes — playbook changes are replayed and gated on both Claude Code and Copilot.
2. **Agent file prefix:** `pipeline-` (`pipeline-planner`, `pipeline-analyzer`, `pipeline-developer`, `pipeline-reviewer`, `pipeline-tester`, `pipeline-advisor`), avoiding any clash with `~/.copilot/agents/reviewer.agent.md`.
3. **Start command name:** `/pipeline` (skill `pipeline/skills/pipeline/SKILL.md`), driving `tools/pipeline.py`.
