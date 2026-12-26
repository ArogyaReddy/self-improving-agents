# Plan: the pipeline as the `axon-pipeline` Claude Code plugin

**Status (2026-12-24):** Design only. No code, config or tooling in this repository changes for
this document. It plans turning this repo's pipeline into a reusable Claude Code plugin,
`axon-pipeline`, that runs unattended on other (TypeScript/Python) target repositories, keeping
the Planner/Analyzer/Developer/Reviewer/Tester/Advisor/Manager roles from doc 04. Every claim
below names a real file, function or constant in this repo as it exists today. Anything about the
axon marketplace repo, a work Mac, or any target repository is marked an **open question**, not
asserted as fact.

## 1. Decisions already made

The Manager has already decided five things. The rest of this document assumes them and does not
re-argue them:

1. **Multi-machine, one tool.** `axon-pipeline` runs on several machines: personal Macs signed in
   to a Claude subscription, and a work Mac that authenticates through AWS Bedrock. One codebase,
   two credential paths.
2. **Target stack.** Target repositories are TypeScript and Python, on AWS, using Aurora DSQL,
   GraphQL, CloudWatch, OpenAPI-defined actions, conversation-event services, Arize, and local LLM
   models. This is wider than Mini-ROLL's synthetic Python-only app (doc 04 section 1).
3. **Where it lives.** `axon-pipeline` is a Claude Code plugin inside a separate axon marketplace
   repo, beside `axon-core` (skills `plan-feature`, `understand`, `tdd`, `verify`; agents
   `reviewer`, `verifier`), `axon-guard` (hooks and the `axon-verify` command), `axon-qa`,
   `axon-learn`, `axon-adp` and `axon-observe`.
4. **Per-project check config.** Each target repository carries a `.axon/config.json` holding its
   verify commands (lint, test, build — the per-project equivalent of this repo's hardcoded
   `PYTEST_CMD`/`RUFF_BIN`).
5. **Per-project storage.** Run records, benchmarks and playbooks live under
   `~/.axon/pipeline/<project>/` on the machine where the run happened — no cross-machine sync.

## 2. What is reused unchanged

- **The role set and `pipeline-` naming convention.** `pipeline/agents/pipeline-planner.md`,
  `pipeline-analyzer.md`, `pipeline-developer.md`, `pipeline-reviewer.md`, `pipeline-tester.md`,
  `pipeline-advisor.md`, and the Manager-as-human role (doc 04 section 2), including the prefix
  rule that keeps personal agents like `~/.copilot/agents/reviewer.agent.md` from overriding the
  kit (doc 04 section 4.1).
- **The orchestrator flow and retry/stop rules.** `tools/pipeline.py`'s lite/full/quick modes,
  `MAX_FIX_TRIES = 3`, and the `state.json`-backed pause-and-`--continue` checkpoints (Manager
  GO, task lock, accept/reject) described in doc 04 section 3.1.
- **Isolated-session mechanics.** `tools/workspace_checks.py`'s temporary-git-repo isolation
  (the functions that create the throwaway practice copy, deliver the Developer's diff onto a
  fresh branch via a temporary git index so no file in the real repo — including locked
  answers — is ever written to disk), and `run_confined`/`build_check_profile` for sandboxed
  script checks.
- **Findings shape.** The JSON-schema-validated findings and issue-kind taxonomy in
  `tools/schemas.py` and the fixed vocabulary used by Analyzer/Reviewer/Tester (`missed-requirement`,
  `broke-existing`, `stale-state`, `wrong-action`, `missing-confirmation`, `made-up-answer`,
  `test-gap`, `ui-defect`, `script-failure`, `other` — doc 04 section 3.3).
- **The Advisor's improvement mechanics.** `tools/improve.py`'s `evaluate_trigger_status`
  (3-tasks-of-one-kind trigger counting), `should_run_advisor_for_kind` (the G2 Stopped-task
  gate), `start_improvement_round`, `_propose_and_replay`, and `append_rejected_log` — the shape
  of trigger-counting, replay, the acceptance rule and the rejected-changes log carries over
  unchanged.
- **The general shape (not the literal host/path lists) of sandboxing and egress.**
  `tools/sandbox_profile.py`'s `sandbox-exec` profile builder (`build_check_profile`,
  `build_clean_env`, `run_sandboxed`) and `tools/egress_proxy.py`'s CONNECT-proxy allowlist
  pattern (`EgressProxy`, `host_allowed`) — the mechanism of "deny-by-default, allow only named
  hosts/paths" stays; the specific host tuples and path roots do not (section 4).
