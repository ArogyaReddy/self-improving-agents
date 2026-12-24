# Review log: pipeline plan

History of the findings on the plan, `04-pipeline-plan.md`. Rows describe the plan as it was at the time. Where they differ, the plan applies. Section numbers in older rows refer to the plan.

**Old names in rounds 1 to 9:** `kit/` is now `pipeline/`, `axon-*` agents are `pipeline-*`, `exams/` is `pipeline-checks/`, `rejected/` is `pipeline-rejected-changes/`, `results/` is `pipeline-runs/`, and `--validate-exams` is `--validate-checks`.

## Round 1

A separate review session raised 30 findings. All are accepted. The fix differs from the suggested one in F1, F7, F12, F21 and F28.

**Checked here:** F18, F19 (hook run against test commands), F21, F22, F25 to F27 (read in the repo). The CLI options used in the fixes exist in the installed version. The rest follow from the plan text.

**Severity:** B = blocks GO, H = fix before the milestone that needs it, M = cleanup.

### Design gaps

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| F1 (B) | Nothing brings the change back to `practice-repo/` | The work is done and then lost | Separate temporary repo, result applied to a branch you merge. Not a worktree: a worktree would include the answers | M1 |
| F2 (B) | No acceptance criteria | Three agents guess three different targets | Criteria in a task file that you write (normal) or approve (big), same file to all three | M1b |
| F3 (B) | Sessions load your global hooks and CLAUDE.md | They already enforce good habits, which hides what a playbook change does | Isolated run profile (section 4), proven first | M1 |
| F4 (B) | No mechanism stops reading the answers | A Developer that can read them scores high without being better | `sandbox-exec` around the whole process (N1, N2). Tests copied in after the Developer exits | M1 proof, M2 |
| F5 (B) | Unclear how the old or new playbook reaches a session | The comparison could run the same version twice | Script injects the given path and records its hash | M1 |
| F6 (B) | No acceptance rule | "Yes or no" becomes gut feel | Rule restored in 3.2 | M3 |
| F7 (H) | Changes approved on 5 tasks, no hold-out | A rule that only memorised those tasks would go live | M3 is a rehearsal and keeps nothing. First kept change in M4, with 6 unseen tasks | M3, M4 |
| F8 (H) | Test failures get no kind | The most common failures never reach the Advisor | Scripts label them | M1 |
| F9 (H) | The trigger never resets | It would fire on every task after the third | Count since the last round, per version. Kinds listed in 3.2 | M3 |
| F10 (H) | The failing kind may not be in any past task | Replay cannot show an improvement | Triggering tasks become past tasks you lock | M3 |
| F11 (H) | Model not pinned | A model update moves the score on its own | Full model ID, recorded, new baseline on change | M2 |
| F12 (H) | One run cannot tell noise from gain | A lucky run gets approved | Pass rule in 3.2, 3 runs each for old and new | M2 |
| F13 (H) | Reviewer and QA not calibrated | Wrong labels trigger wrong changes and wrong scores | 10 labelled examples, 9 must agree | M2 |
| F14 (H) | No failure handling | A crash could be reported as Done | Fixed JSON, timeouts, every error ends as Stopped | M1 |
| F15 (M) | Revert leaves synced copies on the new version | Rollback appears to work but does not | Runs read `kit/`. Undo is revert then sync | M3 |
| F16 (M) | "12 sessions" is wrong | Cost estimates are off | Corrected counts in section 6, plus a task cap | Done in plan |
| F17 (M) | "Any software work" cannot be measured | Claims more than the score shows | Scope stated in section 1 | Done in plan |

