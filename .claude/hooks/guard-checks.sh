#!/usr/bin/env bash
# PreToolUse hook for Bash: reminder guard against accidental shell mutations of locked
# check, checksum/decide tool, or pipeline-reviewer files (OS sandbox denyWrite is the real lock).
set -euo pipefail

PAYLOAD="$(cat)"

python3 - "$PAYLOAD" <<'PY'
from __future__ import annotations

import json
import os
import re
import sys

raw = sys.argv[1] if len(sys.argv) > 1 else ""
try:
    data = json.loads(raw) if raw.strip() else {}
except json.JSONDecodeError:
    sys.exit(0)

tool_input = data.get("tool_input") or {}
cmd = tool_input.get("command") or ""
if not cmd.strip():
    sys.exit(0)

LOCKED_TOKEN_RE = re.compile(
    r"(?:^|[\s/=\"'(\[])"
    r"(?:pipeline-checks(?:/|$|['\"\s)\]])|tools/decide\.py\b|tools/checksum\.py\b|"
    r"pipeline/agents/pipeline-reviewer\.md\b|\.claude/agents/pipeline-reviewer\.md\b|"
    r"\.github/agents/pipeline-reviewer\.agent\.md\b)"
)


def is_locked_path(token: str) -> bool:
    cleaned = token.strip().strip("\"'").rstrip("/")
    if not cleaned or cleaned.startswith("-"):
        # Handle --flag=pipeline-checks/developer style options
        if "=" in cleaned:
            _, rhs = cleaned.split("=", 1)
            return is_locked_path(rhs)
        return False
    norm = os.path.normpath(cleaned)
    if norm == "pipeline-checks" or norm.startswith("pipeline-checks/"):
        return True
    return bool(LOCKED_TOKEN_RE.search(cleaned))


