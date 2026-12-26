# Self-Improving Agent Pipeline

You give one goal. Agents build it, other agents check it, and you merge a branch.

The second aim is to make the Developer agent's **instructions** get better over time, and to prove it with a locked benchmark. The model never changes, only the playbook it follows.

**Set up and use it:** [Setup and usage guide](docs/07-setup-and-usage-guide.md). What is done and what is unproven: the Progress tracker in [the plan](docs/04-pipeline-plan.md).

## Why

Agent instructions are usually improved by gut feel: you edit a file and hope. A fix for one case can quietly break two others, and an agent that grades its own work calls it done. This project replaces that with:

- checks done by someone other than the builder
- a benchmark the builder cannot read or edit
- one change at a time, scored before and after on the same tasks
- a human who approves every change

## How a task runs

```mermaid
flowchart LR
  G["Your goal"] --> D[Developer]
  D --> S{"Tests, lint,<br/>scope pass?"}
  S -->|no| D
  S -->|yes| R{Reviewer}
  R -->|issues| D
  R -->|ok| T{"Tester<br/>(every change)"}
  T -->|issues| D
  T -->|ok| B["task/run-id branch<br/>you merge it"]
```

The diagram shows the default **lite** run. Each agent is a separate, sandboxed CLI session working on a throwaway copy, so it cannot reach your repository or the benchmark answers. The order, retries and records are plain Python and cost no tokens. After 3 failed fix tries the run stops and comes to you.

| Run | What happens | Use it for |
|---|---|---|
| `--goal "..."` (lite, default) | Developer on a cheap model, script checks, Reviewer, Tester. No plan, no approval | Small, clear changes |
| `--full --goal "..."` | Planner splits the goal into features, stories and tasks, Analyzer checks it, then **your GO**. Each task is built and checked; each finished story is reviewed and tested | Features, unclear or risky changes |
| `--quick --task file.json` | Your own task file, no planning | Exact acceptance criteria |

Add `--target repo` to change the pipeline's own code instead of the practice app, or `--project <path>` to run against another git repository instead. The Developer's cheap model applies to Claude Code; Copilot uses `auto`.

To use it from other projects without this repository's commands, install the plugin (Claude Code) or the kit (Copilot): see the [guide](docs/07-setup-and-usage-guide.md). With the plugin installed, a hook points ordinary build requests at the pipeline; `.pipeline-no-autostart` switches that off.

## How improvement works

**From a troubled run:** when a run stops, records an issue, or needs a file added to its plan, the Advisor proposes one rule by itself and the run waits for your `--yes` or `--no`.

**From a miss:** `python3 tools/pipeline.py --report-miss <run-id> --kind <issue kind> --goal "<what was missed>"` asks the Advisor for one rule. You accept it with `--continue <run-id> --yes` (written to `pipeline/rules/`, commit it) or refuse it with `--no`.

```mermaid
flowchart LR
  F["Same kind of issue<br/>in 3 tasks"] --> P["Those tasks become<br/>locked benchmark cases<br/>(you check them)"]
  P --> A["Advisor changes one thing<br/>in a copy of the playbook"]
  A --> C["Replay: old vs new,<br/>graded blind"]
  C -->|better, nothing worse| M{"You approve?"}
  C -->|otherwise| X[Logged as rejected]
  M -->|yes| V[New playbook committed]
  M -->|no| X
```

Only `--full` and `--quick` runs count toward the trigger, because lite runs start on a different model.

## Roles

| Role | Does | Runs |
|---|---|---|
| **Planner** | Writes the plan (features, stories, tasks) and acceptance criteria; drafts benchmark tests | `--full` |
| **Analyzer** | Finds blockers in the plan | `--full` |
| **Developer** | Writes the code, one task at a time, following [its playbook](pipeline/skills/developer-playbook/SKILL.md) | Every run |
| **Reviewer** *(locked, read-only)* | Checks the change; grades blind in replay | Every run |
| **Tester** | Uses the running app like a real user | Every run, after the Reviewer passes |
| **Advisor** | Proposes one rule or one playbook change | After a troubled run, a reported miss, or when the trigger fires |
| **You** | Give GO, merge branches, lock benchmark cases, approve rules and playbook changes | |

## Setup

macOS only: the isolation uses `sandbox-exec`. The [setup and usage guide](docs/07-setup-and-usage-guide.md) has the full steps, including a new laptop, the plugin and Copilot.