### Locks and tools

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| F18 (B) | The guard hook can be bypassed (`rm -rf exams`, `cd` then delete, `find -delete`, `rsync`, redirect without space, overwriting the hook or settings) | A lock that can be skipped protects nothing | OS sandbox is the real lock: `sandbox-exec` for pipeline runs, `denyWrite` for your chat (N9). The hook is only a warning | M0, M2 |
| F19 (M) | The hook blocks harmless commands | It stops normal work, including testing it | Narrow it and add tests. You apply it, as the hook is protected | M0 |
| F20 (B) | Locks protect `evaluator`, rules say `reviewer` | The Reviewer is unprotected | Section 8, step 2 | M0 |
| F21 (H) | `CHECKSUMS` can be re-signed, and an empty exam verifies OK | Tampering or a missing exam goes unnoticed | `replay.py` compares the manifest with the committed one and fails with no cases. `checksum.py` is locked, so it stays unchanged | M2 |
| F22 (H) | Sync never removes deleted files, reports OK with 0 files, can overwrite reviewer copies | Old agents keep running and "in sync" means nothing | Delete orphans, fail on 0 files, never overwrite a reviewer copy without your flag | M0 |
| F23 (H) | Same agent file for Claude Code and Copilot | A read-only Reviewer may not be read-only there. VS Code also reads `.claude/agents`, so agents may show twice | Test before claiming parity, generate per-runtime files if needed. {NOT SURE: not tried in Copilot} | Later |
| F24 (H) | `claude -p` started from inside Claude Code may fail | `/run-task` might not work at all | Run the script from a terminal (section 4). Whether `/run-task` can start it is proven in M1. {NOT SURE: not tried} | M1a |

### Folders, names and docs

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| F25 (H) | `exams/developer` does not exist yet | The required check fails | Section 8, step 1. Update `settings.local.json` too | M0 |
| F26 (H) | Instructions describe agents that do not exist | A session may act as if they do | Mark them as planned | M0 |
| F27 (H) | A "drafted Reviewer" does not exist | A step that cannot be done | Writing it is an M1 item (section 8, step 3) | Done in plan |
| F28 (M) | "Blind grader" versus reviewing real tasks | Two definitions of one role | It does both: reviews real tasks, and grades blind in replay, as in your A/B picture | Done in plan |
| F29 (M) | Docs 01 to 03 show other designs, doc 03 says APPROVED | Someone builds from the wrong doc | Mark doc 03 superseded, `README.md` names the current doc | M0 |
| F30 (M) | No test folder, project file or pinned versions | "Failing test first" cannot be followed | `pyproject.toml` (pytest, ruff, Playwright) and `tests/` | M0 |

## Round 2

The section 9 answers were checked again. F1, F4, F10, F18, F19, F24, F25 and F30 were incomplete, and are closed by the rows below.

**Checked here:** the nested `sandbox-exec` failure (run). That the built-in sandbox covers Bash only comes from search summaries of the Claude Code docs, not the full pages.

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| N1 (B) | A Bash sandbox does not stop the Read and Grep tools, so F4 stayed open | The Developer could still open the answers | Sandbox the whole process, plus deny rules | M1a |
| N2 (B) | Earlier transcripts and memory in `~/.claude` can hold answers and leak between runs | A later run could read the answer from an earlier one | New config folder per task, auto memory off, `~/.claude` denied | M1 |
| N3 (B) | The profile denies the project folder, but the Advisor must read findings and write a copy there | The Advisor could not work at all | Script copies files in and out | M3 |
| N4 (B) | No base commit saved, so a task cannot be replayed (F10) | A past task has no starting point | Save base commit and diff | M1 |
| N5 (H) | Nobody wrote the hidden tests for triggering tasks, and the flow went straight to the Advisor | Past tasks would have no checked answers | Planner drafts, you check, move and lock | M3 |
| N6 (H) | QA could change the code that gets delivered | You would merge code the Developer did not write | Diff taken first, checkers use copies | M1 |
| N7 (H) | The Developer could weaken tests to pass | A pass would mean nothing | Base-commit tests also run, scope check defined | M1 |
| N8 (H) | M3 rule needs a hold-out that arrives in M4 | M3 could never be completed | Skipped in M3, stated | M3 |
| N9 (H) | The sandbox in F18 did not cover your normal chat | A normal chat could still change locked files | `denyWrite` in settings (section 8). F21 also relies on this | M0 |
| N10 (M) | Steps for F19 and F25 missing from section 8, Playwright CLI not pinned by `pyproject.toml` | Setup would stop halfway, and QA versions could drift | Steps 6 to 8 added, `package.json` pin | M0 |
| N11 (B) | The sandbox denies the project folder, where the tools would be installed | Tests, lint and the QA browser would not run | Install the pinned tools outside the project folder | M0, M1 proof |
| N12 (B) | Sandboxes cannot be nested (run: "Operation not permitted"), but Claude's Bash sandbox and the browser each start one | Commands or QA could fail on the first run | Switch both off inside `sandbox-exec` and prove it | M1a |
| N13 (H) | One config folder per task is shared by Developer, Reviewer and QA | Checkers could read the Developer's reasoning, so they are not independent or blind | One config folder per session | M1 |
| N14 (H) | A script that uses no tokens cannot write hidden tests | Step N5 could not be done | The Planner writes them, you check, and they must fail before and pass after | M3 |
| N15 (M) | Nobody was assigned to draft acceptance criteria | An unplanned session, and cost counts that are too low | You write them for a normal task, the Planner for a big one. Counted in section 6 | M1b |

