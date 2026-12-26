---
name: pipeline
description: Start or continue the Self-Improving Agent Pipeline (`tools/pipeline.py`) for a planned task, a `--quick` fix, or a Manager `--continue` checkpoint.
argument-hint: "[--full] [--project <path>] [--quick] [--runtime claude|copilot] [--target practice|repo] [--task <file> | --goal \"<what to build>\"] | --continue <run-id> --yes|--no"
---
# Pipeline Start Skill (`/pipeline`)

`/pipeline` is the start button for `tools/pipeline.py` — do not implement the task yourself in this chat session.

## Also triggered by the autostart hook

Besides an explicit `/pipeline` invocation, a project's `UserPromptSubmit` hook
(`pipeline/hooks/pipeline-autostart.sh`) runs on every prompt and, for an ordinary
build/fix/feature request, injects mandatory additional context telling the model to
use `/pipeline` instead of implementing the change directly in chat. The hook can
inject that context on every prompt, but it cannot itself force the model to call a
tool — it is a nudge the model is expected to follow, not an enforced gate.

### Opting out of the autostart hook

A project's Manager can turn the hook off for that project in either of two ways:

- Create a `.pipeline-no-autostart` marker file at the repo root (any content, even
  empty); or
- Set the environment variable `PIPELINE_AUTOSTART` to `0` or `false`
  (case-insensitive) wherever Claude Code runs.

Check the current state without starting a session via
`python3 tools/pipeline.py --check-autostart`, which prints `on` or `off`.

## How to invoke

Run `python3 tools/pipeline.py` using Bash with the arguments the user supplied:

- **Lite run (default: Developer, checks, Reviewer. No Planner, no GO):**
  ```bash
  python3 tools/pipeline.py --goal "<user request>"
  ```
- **Full run (`--full`: Planner and Analyzer, then pause for your GO, then Developer, checks, Reviewer):** use it when the user asks for planning or for the whole chain.
  ```bash
  python3 tools/pipeline.py --full --goal "<user request>"
  ```
- **Another git repository (`--project`; works with both of the above and with `--continue`):** the result is a `task/<run-id>` branch there, records are under `~/.axon/pipeline/`.
  ```bash
  python3 tools/pipeline.py --project <path to repo> --goal "<user request>"
  ```
- **Quick fix (`--quick` — skips Planner & Analyzer using a task JSON file):**
  ```bash
  python3 tools/pipeline.py --quick --task <path-to-task.json>
  ```
- **Choose runtime explicitly (`claude` or `copilot`):**
  ```bash
  python3 tools/pipeline.py --runtime copilot --goal "<user request>"
  ```
- **Resume after a Manager checkpoint (GO, check lock, or playbook approval):**
  ```bash
  python3 tools/pipeline.py --continue <run-id> --yes
  python3 tools/pipeline.py --continue <run-id> --no
  ```
- **Target the pipeline's own code (`--target repo`; default is `practice`, the Mini-ROLL app):**
  ```bash
  python3 tools/pipeline.py --target repo --goal "<user request>"
  ```

Relay the script's summary, artifact paths under `pipeline-runs/developer/<run-id>/`, and the exact `--continue` command back to the user without waiting on interactive stdin.

## Report a miss (the pipeline learns a rule)

When the user says a finished run missed something, record it. The Advisor proposes one rule for the Planner, Analyzer, Developer or Tester, and the run pauses for the Manager:

```bash
python3 tools/pipeline.py --report-miss <run-id> --kind <issue kind> --goal "<what was missed>"
python3 tools/pipeline.py --continue <run-id> --yes   # or --no
```

Add `--project <path>` for a project run. `--yes` writes `pipeline/rules/<role>.md`, which then needs committing. Show the user the proposed rule; do not decide for them.

Most runs no longer need this command at all: a rule is now proposed automatically whenever a run stops, needed a fix, or had its scope hand-extended. The run still pauses the same way, and the Manager's `--continue --yes` or `--continue --no` still decides. Use `--report-miss` yourself only for a miss the pipeline did not already catch on its own.

## Show which agent is working

The script prints a legend, then a line with a coloured badge when each agent starts, every 30 seconds while it works, and when it ends. To show this in chat, run the command in the background with `> <output-file> 2>&1`, then watch that file with the Monitor tool (timeout 1800000 ms):

```bash
python3 tools/follow.py <output-file>
```

It leaves the heartbeats out and exits by itself when the run finishes, crashes or goes silent. Never watch with `tail -f`: it does not exit. If the Monitor expires while the run is still going, start the same command again. Repeat each new line to the user as it arrives. In a terminal the user can run the pipeline command directly.
