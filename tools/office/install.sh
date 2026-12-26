#!/usr/bin/env bash
# Install the axon pipeline on this Mac. Run from the unzipped folder.
#   ./install.sh                              Python environment + Claude Code plugin
#   ./install.sh --copilot /path/to/project   Python environment + Copilot kit in that project
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
env_dir="$HOME/.axon/envs/self-improving-agents"
plugin_dir="$HOME/axon-pipeline-plugin"
plugin="axon-pipeline@axon-pipeline-marketplace"

fail() { echo "STOPPED: $1" >&2; exit 1; }

[ "$(uname)" = "Darwin" ] || fail "this needs macOS (the agent sandbox does not exist elsewhere)."
command -v git >/dev/null || fail "install git first."

project=""
if [ "${1:-}" = "--copilot" ]; then
  project="${2:-}"
  [ -d "$project" ] || fail "give the project folder: ./install.sh --copilot /path/to/project"
elif [ -n "${1:-}" ]; then
  fail "unknown option $1"
else
  command -v claude >/dev/null || fail "install Claude Code and sign in first."
fi

if [ ! -x "$env_dir/bin/python" ]; then
  command -v uv >/dev/null || fail "install uv first: https://docs.astral.sh/uv/"
  uv venv --python 3.12 "$env_dir"
  uv pip install --python "$env_dir/bin/python" pytest==8.3.5 ruff==0.9.10
fi

if [ -n "$project" ]; then
  "$env_dir/bin/python" "$here/plugin/plugins/axon-pipeline/lib/tools/build_plugin.py" \
    --runtime copilot --target-project "$project"
  echo "Done. Commit the .github folder in $project, then read START-HERE.md, Copilot."
  exit 0
fi

# Rules approved in an installed copy live inside it, so save them before replacing it.
cache="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache/axon-pipeline-marketplace/axon-pipeline"
saved="$(mktemp -d)"
for rules in "$cache"/*/lib/pipeline/rules; do
  [ -d "$rules" ] && cp "$rules"/*.md "$saved"/ 2>/dev/null || true
done

mkdir -p "$plugin_dir"
cp -R "$here/plugin/." "$plugin_dir/"

if claude plugin list 2>/dev/null | grep -q "$plugin"; then
  claude plugin uninstall "$plugin"
  claude plugin marketplace update axon-pipeline-marketplace
else
  claude plugin marketplace add "$plugin_dir"
fi
claude plugin install "$plugin"

for rule_file in "$saved"/*.md; do
  [ -f "$rule_file" ] || continue
  for rules in "$cache"/*/lib/pipeline/rules; do
    target="$rules/$(basename "$rule_file")"
    mkdir -p "$rules"
    touch "$target"
    while IFS= read -r line; do
      [ -z "$line" ] || grep -qxF -- "$line" "$target" || printf '%s\n' "$line" >>"$target"
    done <"$rule_file"
  done
done

claude plugin list | grep -A4 "$plugin"
echo "Done. Restart Claude Code, then read START-HERE.md."