## Round 3: planning layer

You asked for planning and plan review in the pipeline, with a normal task at no more than 3 sessions. A Planner replaces the Drafter named in section 10. The plan was then read through step by step, which found P4 to P8. Where sections 9 and 10 differ from sections 1 to 8, sections 1 to 8 apply.

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| P1 (B) | Nothing checked a plan before it was built | A wrong plan is built and approved as if right | Planner and Plan Reviewer for big tasks (3.2) | M1b |
| P2 (H) | A reviewer can always find one more thing | Planning never ends and tokens are wasted | Blockers only, one fix round, then you decide | M1b |
| P3 (H) | Five sessions on every task costs too much | Small work would be expensive | Planning only when you choose `--plan`, so normal tasks stay at 3 | M1b |
| P4 (B) | The baseline needed a calibrated Reviewer one milestone before calibration | M2 could not be finished | Calibration moved to M2 | M2 |
| P5 (B) | No step said where drafted past tasks go, and agents may not write them into the locked folder | Past tasks could not be created | Drafts go to `drafts/past-tasks/`, you move and lock them | M2 |
| P6 (H) | A script waiting for your answer cannot be driven from a chat | GO and yes or no could hang or be skipped | Save state, exit, `--continue` | M1b |
| P7 (H) | Two risks had no proof step: global setup absent, and starting from `/run-task` | A design that does not work is found late | Both added to M1a, before anything is built | M1a |
| P8 (M) | Uncommitted work in `practice-repo/` would be left out of the copy | The result would not apply to what you see | The script refuses to start | M1b |
| P9 (H) | Planning was opt-in, so it was skipped unless you remembered it | Weak planning is the problem it was added for | Planning is the default, `--quick` skips it. Replaces the choice in P3: the default is 5 sessions, quick is 3 | M1b |

## Round 4: review before GO, and Copilot

A review checked the plan against the repo and the installed Claude Code CLI (2.1.197). The plan was ready for M0 and M1a. It found four gaps for later milestones and some smaller items. You then asked for Copilot, the Claude Code extension in VS Code, and VS Code Insiders to be covered too (R1).

