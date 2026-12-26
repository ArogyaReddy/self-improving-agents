# Axon pipeline: office laptop

Needs: macOS, `git`, [`uv`](https://docs.astral.sh/uv/), and Claude Code signed in (or Copilot CLI).
Check that your company allows these and this package on that laptop.

## Install (Claude Code)

```bash
unzip axon-pipeline-office.zip -d ~
cd ~/axon-pipeline-office
./install.sh
```

Restart Claude Code.

## Prepare each project once

The project needs at least one commit. Add `.axon/config.json` with the commands that prove your
code works, and commit it:

```json
{ "verify": { "commands": ["npm test"] } }
```

## Use it

Open the project in Claude Code and type:

```
/axon-pipeline:pipeline <what you want>
```

- Ordinary build or fix requests are pointed at the pipeline automatically. To switch that off in a
  project, add an empty file `.pipeline-no-autostart`.
- For a feature, ask for a planned (`--full`) run. You approve the plan first.
- You read the delivered `task/<run-id>` branch and merge it yourself.

## Copilot

Create a GitHub fine-grained token with the account permission **Copilot Requests**, then:

```bash
read -rs T && (umask 077; printf '%s' "$T" > ~/.copilot-pipeline-token) && unset T
cd ~/axon-pipeline-office
./install.sh --copilot /path/to/project
cd /path/to/project && git add -A .github && git commit -m "add pipeline kit"
python3 .github/pipeline-kit/lib/tools/pipeline.py --runtime copilot --project . --goal "..."
```

In VS Code, open the project, set Copilot Chat to agent mode and type `/pipeline <what you want>`.
The VS Code windows have not been confirmed by a real run.

## Update

Copy the new zip over, unzip it, and run `./install.sh` again. It keeps the rules you approved in
the Claude Code plugin. For a Copilot project, save `.github/pipeline-kit/lib/pipeline/rules/`
first.
