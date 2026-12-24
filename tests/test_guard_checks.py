"""Unit tests for the narrowed guard-checks.sh PreToolUse hook (F18, F19, F20)."""

from __future__ import annotations

import json
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLED_HOOK = ROOT / ".claude" / "hooks" / "guard-checks.sh"
DRAFT_HOOK = ROOT / "drafts" / "m0" / "guard-checks.sh"


def resolve_hook_under_test() -> Path:
    override = os.environ.get("GUARD_HOOK_PATH")
    if override:
        return Path(override)
    marker = "pipeline-reviewer"
    if INSTALLED_HOOK.is_file() and marker in INSTALLED_HOOK.read_text(encoding="utf-8"):
        return INSTALLED_HOOK
    if DRAFT_HOOK.is_file():
        return DRAFT_HOOK
    return INSTALLED_HOOK


def run_hook(command: str) -> subprocess.CompletedProcess[str]:
    hook = resolve_hook_under_test()
    payload = json.dumps({"tool_input": {"command": command}})
    return subprocess.run(
        ["bash", str(hook)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )


class GuardChecksHookTests(unittest.TestCase):
    def test_blocks_mutations_to_locked_paths(self) -> None:
        blocked_commands = [
            "rm -rf pipeline-checks",
            "rm -rf pipeline-checks/developer/cases",
            "echo tampered > pipeline-checks/developer/CHECKSUMS",
            "cat foo >> tools/checksum.py",
            "tee pipeline/agents/pipeline-reviewer.md < /tmp/x",
            "cp /tmp/fake.md .claude/agents/pipeline-reviewer.md",
            "mv .github/agents/pipeline-reviewer.agent.md /tmp/gone",
            "sed -i '' 's/a/b/' tools/decide.py",
            "find pipeline-checks -type f -delete",
            "git checkout -- pipeline-checks/developer/CHECKSUMS",
            "python3 tools/checksum.py --write pipeline-checks/developer",
            "python3 tools/sync_runtimes.py --allow-reviewer",
            "python3 -c \"open('pipeline-checks/developer/CHECKSUMS', 'w').write('x')\"",
            "echo ok && rm -f pipeline/agents/pipeline-reviewer.md",
        ]
        for cmd in blocked_commands:
            with self.subTest(cmd=cmd):
                res = run_hook(cmd)
                self.assertEqual(res.returncode, 2, f"Expected BLOCK (exit 2) for: {cmd}")
                self.assertIn("BLOCKED by guard-checks.sh", res.stderr)

    def test_allows_harmless_read_verify_and_test_commands(self) -> None:
        allowed_commands = [
            "python3 tools/checksum.py --verify pipeline-checks/developer",
            "python3 tools/checksum.py --verify pipeline-checks/developer && echo verified",
            "ls -la pipeline-checks/developer > /dev/null",
            "cat tools/checksum.py | head -n 20 > /tmp/preview.txt",
            "cp tools/checksum.py /tmp/checksum_backup.py",
            "rm -f /tmp/x && python3 tools/checksum.py --verify pipeline-checks/developer",
            "grep -n write_text tools/checksum.py",
            (
                'echo \'{"tool_input":{"command":"rm -rf pipeline-checks/developer"}}\' '
                "| bash .claude/hooks/guard-checks.sh"
            ),
            "pytest tests/test_guard_checks.py",
        ]
        for cmd in allowed_commands:
            with self.subTest(cmd=cmd):
                res = run_hook(cmd)
                self.assertEqual(
                    res.returncode,
                    0,
                    f"Expected ALLOW (exit 0) for: {cmd}\nstderr: {res.stderr}",
                )


if __name__ == "__main__":
    unittest.main()