**Checked here:** the cost counts (worked out again), every CLI option named in section 4 (in `claude --help`), `--bare` and `setup-token` (in `claude --help`), the system Python version (3.9.6), `uv`, Copilot CLI and `code-insiders` not on PATH, and the Claude Code extension installed for VS Code and VS Code Insiders. Copilot CLI options are not checked, because it is not installed.

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| G1 (H) | "Base-commit tests must also pass" conflicts with a task that is meant to change behaviour | Real enhancements would always end as Stopped | The task file lists tests expected to change, with a reason, and you approve them at GO. Any other base test failure goes back to the Developer (3.1) | M1b |
| G2 (H) | A past task needs tests that "pass on an accepted solution", but a Stopped triggering task has none | The tasks that trigger improvement might not become past tasks | Reference solution: the merged diff, or one you write or approve. Otherwise the task is dropped, and the Advisor does not run if its kind is left with no past task (3.3) | M3 |
| G3 (H) | "No task that passed now fails", with all 3 runs required, is too strict for real randomness | One unlucky run would block almost every change | Regression is defined as 3 of 3 old and at most 1 of 3 new. A 2-of-3 task is run 3 more times. M2 measures noise and the rule is revisited (3.3) | M2, M3 |
| G4 (M) | M4 replay cost not stated | The plan implied about 90 sessions, but M4 is up to 360 per runtime | Table in section 6, and a cost figure from M2 before M4 starts | M4 |
| S1 (M) | Login with a new config folder had no concrete option | M1a would start with a guess | Try `claude setup-token` with `CLAUDE_CODE_OAUTH_TOKEN`, or `--bare` with an API key (section 4) | M1a |
| S2 (H) | The `sandbox-exec` profile did not mention network | QA could not reach the app, or a session could reach anything | Allow only the model provider and localhost. `sandbox-exec` deprecation noted as a risk | M1a |
| S3 (H) | Playbook and agent files are in the denied project folder | A session could not read its own instructions | The script reads them and passes them in as text | M1b |
| S4 (M) | The temporary repo has no `practice-repo/` prefix | The diff would not apply here | `git apply --directory=practice-repo` (3.1) | M1b |
| S5 (M) | `.gitignore` lacked `settings.local.json`, `.cc-writes/` and `drafts/` | Local or draft files could be committed in the first commit | Added to M0 | M0 |
| S6 (M) | Which kind a script failure gets, and whether the replay Reviewer sees hidden tests, were not stated | Issue counts and blind grading could differ between runs | Labels listed in 3.3. The replay Reviewer does not see hidden tests | M1b, M2 |
| S7 (M) | Only the system Python 3.9.6 is installed, and no `uv` | "Python version" in M0 had no concrete choice | Python 3.12 in a `uv` environment outside the project. You install `uv` (section 8, step 9) | M0 |
| R1 (B) | The pipeline was built for Claude Code only, with Copilot under "Later". You need Copilot, the Claude Code extension in VS Code, and VS Code Insiders | The kit would not work where you use it | Section 4.1: one `kit/` source, per-runtime files, a runtime adapter (`claude -p`, `copilot -p`), `--runtime`, scores per runtime, a change kept only if it passes on every runtime in use. M1a proves both, M1b builds Claude Code, M1c adds Copilot. Replaces the "Later" in F23 | M1a, M1c |

## Round 5: Copilot CLI checked

You installed the Copilot CLI. Its help (version 1.0.129) was read in full, and the login was checked with a new and with the default config folder. No model call was made, because the CLI is not logged in. Round 4 said Copilot had no cost cap. That was wrong: `--max-ai-credits` exists.

**Checked here:** every Copilot option and variable named in section 4.1 (in `copilot --help` and `copilot help environment`, `agents`, `skills`, `config`, `limits`, `sandbox`, `permissions`, `commands`), "not logged in" for both a new and the default `COPILOT_HOME` (run), the personal agents in `~/.copilot/agents/`, and the skill folders in `~/.agents`, `~/.claude` and `~/.copilot`.

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| C1 (H) | A new `COPILOT_HOME` has no login (tried) | Isolated Copilot runs could not start | Token in `COPILOT_GITHUB_TOKEN`. You make it (section 8, step 9) | M1a |
| C2 (H) | Copilot has no `--agents` or `--append-system-prompt` | The adapter could not pass in the instructions | The script writes the agent file into the session's `COPILOT_HOME/agents/` and starts it with `--agent` | M1c |
| C3 (H) | Copilot memory belongs to the GitHub account, so a new `COPILOT_HOME` does not isolate it | Answers could leak between runs through memory | Memory off, plus `--excluded-tools=store_memory,vote_memory` | M1c |
| C4 (H) | Copilot also reads `~/.agents/skills/` unless `COPILOT_HOME` is set elsewhere | Your personal skills would shape the run | New `COPILOT_HOME`, and `~/.agents` denied in the profile | M1a |
| C5 (H) | Both CLIs update themselves | A score could change with no playbook change | Updates off for pipeline runs, CLI version saved, new version means new baseline | M1b |
| C6 (H) | Your personal `~/.copilot/agents/reviewer.agent.md` wins over the project's `reviewer` | Using Copilot by hand would run the wrong Reviewer | Open decision 2 in section 9 (recommended: prefix the kit's agent names) | M0 |
| C7 (M) | Copilot also reads `.claude/agents`, `.claude/skills` and `.claude/commands` | Agents could show twice, or the wrong format could load | Same names in both folders, so `.github/` wins | M1c |
| C8 (M) | In `-p` mode Copilot denies any tool with no allow rule | Sessions would fail quietly | `--allow-tool` and `--deny-tool` rules per role, `--available-tools` for Reviewer and QA | M1c |
| C9 (M) | Round 4 said Copilot had no cost cap | Wrong fact in the plan | `--max-ai-credits` and `--usage-output-file` in sections 4.1 and 6 | Done in plan |

