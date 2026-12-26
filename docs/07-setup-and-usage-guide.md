# Setup and usage guide

For setting up this pipeline on a new laptop and using it day to day.

## 1. Before you start

| Need | Why |
|---|---|
| **macOS** | The agent sandbox uses `sandbox-exec`. It does not run on Windows or Linux |
| [Claude Code](https://claude.com/claude-code), signed in | Runs the agents. To use only Copilot, install Copilot CLI instead (section 7) |
| `git` | Every run works from a commit and delivers a branch |
| [`uv`](https://docs.astral.sh/uv/) | Creates the Python 3.12 environment |
| Node.js | Builds the HTML docs and drives browser tests |
| Google Chrome | The Tester uses it for web pages |

On a work laptop, check that your company allows Claude Code, plugins and this code on that machine.

**Only want to use it on your projects?** You need one file, `pipeline/axon-pipeline-office.zip`. Unzip it and follow `START-HERE.md` inside. The rest of this guide is for working on the pipeline itself. After changing the pipeline, run `python3 tools/package_office.py` and commit the zip.

## 2. Move the code to the new laptop

The repository has no remote, so carry it as one file.

On the old laptop:

```bash
cd ~/02-ai/self-improving-agents
git bundle create ~/self-improving-agents.bundle main
```

Copy `~/self-improving-agents.bundle` to the new laptop, then:

```bash
git clone ~/self-improving-agents.bundle ~/self-improving-agents
cd ~/self-improving-agents
```

To bring over later changes, create the bundle again, copy it to the same place and run `git pull`.

## 3. Install

The Python environment must be at exactly this path. The pipeline and the plugin both look for it there.

```bash
uv venv --python 3.12 ~/.axon/envs/self-improving-agents
uv pip install --python ~/.axon/envs/self-improving-agents/bin/python \
  pytest==8.3.5 ruff==0.9.10 playwright==1.51.0
npm ci --prefix tools
```

## 4. Check the install

```bash
PY=~/.axon/envs/self-improving-agents/bin/python
$PY -m pytest
$PY tools/checksum.py --verify pipeline-checks/developer
$PY tools/replay.py --validate-checks
```

Expect: all tests pass, `OK: Verified 120 locked files`, and `OK: Validated 14 train case(s) and 6 hold-out case(s)`. None of these call a model or cost money.

Then one small real run on the built-in practice app (it cost about $0.10 to $0.20 when measured):

```bash
python3 tools/pipeline.py --goal "Add 'bereavement leave' as a knowledge topic"
```

A `task/<run-id>` branch means the setup works. The status is `DONE`, or `WAITING_FOR_APPROVAL` if the run needed a fix and the Advisor proposed a rule (see [Rules it learns](#rules-it-learns)).

## 5. Use it from any project (plugin)

Build the plugin once:

```bash
python3 tools/build_plugin.py ~/axon-pipeline-plugin
```

In Claude Code:

```
/plugin marketplace add ~/axon-pipeline-plugin
/plugin install axon-pipeline@axon-pipeline-marketplace
```

Restart Claude Code. After updating this repository, rebuild and reinstall (read [Rules it learns](#rules-it-learns) first). To remove it: `/plugin uninstall axon-pipeline@axon-pipeline-marketplace`.

### Prepare each project once

The project must be a git repository with at least one commit, and you run from its top folder. Add `.axon/config.json` with the commands that prove your code works, and commit it:

```json
{ "verify": { "commands": ["npm run lint", "npm test"] } }
```

Use your project's own commands, for example `pytest -q`. They run in a sandbox with limited network, so they must work without downloading anything. Optional: `"protected": { "paths": ["..."] }` lists files no agent may change.

### Automatic start

With the plugin installed, a build or fix request in **any** project is pointed at the pipeline. It is an instruction to the model, not a lock.

- Switch off for one project: add an empty file `.pipeline-no-autostart` at its top folder.
- Switch off everywhere: set `PIPELINE_AUTOSTART=0`.
- Start it by hand at any time: `/axon-pipeline:pipeline <what you want>`.

### Inside the Axon framework

The plugin also ships as `axon-pipeline` in Axon. Refresh it after changing the pipeline, then commit in Axon:

```bash
python3 tools/build_plugin.py --into-axon ~/.claude/.arog/axon
```

There the automatic start is **off**. Start it with `/axon-pipeline:pipeline <what you want>`, or switch it on for a project with an empty `.pipeline-autostart` file. Rules you approve are kept in `~/.axon/pipeline/rules/`.

## 6. Daily use

In Claude Code, from your project, say what you want. From a terminal, run these in this repository and add `--project /path/to/project` for another project.

| You want | Command |
|---|---|
| A small, clear change | `python3 tools/pipeline.py --goal "..."` |
| A feature, planned as stories and tasks | `python3 tools/pipeline.py --full --goal "..."` |
| Approve or reject at a pause | `python3 tools/pipeline.py --continue <run-id> --yes` (or `--no`) |
| See all runs, or one run | `python3 tools/pipeline.py --status` (or `--status <run-id>`) |
| Report something a run missed | `python3 tools/pipeline.py --report-miss <run-id> --kind missed-requirement --goal "..."` |
| Limit total spend for a run | add `--max-task-usd 20` |

### What happens in a `--full` run

```
Your goal
  -> Planner: requirement > features > stories > tasks
  -> Analyzer: blocks gaps and oversized tasks
  -> YOU: read plan.md, then --continue --yes
  -> each task: Developer, then tests, lint and scope checks
  -> each finished story: Reviewer, then Tester
  -> branch task/<run-id>
  -> YOU: read the diff and merge
```

### When the pipeline waits for you

You get a macOS notification when a run pauses or ends. Set `PIPELINE_NOTIFY=0` to turn them off.

| Status | Meaning | Do |
|---|---|---|
| `WAITING_FOR_GO` | The plan is ready | Read `plan.md`, then `--yes` or `--no` |
| `WAITING_FOR_SCOPE` | A needed file was not in the plan | `--yes` to allow it |
| `WAITING_FOR_APPROVAL` | A new rule or playbook change is proposed | `--yes` or `--no` |
| `DONE` | Branch ready | `git diff HEAD..task/<run-id>`, then `git merge` |
| `STOPPED` | It could not finish; the reason is shown | A story run can resume with `--continue <run-id> --yes` |

### Rules it learns

After a run that stopped, recorded an issue or needed a file added to its plan, the Advisor proposes one rule. The run waits with `WAITING_FOR_APPROVAL`. Read the rule, then `--continue <run-id> --yes` or `--no` (add `--project` for another project).

- Run from this repository, an approved rule goes to `pipeline/rules/<role>.md`. Commit it.
- Run from the plugin or the Copilot kit, the rule is stored in that installed copy, and **rebuilding it loses the rule**. To keep a rule, copy the line into `pipeline/rules/<role>.md` here, commit, and rebuild.

### Where the records are

- This repository: `pipeline-runs/developer/<run-id>/`
- Other projects: `~/.axon/pipeline/<project>/runs/<run-id>/`

Each has `plan.md`, `progress.log`, `diff.patch`, `findings.json` and `state.json`.

### Cost and time

- A session that reaches its spend cap continues by itself. There is **no total limit unless you set** `--max-task-usd`.
- Measured: a small run costs cents and takes about a minute. A 12-task feature cost about $50 and took several hours.
- Copilot spends AI credits, not dollars. It shows `$0.00`, and `--max-task-usd` does not limit it.
- A Claude account usage limit stops a run. Resume it after the reset with `--continue <run-id> --yes`.

## 7. Copilot

Copilot CLI works: lite and `--full` runs have been run for real. VS Code and VS Code Insiders are not yet confirmed.

**Token, once per laptop.** On github.com: Settings, Developer settings, Fine-grained personal access tokens. Add the account permission **Copilot Requests**. Then in your terminal:

```bash
read -rs T && (umask 077; printf '%s' "$T" > ~/.copilot-pipeline-token) && unset T
```

The pipeline reads that file itself. Never commit or paste the token. When it expires, run the line again.

**Add the kit to a project** (the project also needs `.axon/config.json`, section 5):

```bash
python3 ~/self-improving-agents/tools/build_plugin.py --runtime copilot --target-project /path/to/project
cd /path/to/project && git add -A .github && git commit -m "add pipeline kit"
```

**Run it.** In the terminal, from the project:

```bash
python3 .github/pipeline-kit/lib/tools/pipeline.py --runtime copilot --project . --goal "..."
```

In VS Code or Insiders, open the project, set Copilot Chat to agent mode and type `/pipeline <what you want>`.

The model is `auto` by default. Add `--model <name>` if your plan offers others.

## 8. If something fails

| Message | Fix |
|---|---|
| `Python 3.12 is required` | Do step 3 at the exact path |
| `no verify commands` | Add `.axon/config.json` and commit it |
| `uncommitted changes` | Commit or stash your work |
| `a branch named 'task' blocks ...` | Rename that branch |
| `copilot_not_authenticated` or `COPILOT_GITHUB_TOKEN is not set` | Save a fresh token (section 7) |
| A run stopped | `--status <run-id>` shows why |

## 9. Good to know

- You approve plans and you merge. Nothing is merged or pushed for you.
- Read the diff before merging. The agents have passed work that did not run.
- Learning means new rules and playbook changes that you approve. It does not make mistakes impossible.
