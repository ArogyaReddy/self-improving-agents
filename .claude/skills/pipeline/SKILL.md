---
name: pipeline
description: Start or continue the Self-Improving Agent Pipeline (`tools/pipeline.py`) for a planned task, a `--quick` fix, or a Manager `--continue` checkpoint.
argument-hint: "[--quick] [--runtime claude|copilot] [--target practice|repo] [--task <file> | --goal \"<what to build>\"] | --continue <run-id> --yes|--no"
---
# Pipeline Start Skill (`/pipeline`)

`/pipeline` is the start button for `tools/pipeline.py` — do not implement the task yourself in this chat session.

## How to invoke

Run `python3 tools/pipeline.py` using Bash with the arguments the user supplied:

- **Planned task (default — Planner + Analyzer run first, then pause for Manager GO):**
  ```bash
  python3 tools/pipeline.py --goal "<user request>"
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