## Round 6: role names

You renamed two roles so the names follow one pattern: Planner, Analyzer, Developer, Reviewer, Tester, Advisor, Manager. In this log, "Plan Reviewer" means the Analyzer and "QA" means the Tester. The plan uses the new names everywhere.

| ID | Finding | Why it matters | Solution | When |
|---|---|---|---|---|
| N16 (M) | "Plan Reviewer" and "QA" did not follow the other role names | Two names for one role cause mix-ups in files, prompts and findings | Renamed to Analyzer and Tester in the plan. Agent files are `analyzer` and `tester`. `CLAUDE.md` and the Copilot instructions change in M0 | M0 |

## Round 7: decisions resolved and GO for M0

You resolved the three open decisions in section 9 and gave GO to start M0:
- Agent files use the `axon-` prefix (`axon-planner`, `axon-analyzer`, `axon-developer`, `axon-reviewer`, `axon-tester`, `axon-advisor`), and section 2 now includes the full agents-and-skills mapping table.
- Playbook changes are measured and gated on both Claude Code and Copilot.
- The start command is `/pipeline` (driving `tools/pipeline.py`), with `--continue <run-id> --yes|--no` documented for Manager pauses.

## Round 8: M1a empirical proofs

Every M1a proof was executed on this Mac and codified in `tools/sandbox_profile.py` and `tests/test_sandbox_profile.py`:
- **Claude login + isolation:** an empty `CLAUDE_CONFIG_DIR` returns `Not logged in` unless `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` is set. Keeping Keychain OAuth active while passing `--setting-sources ""`, `--strict-mcp-config`, `--settings '{"sandbox":{"enabled":false}}'`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `DISABLE_AUTOUPDATER=1`, and denying `~/.claude/{skills,agents,plugins,commands,.arog,settings.json,projects}` in `sandbox-exec` (allowing only `~/.claude/projects/<this-session-cwd-slug>`) works immediately with `claude -p` and `claude --resume` (`claude-sonnet-5`), with global skills/plugins/hooks absent and both `Read` and `Bash` blocked (`EPERM`) from reading the project folder and `exams/`.
- **Network restriction:** `(deny network-outbound)` + `(allow network-outbound (remote ip "localhost:*") (remote tcp "*:443") (remote unix-socket))` blocks non-443 outbound ports (`PermissionError`) while allowing HTTPS model calls and localhost QA traffic.
- **Browser inside `sandbox-exec`:** Playwright launching system Chrome (`channel="chrome"`, `--no-sandbox`) inside `sandbox-exec` reached a local Python HTTP server and read DOM text (`exit=0`).
- **Starting `/pipeline` inside Claude Code:** adding `tools/pipeline.py` and `tools/replay.py` to `sandbox.excludedCommands` in `.claude/settings.json` allows `/pipeline` inside Claude Code (terminal, VS Code, VS Code Insiders) to invoke `sandbox-exec` cleanly (`NESTED_SANDBOX_EXEC_OK`).
- **Copilot CLI:** `copilot --version` and `copilot -p` with `COPILOT_HOME` launch cleanly inside `sandbox-exec`, and report the authentication prompt until `copilot /login` or `COPILOT_GITHUB_TOKEN` is completed.

## Round 9: M1b, M1c, M2, M3 and M4 build & live verification