- **The adapter pattern.** `tools/runtimes.py`'s model-pinning (`--model` with a full ID) and
  per-session budget mechanics (`--max-budget-usd` / `--max-ai-credits`) generalize directly; only
  the credential/egress branch inside `ClaudeAdapter.run_role` needs a Bedrock case (section 6).

## 3. What must change

Each item below names the exact Mini-ROLL/single-repo assumption baked into a real file today.

- **`tools/prompts.py`** — `REPO_CONTEXT` is the literal string "This task changes the pipeline's
  own code (tools/, tests/, pipeline/, docs/), not the Mini-ROLL app...", and every prompt
  function (`planner_prompt`, `developer_prompt`, `tester_prompt`) branches on `target ==
  "practice"` vs `"repo"` with hardcoded references to `mini_roll/` and `tests/test_mini_roll.py`.
  For an arbitrary target repo these must become data read from that repo (e.g. its own
  `.axon/config.json` and README) instead of a fixed string.
- **`pipeline/skills/developer-playbook/SKILL.md`** — step 1 reads "Read `mini_roll/data.py`,
  `mini_roll/actions.py`, `mini_roll/engine.py`, `mini_roll/server.py`, and `tests/test_mini_roll.py`
  to understand existing patterns." This must become "read whatever this target repo's own
  layout is" rather than a named Mini-ROLL file list.
- **`pipeline/agents/pipeline-developer.md`** — its `description` frontmatter says "Implements and
  fixes Python and web UI changes in Mini-ROLL following the Developer Playbook and strict task
  scope." The Mini-ROLL reference must be generalized to "the target repository."
- **`pipeline/agents/pipeline-planner.md`** — line 11, "Read the current Mini-ROLL files in the
  workspace (`mini_roll/`, `tests/`) before proposing anything," and its `scope_paths` guidance
  names `tests/test_mini_roll.py` explicitly. Both must become repo-agnostic discovery
  instructions.
- **`tools/pipeline.py`** — `RISKY_PATHS` hardcodes `"mini_roll/data.py"` alongside this repo's
  own core tool files; `WEB_SUFFIXES = (".html", ".css", ".js")` and `changes_web_page()`
  special-case `mini_roll/server.py`; `DOCS_WANTED` and `lite_task()` assume a single-repo doc
  layout. These need to read risky-path and web-page rules from the target repo's own config
  rather than from constants naming Mini-ROLL.
- **`tools/workspace_checks.py`** — `PYTEST_CMD = [PYTHON_BIN, "-m", "pytest", "-q"]` and
  `RUFF_BIN` are hardcoded Python tool invocations; `EDITABLE_TOP` and `PROTECTED_STEMS` name
  this repo's own tool files (`tools/checksum`, `tools/decide`, `tools/sandbox_profile`,
  `tools/egress_proxy`, `tools/workspace_checks`, `tools/interpreter`, `tools/sync_runtimes`,
  `tools/__init__`, `tests/test_hardening`, `tests/test_sandbox_profile`, `tests/support`); base
  tests are discovered by a literal `(base_practice_dir / "tests").rglob("test_*.py")` glob. None
  of this generalizes to a TypeScript repo with no `pytest`/`ruff` and a different protected-file
  set (section 5).
- **`tools/sandbox_profile.py`** — `ENV_ROOT = Path.home() / ".axon" / "envs" /
  "self-improving-agents"` is pinned to this repo's single `uv`-managed Python 3.12 environment;
  `MODEL_AUTH_VARS` and `SECRET_NAME`'s scrubbing inside `build_clean_env` assume only Claude/
  Copilot auth variables exist (section 6).
- **`tools/egress_proxy.py`** — `CLAUDE_HOSTS` and `COPILOT_HOSTS` are literal host tuples
  (`api.anthropic.com`, `console.anthropic.com`, `platform.claude.com`, `claude.ai`, and
  `github.com`, `api.github.com`, `.githubcopilot.com`) with no Bedrock entry (section 6).
- **`tools/runtimes.py`** — `ClaudeAdapter.run_role` always opens `EgressProxy(CLAUDE_HOSTS,
  _upstream_proxy())` (line ~249) and its only auth branch checks
  `os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY")` (line ~232)
  to decide whether to set an empty `CLAUDE_CONFIG_DIR`; there is no Bedrock host list and no
  AWS-credential branch (section 6).