You need [Claude Code](https://claude.com/claude-code) (signed in), `git`, [`uv`](https://docs.astral.sh/uv/), Node.js and Google Chrome. Copilot CLI is optional.

```bash
# Python environment, deliberately outside the repo so agents cannot touch it
uv venv --python 3.12 ~/.axon/envs/self-improving-agents
uv pip install --python ~/.axon/envs/self-improving-agents/bin/python \
  pytest==8.3.5 ruff==0.9.10 playwright==1.51.0

# Node tools (HTML docs)
npm ci --prefix tools

# Check the setup
PY=~/.axon/envs/self-improving-agents/bin/python
$PY -m pytest
$PY tools/replay.py --validate-checks
```

## First run

Commit your work first, then from the repo root:

```bash
python3 tools/pipeline.py --goal "Add 'bereavement leave' as a knowledge topic"
git merge task/<run-id>     # after reading the diff
```

Inside Claude Code, `/pipeline --goal "..."` does the same. The run's plan, diff, findings and result are in `pipeline-runs/developer/<run-id>/`.

For a planned run: `--full --goal "..."`, read `plan.md`, then `--continue <run-id> --yes` (or `--no`).

To see the practice app: `cd practice-repo && $PY -m mini_roll.server`, then open http://127.0.0.1:8000/.

## Layout

| Path | What is in it |
|---|---|
| `pipeline/` | Agents and skills. **Edit them only here** |
| `tools/` | The scripts that run everything |
| `tests/` | Tests for those scripts |
| `practice-repo/` | **Mini-ROLL**, a small payroll chat app the agents work on. All data is synthetic |
| `pipeline-checks/developer/` | Locked benchmark: 14 training tasks, 6 hidden hold-out tasks, 10 grader calibration examples |
| `pipeline-runs/developer/` | One record per run |
| `pipeline-rejected-changes/` | Rules and playbook changes that were turned down |
| `docs/` | Research, design and review history |
| `.claude/`, `.github/` | Copies of `pipeline/` for Claude Code and Copilot, plus settings |

## How it was built

| Step | What was done |
|---|---|
| Research | Studied the four-role improvement loop and adapted it to software |
| Design | Plan reviewed in 9 rounds before and during the build |
| Proofs | Showed the sandbox blocks reading the answers, before building on it |
| Build | Practice app, one task end to end, Copilot adapter, scoring, Advisor loop, 20-task benchmark |
| Review | Reviewed the finished pipeline: 20 findings, including ways agent code could reach the host. All fixed |
| Self-change | Let the pipeline change its own code |
| Cost | Made lite runs the default: two example tasks went from $1.07 to $0.10 and from $2.28 to $0.19 (one run each) |

## Status and limits

See the Progress tracker in [the plan](docs/04-pipeline-plan.md). Not proven yet: Copilot from the VS Code windows, a kept playbook change, and calibration and replay under the tightened sandbox.

**Keep in mind:**
- Benchmark scores apply to Python tasks in Mini-ROLL, not to all software work.
- `--target repo` lets agents edit the code that runs them. Read the diff before merging.
- A sandboxed session can still reach any localhost port.

## Commands

```bash
PY=~/.axon/envs/self-improving-agents/bin/python

$PY tools/checksum.py --verify pipeline-checks/developer   # benchmark untouched
$PY tools/replay.py --validate-checks                      # every task fails before, passes after
$PY tools/replay.py --prove-isolation                      # agents cannot read answers
$PY tools/replay.py --runtime claude --calibrate           # grader agrees with labels
$PY tools/replay.py --runtime claude --compare <candidate SKILL.md> --runs 3
$PY tools/improve.py --status                              # trigger counter
$PY tools/pipeline.py --status                             # every run, its status and cost
$PY tools/sync_runtimes.py --check                         # .claude/ and .github/ match pipeline/
~/.axon/envs/self-improving-agents/bin/ruff check tools tests practice-repo
node tools/md2html.mjs docs/*.md                           # rebuild HTML docs
```

Calibration and compare call the model and cost money.

## Read more

1. [docs/README.md](docs/README.md) - reading order
2. [Design, build status and costs](docs/04-pipeline-plan.md) - the source of truth
3. [Review log](docs/04-review-log.md) - what went wrong and how it was fixed
4. Background: [analysis](docs/01-self-improving-agents-analysis.md), [roles](docs/02-how-each-role-knows-what-to-do.md), [first plan (superseded)](docs/03-plan-self-improving-agent-kit.md)