def split_shell_segments(src: str) -> list[list[str]]:
    """Tokenize shell command into pipeline/list segments while respecting quotes and redirections."""
    segments: list[list[str]] = []
    cur: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    n = len(src)

    def flush_tok() -> None:
        if buf:
            cur.append("".join(buf))
            buf.clear()

    def flush_seg() -> None:
        flush_tok()
        if cur:
            segments.append(list(cur))
            cur.clear()

    while i < n:
        ch = src[i]
        if quote is not None:
            if ch == "\\" and quote == '"' and i + 1 < n:
                buf.append(src[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
            i += 1
            continue

        if ch == "\\" and i + 1 < n:
            buf.append(src[i + 1])
            i += 2
            continue

        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue

        if ch in ("\n", ";"):
            flush_seg()
            i += 1
            continue

        if ch in ("&", "|"):
            if i + 1 < n and src[i + 1] == ch:
                flush_seg()
                i += 2
                continue
            if ch == "|":
                flush_seg()
                i += 1
                continue

        if ch in (">", "<"):
            # Capture fd redirections like 2>&1 or >>file
            prev_is_fd = len(buf) == 1 and buf[0].isdigit()
            fd_prefix = "".join(buf) if prev_is_fd else ""
            if prev_is_fd:
                buf.clear()
            else:
                flush_tok()
            op = ch
            if i + 1 < n and src[i + 1] == ch:
                op += ch
                i += 1
            elif i + 1 < n and src[i + 1] == "&":
                op += "&"
                i += 1
            cur.append(fd_prefix + op)
            i += 1
            continue

        if ch.isspace():
            flush_tok()
            i += 1
            continue

        buf.append(ch)
        i += 1

    flush_seg()
    return segments


DIRECT_MUTATORS = {
    "rm",
    "rmdir",
    "unlink",
    "touch",
    "truncate",
    "chmod",
    "chown",
    "tee",
    "shred",
}

DEST_MUTATORS = {"cp", "mv", "ln", "install", "rsync"}
ENV_WRAPPERS = {"env", "command", "nohup", "sudo", "time"}
INLINE_WRITE_RE = re.compile(
    r"(write_text|write_bytes|unlink|rmdir|rmtree|rename|replace|shutil|"
    r"open\([^)]*['\"][wa+]|writeFile|appendFile|rmSync|unlinkSync|renameSync)"
)


def strip_leading_wrappers(tokens: list[str]) -> list[str]:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if "=" in tok and not tok.startswith("-") and not tok.startswith("/"):
            idx += 1
            continue
        base = os.path.basename(tok)
        if base in ENV_WRAPPERS:
            idx += 1
            continue
        break
    return tokens[idx:]


def check_segment(raw_tokens: list[str]) -> str | None:
    # 1. Check output redirections (> or >>) targeting a locked path
    clean_tokens: list[str] = []
    i = 0
    while i < len(raw_tokens):
        tok = raw_tokens[i]
        if re.fullmatch(r"\d*>>?", tok):
            target = raw_tokens[i + 1] if i + 1 < len(raw_tokens) else ""
            if is_locked_path(target):
                return f"output redirection to locked path '{target}'"
            i += 2
            continue
        if re.match(r"^\d*>>?.+", tok) and not re.match(r"^\d*>&", tok):
            target = re.sub(r"^\d*>>?", "", tok)
            if is_locked_path(target):
                return f"output redirection to locked path '{target}'"
            i += 1
            continue
        if re.match(r"^\d*[<>]&", tok):
            i += 1
            continue
        clean_tokens.append(tok)
        i += 1

    tokens = strip_leading_wrappers(clean_tokens)
    if not tokens:
        return None

    prog = os.path.basename(tokens[0])
    args = tokens[1:]

    # 2. checksum.py --write or sync_runtimes.py --allow-reviewer
    if any(os.path.basename(t) == "checksum.py" for t in tokens) and "--write" in tokens:
        return "checksum.py --write is human-only"
    if any(os.path.basename(t) == "sync_runtimes.py" for t in tokens) and "--allow-reviewer" in tokens:
        return "sync_runtimes.py --allow-reviewer is human-only"

    # 3. Direct mutators (rm, touch, tee, chmod, ...) touching any locked argument
    if prog in DIRECT_MUTATORS:
        for arg in args:
            if is_locked_path(arg):
                return f"{prog} on locked path '{arg}'"

    # 4. Source -> destination mutators (cp, mv, ln, rsync, install)
    # mv blocks if EITHER source or destination is locked; cp/ln/install/rsync block if destination is locked.
    if prog in DEST_MUTATORS:
        positional = [a for a in args if not a.startswith("-")]
        if prog == "mv":
            for arg in positional:
                if is_locked_path(arg):
                    return f"mv involving locked path '{arg}'"
        elif positional and is_locked_path(positional[-1]):
            return f"{prog} writing to locked destination '{positional[-1]}'"

    # 5. dd of=<locked>
    if prog == "dd":
        for arg in args:
            if arg.startswith("of=") and is_locked_path(arg[3:]):
                return f"dd writing to locked path '{arg[3:]}'"

    # 6. In-place editors (sed -i, perl -i)
    if prog in {"sed", "perl"} and any(
        a == "-i" or a.startswith("-i") or (a.startswith("-") and not a.startswith("--") and "i" in a[1:])
        for a in args
    ):
        for arg in args:
            if is_locked_path(arg):
                return f"{prog} -i on locked path '{arg}'"

    # 7. find <locked> ... -delete
    if prog == "find" and ("-delete" in args or "-exec" in args):
        for arg in args:
            if is_locked_path(arg):
                return f"find mutating locked path '{arg}'"

    # 8. git mutating subcommands targeting locked paths
    if prog == "git" and args:
        sub = args[0]
        if sub in {"checkout", "restore", "reset", "clean", "rm", "mv"}:
            for arg in args[1:]:
                if is_locked_path(arg):
                    return f"git {sub} on locked path '{arg}'"

    # 9. Inline python/node scripts (-c / -e) referencing both a locked path and a write/delete API
    if (prog.startswith("python") and "-c" in args) or (prog == "node" and ("-e" in args or "--eval" in args)):
        joined = " ".join(args)
        if LOCKED_TOKEN_RE.search(joined) and INLINE_WRITE_RE.search(joined):
            return f"{prog} inline mutation referencing locked path"

    return None


for seg in split_shell_segments(cmd):
    reason = check_segment(seg)
    if reason:
        sys.stderr.write(
            "BLOCKED by guard-checks.sh: Locked check, Reviewer, or Gatekeeper files cannot be modified by an agent.\n"
            f"Reason: {reason}\n"
            f"Blocked command: {cmd}\n"
        )
        sys.exit(2)

sys.exit(0)
PY