- **The in-repo `pipeline-checks/`, `pipeline-runs/` and `pipeline-rejected-changes/` folders** —
  these are per-repo, committed-to-this-repo storage. Decision 5 (section 1) replaces them with
  `~/.axon/pipeline/<project>/`, outside any target repo's own git history.
- **`.claude/settings.json` and `.claude/hooks/guard-checks.sh`** — the deny rules and the
  `LOCKED_TOKEN_RE` guard pattern name this repo's own locked files by path
  (`pipeline-checks/**`, `tools/decide.py`, `tools/checksum.py`,
  `pipeline/agents/pipeline-reviewer.md` and its runtime copies). A plugin running against an
  external target repo needs an analogous, but target-repo-relative, protected-file mechanism
  (section 7).

## 4. Language-independent process vs. per-project check commands

The parts of the pipeline that are genuinely language-independent are the orchestration logic in
`tools/pipeline.py` (role order, `MAX_FIX_TRIES`, pause/continue state), the isolation and
delivery mechanics in `tools/workspace_checks.py`, and the findings schema in
`tools/schemas.py` — none of these inspect source code, they only run commands and read JSON.

What is *not* language-independent is `PYTEST_CMD`/`RUFF_BIN` in `tools/workspace_checks.py`:
these are Python-specific binaries invoked unconditionally. Per decision 4 (section 1), these
must become commands read from the target repo's `.axon/config.json` verify commands (e.g. a
`test` command and a `lint` command, run the same way `run_confined` already runs `PYTEST_CMD`
today). A TypeScript repository has no `ruff` or `pytest` to fall back to. axon already defines this
contract and the runner should match it: `axon-verify` (in `axon-guard`) runs
`verify.commands` from `.axon/config.json`, otherwise the `package.json` scripts `lint`,
`typecheck` and `test`, and **fails** when neither exists. A run with no checks must never pass.

## 5. Offline checks without cloud credentials

`tools/workspace_checks.py`'s `run_confined` (building its profile via
`build_check_profile` in `tools/sandbox_profile.py`) already runs agent-written code with no
secrets and a `sandbox-exec` profile that only allows `network-outbound` to `localhost:*` — this
is the "stricter profile with no internet" that doc 04 section 4 describes for script checks, as
opposed to the agent session profile. This pattern generalizes directly: a target repo's verify
commands (section 4) run inside the same kind of no-credential, localhost-only sandbox, regardless
of which language or build tool they invoke.

