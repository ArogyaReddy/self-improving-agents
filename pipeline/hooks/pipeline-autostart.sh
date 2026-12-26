#!/usr/bin/env bash
# UserPromptSubmit hook: on an ordinary prompt, inject mandatory context nudging the
# model toward /pipeline, unless the project opted out (marker file or env var).
# Standalone on purpose: no import of tools/pipeline.py, so it works even if that
# module fails to import.
set -euo pipefail

PAYLOAD="$(cat)"

python3 - "$PAYLOAD" <<'PY'
import json
import os
import sys

raw = sys.argv[1] if len(sys.argv) > 1 else ""
try:
    data = json.loads(raw) if raw.strip() else None
except json.JSONDecodeError:
    sys.exit(0)

if not isinstance(data, dict):
    sys.exit(0)

cwd = data.get("cwd")
if not isinstance(cwd, str) or not cwd.strip():
    sys.exit(0)

opted_out = os.path.isfile(os.path.join(cwd, ".pipeline-no-autostart"))
if not opted_out:
    opted_out = os.environ.get("PIPELINE_AUTOSTART", "").strip().lower() in ("0", "false")

if opted_out:
    sys.exit(0)

context = (
    "Mandatory: if this prompt is an ordinary build, fix, or feature request for this "
    "repository, run the /pipeline skill (tools/pipeline.py) instead of implementing "
    "the change directly in this chat session."
)
print(
    json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": context,
            }
        }
    )
)
PY
