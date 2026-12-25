---
name: pipeline
description: Start or continue the Self-Improving Agent Pipeline (`tools/pipeline.py`) for a planned task, a `--quick` fix, or a Manager `--continue` checkpoint.
argument-hint: "[--full] [--project <path>] [--quick] [--runtime claude|copilot] [--target practice|repo] [--task <file> | --goal \"<what to build>\"] | --continue <run-id> --yes|--no"
---
# Pipeline Start Skill (`/pipeline`)

`/pipeline` is the start button for `tools/pipeline.py` — do not implement the task yourself in this chat session.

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

## Show which agent is working

The script prints a legend, then a line with a coloured badge when each agent starts, every 30 seconds while it works, and when it ends. To show this in chat, run the command in the background with `> <log> 2>&1`, then follow the log with the Monitor tool, leaving the heartbeats out:

```bash
tail -n +1 -F <log> | grep --line-buffered -E "▶|✔|✖|⏸|■|verdict"
```

Repeat each new line to the user as it arrives. In a terminal the user can instead run the command directly, or `tail -f pipeline-runs/developer/<run-id>/progress.log`.