- **M1b & M1c:** Built synthetic Mini-ROLL (`practice-repo/`), all six `axon-*` canonical agents, `developer-playbook/SKILL.md`, `/pipeline` (`pipeline/SKILL.md`), per-runtime read-only frontmatter rendering in `tools/sync_runtimes.py`, and the full pipeline orchestrator (`tools/pipeline.py`, `tools/runtimes.py`, `tools/workspace_checks.py`, `tools/schemas.py`). Ran a live planned task (`20261224-045545-36c264`, $0.8538, 6 calls including a real Try-1 `uv.lock` out-of-scope fix round resuming the same Developer session) and a live `--quick` UI task (`20261224-045818-79b641`, $0.4628, 3 calls with Playwright headless Chrome), merging both onto `main`. Verified `--runtime copilot` cleanly halts as `STOPPED (copilot_not_authenticated)` until GitHub login.
- **M2:** Built `tools/replay.py`, 5 past tasks, and 10 hand-labelled Reviewer/Tester calibration examples. Calibration initially hit 8/10 because `axon-reviewer` caught missing unit tests in two reference patches; adding those unit tests brought calibration to **10/10 (100% agreement)** with `axon-reviewer` untouched. Live 5-task Claude baseline scored **5/5** ($1.8735, ~$0.37/task single-shot) and the 3-run noise check scored **3/3** (0% flip rate).
- **M3:** Built `tools/improve.py` (3-task issue trigger per playbook hash, G2 Stopped-task drop rule, isolated Advisor workspace without hold-out, acceptance/regression gate, and `rejected/developer.md` logger) and ran live rehearsal `m3-rehearsal-adfa12` (`axon-advisor` proposed a generalizable out-of-scope tool-artifact cleanup rule at $0.091; blind replay scored 5/5 -> 5/5 with 0 regressions and logged the non-gaining candidate in `rejected/developer.md`).
- **M4:** Expanded `exams/developer/` to **20 validated synthetic tasks** (14 train in `cases/` + 6 unseen hold-out in `holdout/`, 120 files locked in `CHECKSUMS`), all passing `tools/replay.py --validate-exams` and `--prove-isolation`. Full 720-session dual-runtime keeping run awaits your `copilot /login` + `COPILOT_GITHUB_TOKEN` and approval of the ~$45/runtime 3-run M4 budget measured in M2.

## Round 10: review of the implemented pipeline

The finished pipeline was reviewed against the plan and run. 20 findings, all fixed with tests (commit `7470983`).

| ID | Severity | Finding |
|---|---|---|
| ISS-0001 | high | The Developer could not edit files when `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` was set globally |
| ISS-0002 | high | The improvement loop was not wired: no past-task drafting, Advisor run or approval pause outside `--rehearse` |
| ISS-0003 | critical | Developer-written code could read the locked answers, because checks ran unsandboxed |
| ISS-0004 | critical | The agent sandbox allowed writes outside the workspace, any HTTPS host and reading private files |
| ISS-0005 | high | The scope check missed renames, and a Developer `git commit` gave an empty diff |
| ISS-0006 | high | `expected_test_changes` ignored full test IDs, and the name `test` disabled every base test |
| ISS-0007 | medium | Login and infrastructure failures counted as `script-failure` |
| ISS-0008 | medium | Hidden-test drafting failed intermittently and drafts were not validated |
| ISS-0009 | medium | Some plan rules were not implemented (re-runs, replay cost cap, calibration before compare) |
| ISS-0010 | medium | A sandbox exclusion pattern may have been too wide (not verified) |
| ISS-0011 | low | The chat page scrolled sideways on a narrow screen |
| ISS-0017 | high | `/pipeline` ran the system Python 3.9.6, which cannot run the pipeline |
| ISS-0018 | high | `/pipeline` could only change `practice-repo/` |
| ISS-0019 | medium | The pipeline did not keep its review doc up to date |
| ISS-0020 | critical | Containment holes: a `.GIT` folder or swapped work folder gave host access, secrets reached checks, the check gate could be bypassed |

## Round 11: names

You asked for clearer names (ISS-0012 to ISS-0016). The new names are listed at the top of this log.

## Round 12: the pipeline changes itself

`--target repo` was added (plan 3.4). Two real runs delivered branches that you merged: `20261224-161640-18080b` (document the option) and `20261224-163400-cd32af` (local 12-hour run IDs).

## Round 13: cost

You asked for much lower cost and no manual steps (ISS-0021). `--goal` became a lite run (plan 3.5): no Planner or Analyzer, Haiku first, low effort, Tester only for web page changes. Measured, one run each: $1.07 to $0.10 and $2.28 to $0.19. A first attempt failed because an empty `scope_paths` was shown to Haiku, which read it as "no files allowed"; fixed. Commit `94f665a`.