This is a distinct sandbox from the **agent session** sandbox. An agent session (Planner,
Developer, Reviewer, Tester, Advisor) needs outbound access to the model provider and needs
model-provider credentials (`build_clean_env`'s `MODEL_AUTH_VARS` allowlist) to even start.
Script checks need neither. Conflating the two would either over-grant checks network access they
don't need, or starve agent sessions of the egress they require — the plan keeps them separate,
as this repo already does.

## 6. Bedrock auth, egress and sandbox reads

Decision 1 (section 1) requires a work Mac running `axon-pipeline` against AWS Bedrock instead of
the Claude API. Three concrete gaps in this repo's current code must be closed, and one must be
watched:

- **`tools/sandbox_profile.py`'s `build_clean_env` would scrub AWS credentials.**
  `SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|_KEY$|APIKEY)", re.IGNORECASE)`
  matches `AWS_SECRET_ACCESS_KEY` (ends in `_KEY`, and also contains `SECRET`), so under today's
  code that variable would be stripped from the agent session's environment unless it is added to
  the `MODEL_AUTH_VARS` allowlist (or an equivalent AWS-credential allowlist) the same way
  `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN` and `COPILOT_GITHUB_TOKEN` already are.
- **`tools/egress_proxy.py`'s `CLAUDE_HOSTS` has no Bedrock runtime host entry.** The Bedrock
  runtime endpoint (e.g. a `bedrock-runtime.<region>.amazonaws.com`-shaped host) is not in the
  tuple, so a Bedrock-mode session would have nowhere to connect through the proxy. The exact
  region(s) and endpoint host(s) are an open question (section 11), not invented here.
- **`tools/runtimes.py`'s `ClaudeAdapter.run_role` always opens `EgressProxy(CLAUDE_HOSTS,
  _upstream_proxy())` and only branches `CLAUDE_CONFIG_DIR` handling on
  `CLAUDE_CODE_OAUTH_TOKEN`/`ANTHROPIC_API_KEY`.** It has no Bedrock-aware host list and no
  AWS-credential branch (e.g. checking for `AWS_PROFILE`, `AWS_ACCESS_KEY_ID`/
  `AWS_SECRET_ACCESS_KEY`, or an SSO session) alongside its existing OAuth/API-key check. Both
  need a Bedrock case before a work-Mac run can start.
- **`sandbox_profile.py`'s `allow_read` list** (built in the profile that denies reads outside
  named roots) would need additions for whatever AWS credential/config/SSO-cache files the
  Bedrock SDK needs to read on that Mac (e.g. under `~/.aws/`) — the exact files depend on the
  work Mac's authentication mechanism, which is an open question (section 11).

As in section 5, this is squarely an **agent-session** concern — the egress proxy, host
allowlist, and credential environment variables all apply to the Claude Code CLI process that the
adapter starts, not to the separate, still-offline script-check sandbox (`run_confined`/
`build_check_profile`), which needs no model-provider credentials or egress at all.

## 7. Protected files requiring a human-supervised session

This repo already has a locked set that no agent run — and no unattended automation — may touch:
`pipeline/agents/pipeline-reviewer.md` (and its synced runtime copies), `tools/checksum.py`,
`tools/decide.py`, and the corresponding deny rules in `.claude/settings.json`
(`permissions.deny` and `sandbox.filesystem.denyWrite`), enforced in depth by
`.claude/hooks/guard-checks.sh`'s `LOCKED_TOKEN_RE` reminder guard and by
`tools/workspace_checks.py`'s `PROTECTED_STEMS`/`is_protected()` scope check. This is the existing
precedent for "some files are only ever changed in a session where a human is directly
supervising, never by an unattended run."

The analogous axon-pipeline files that must fall in the same category:

- **`axon-pipeline`'s own Reviewer and verifier agent/skill definitions** (the plugin's equivalent
  of `pipeline-reviewer.md` and of whatever grading logic the `axon-core` `verifier` agent
  contributes) — an unattended run must not be able to loosen its own grader.
- **Its checksum/benchmark-lock tool** (the plugin's equivalent of `tools/checksum.py` and
  `tools/decide.py`) — the tool that proves a locked past-task benchmark has not been tampered
  with must itself be unchangeable by the thing it checks.
- **Each target repo's `.axon/config.json` verify commands** (decision 4, section 1) — since
  these commands define what "passing" means for that project, an unattended Developer/Advisor
  run must never be the one to edit them; only a human-supervised session may change what a
  target repo's checks run.

## 8. How each role works on an unfamiliar repo

`pipeline/agents/pipeline-planner.md` already has a "read the workspace before proposing anything"
habit (line 11, today pointed at `mini_roll/`). Every role below generalizes that same
discovery-first behavior to a repo axon-pipeline has never seen:

- **Planner** reads the target repo's `.axon/config.json`, its own README/docs, and its existing
  test/lint conventions before writing `scope_paths` or acceptance criteria — the same way it
  reads `mini_roll/` today, but with no assumption about what it will find.
- **Analyzer** checks the Planner's assumptions against what `.axon/config.json` actually
  contains (e.g. does a cited verify command exist) rather than against fixed Mini-ROLL knowledge.
- **Developer** follows the target repo's own playbook/skill file (the generalized
  `developer-playbook/SKILL.md` of section 3) and the target repo's own coding conventions, not
  this repo's Python/`mini_roll` idioms.
- **Reviewer** grades against the task specification and diff exactly as `tools/prompts.py`'s
  `reviewer_prompt` does today — this needs no repo-specific knowledge, since it already treats
  the spec and diff as self-contained input.
  **Tester** exercises the target repo's own verify/run commands instead of Mini-ROLL's
  `python -m mini_roll.server` (section 9's open question covers non-web services specifically).
- **Advisor** proposes changes only to the target repo's own playbook copy under
  `~/.axon/pipeline/<project>/` (decision 5), never to another project's playbook.
- **Manager (the human)** still gives GO and merges, but now also approves the one-time discovery
  step (e.g. confirming the Planner's reading of `.axon/config.json` is correct) before the first
  run against a brand-new target repo.

## 9. Improvement loop and benchmark per project

Per decision 5 (section 1), everything `tools/improve.py` does — `evaluate_trigger_status`'s
3-tasks-of-one-kind counting, `should_run_advisor_for_kind`'s G2 Stopped-task gate,
`start_improvement_round`'s past-task drafting and lock, `_propose_and_replay`'s replay and
acceptance-rule check, `append_rejected_log`'s rejection log — carries over **unchanged in
shape**, but scoped to a single project's own run history under `~/.axon/pipeline/<project>/`
rather than this repo's single `pipeline-runs/`/`pipeline-checks/`/`pipeline-rejected-changes/`.
There is no cross-project or cross-machine sharing of triggers, locked past tasks, or playbook
versions.

This creates a **cold-start problem** doc 04 does not have to solve: a brand-new target repo has
zero locked past tasks in `~/.axon/pipeline/<project>/cases/` and zero calibration examples, so
the Advisor cannot run for that project until enough real tasks have both occurred and been
turned into locked benchmark cases the same way doc 04 section 3.3 describes for this repo's own
20-task benchmark (doc 04 section 5, M4). Until then, that project's Developer playbook can only
be the one it inherited from axon-pipeline's own repo-agnostic default, un-tuned to that specific
codebase.

## 10. Build phases

| Phase | Builds | Done when |
|---|---|---|
| 1. Config contract | Read axon's `verify.commands` and `protected.paths` (decision 4); `tools/workspace_checks.py`'s `PYTEST_CMD`/`RUFF_BIN` replaced by commands read from that file | **Done.** `tools/project_config.py`'s `load_project_config` reads `.axon/config.json`'s `verify.commands`/`protected.paths` (falling back to `package.json` scripts), `tools/project_run.py`'s `validate_project_target` enforces it before any run starts, and the project-target verify-command path in `tools/workspace_checks.py` runs those commands through `run_confined` instead of the hardcoded `PYTEST_CMD`/`RUFF_BIN` |
| 2. Check-runner genericization | `EDITABLE_TOP`/`PROTECTED_STEMS`-equivalent made target-repo-relative; `RISKY_PATHS`/`WEB_SUFFIXES`/`DOCS_WANTED` in `tools/pipeline.py` and the Mini-ROLL references in `tools/prompts.py`, `developer-playbook/SKILL.md`, `pipeline-developer.md`, `pipeline-planner.md` removed | **Done.** `tools/project_run.py`'s `validate_project_target` and `tools/project_config.py` make the protected-path and verify-command set target-repo-relative instead of naming this repo's own files; the same orchestrator already runs against another git repo through `--project` and the project-target verify-command path in `tools/workspace_checks.py` (doc 04 progress tracker item 3) |
| 3. Plugin packaging | `axon-pipeline` plugin manifest and skill/hook files added to the axon marketplace repo, placed beside `axon-core` and `axon-guard` (decision 3) | **Built inside this repo** by `tools/build_plugin.py`: `build()` assembles the Claude Code plugin bundle (marketplace listing, plugin manifest, agents/skills/hooks, vendored `lib/`), and `install_copilot_kit()` installs the Copilot-targeted equivalent straight into a target project's `.github/`, with no plugin manifest involved. Only publishing that built bundle into the shared axon marketplace repo (decision 3, section 1) remains, and that step is for a person, not this repo's tooling |
| 4. Bedrock runtime support | `MODEL_AUTH_VARS`/`SECRET_NAME` allowlist fix in `tools/sandbox_profile.py`; Bedrock host added to `tools/egress_proxy.py`; `ClaudeAdapter.run_role` gains a Bedrock credential/host branch in `tools/runtimes.py` | A Developer session started in Bedrock mode on the work Mac completes one task end to end with `AWS_SECRET_ACCESS_KEY` present in its environment and the session's only outbound connection going through the Bedrock-allowlisted proxy |
| 5. Per-project storage migration | `pipeline-runs/`, `pipeline-checks/`, `pipeline-rejected-changes/` replaced by `~/.axon/pipeline/<project>/{runs,checks,rejected-changes}/` (decision 5) | Two different target-repo runs on the same machine produce two separate, non-overlapping record trees, and deleting one project's folder does not affect the other's |
| 6. First unattended pilot | End-to-end run of phases 1-5 together on one real, non-synthetic target repo, Manager supervising GO/merge only | One task reaches a merged branch on a real target repo with no human editing any protected file (section 7) during the run |

## 11. Risks

- **Credential leakage into an agent-writable workspace.** If a Bedrock credential file (section
  6) is readable by the agent session but also lands inside the diff the Developer writes, a
  secret could be committed. The `build_clean_env` allowlist fix (section 6) must not become an
  `allow_read` path that is also inside the agent's writable workspace root.
- **Egress-allowlist misconfiguration.** Adding a Bedrock host to `tools/egress_proxy.py`
  incorrectly (wrong region, wrong suffix match in `host_allowed`) either blocks legitimate
  Bedrock calls or, worse, widens the allowlist beyond the intended host.
- **Unattended runs widening diff scope on unfamiliar code.** The scope check in
  `tools/workspace_checks.py`'s `is_protected()` only knows about paths it is
  told about; on a target repo it has never seen, an incomplete `EDITABLE_TOP`/protected-stem
  equivalent could let a run touch files the target repo's own maintainers would not expect an
  automated tool to change.
- **No pre-built benchmark removes the "improvement proven before trusted" safety property.** Doc
  04's Advisor only ever ships a playbook change that passed a calibrated Reviewer/Tester replay
  against a locked benchmark (section 3.3 there). Section 9's cold-start gap means a brand-new
  project has no such benchmark, so early playbook changes for that project cannot be vetted the
  same way until one is built.
- **Untested TypeScript/Node sandboxing.** `tools/sandbox_profile.py`'s `python_read_paths` and
  `ENV_ROOT` are built and proven only for this repo's `uv`-managed Python 3.12 environment; the
  equivalent read-paths for a Node/TypeScript toolchain (npm/yarn caches, global installs) have
  not been built or tested anywhere in this repo.
- **Tension with the synthetic-data-only rule.** Doc 04 section 7 states "Only synthetic data."
  Running axon-pipeline unattended against real client/target repositories (decision 2) means
  real code, and potentially real data, flows through agent sessions — this is a deliberate scope
  expansion that needs its own data-handling review, not assumed safe by extension from this
  repo's rule.

## 12. Open questions

These are unresolved. They are not answered here because answering them requires information this
workspace does not contain.

- **How the axon marketplace repo's plugins combine.** Its layout is known: a
  `.claude-plugin/marketplace.json` listing `plugins/<name>/` folders (`skills/`, `agents/`,
  `bin/`, `lib/`, `hooks/hooks.json`). Open: whether `axon-guard`'s hooks apply inside pipeline
  agent sessions, which today start with `--setting-sources ""`.
- **What `.axon/config.json` still lacks.** axon already reads `verify.commands`,
  `protected.paths`, `protected.allow`, `tests.patterns` and `source.extensions`. Open: how to
  mark checks that need cloud access, and how Tester starts the app under test.
- **The work Mac's Bedrock authentication mechanism** (static AWS keys vs. SSO/profile vs.
  assumed role) and which AWS region(s) and model IDs are in use there.
- **Whether Copilot runtime support stays in scope.** Doc 04 section 4.1's `CopilotAdapter` is
  "CODE DONE / LIVE RUN BLOCKED ON LOGIN" even for this repo's own Mini-ROLL target; whether
  axon-pipeline needs to carry that adapter forward for external target repos is undecided.
  **Checked, not assumed:** the installed GitHub Copilot CLI (`@github/copilot` 1.0.129)'s own
  shipped README, changelog and `package.json` document only an LSP-server configuration file
  (`.github/lsp.json` or `~/.copilot/lsp-config.json`) and MCP-server extensibility as its
  extension points — no UserPromptSubmit-equivalent hook that runs before every prompt. This
  workspace's `copilot` binary itself could not be launched to cross-check against its own
  `--help` output (its package-extraction step is denied write access inside this sandbox), and no
  VS Code Copilot Chat extension is installed locally to inspect its contribution points, so this
  finding rests on the CLI's own shipped documentation, not on every surface Copilot exposes.
- **How Tester exercises non-web, event-driven, GraphQL and OpenAPI-action services** on a target
  repo without a Mini-ROLL-style local web server to start and probe over HTTP/Playwright (doc 04
  section 3.1's `tester_prompt` for `target == "practice"`). The repo-mode `tester_prompt` already
  falls back to "run the affected commands, functions and tests" for this repo's own code, but
  whether that is sufficient for a conversation-event service or a GraphQL/OpenAPI-action target
  is untested.
