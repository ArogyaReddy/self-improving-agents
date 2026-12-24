"""Unit tests for tools/sync_runtimes.py (F22 parity, orphans, empty kit, reviewer lock)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SYNC_SCRIPT = ROOT / "tools" / "sync_runtimes.py"


def run_sync(root: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SYNC_SCRIPT), "--root", str(root), *extra_args],
        capture_output=True,
        text=True,
        check=False,
    )


class SyncRuntimesTests(unittest.TestCase):
    def test_fails_when_kit_has_zero_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pipeline" / "agents").mkdir(parents=True)
            (repo / "pipeline" / "skills").mkdir(parents=True)
            (repo / "pipeline" / "agents" / ".gitkeep").write_text("", encoding="utf-8")

            sync_res = run_sync(repo)
            self.assertEqual(sync_res.returncode, 1, "Sync must exit 1 when kit has 0 files")

            check_res = run_sync(repo, "--check")
            self.assertEqual(check_res.returncode, 1, "--check must exit 1 when kit has 0 files")

    def test_syncs_agents_and_skills_and_passes_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pipeline" / "agents").mkdir(parents=True)
            (repo / "pipeline" / "skills" / "developer-playbook").mkdir(parents=True)

            (repo / "pipeline" / "agents" / "pipeline-developer.md").write_text(
                "# Dev\n", encoding="utf-8"
            )
            (repo / "pipeline" / "skills" / "developer-playbook" / "SKILL.md").write_text(
                "# Playbook\n", encoding="utf-8"
            )

            # Before sync, --check fails
            self.assertEqual(run_sync(repo, "--check").returncode, 1)

            # Sync populates both .claude and .github
            res = run_sync(repo)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(
                (repo / ".claude" / "agents" / "pipeline-developer.md").read_text(encoding="utf-8"),
                "# Dev\n",
            )
            self.assertEqual(
                (repo / ".github" / "agents" / "pipeline-developer.agent.md").read_text(
                    encoding="utf-8"
                ),
                "# Dev\n",
            )
            self.assertEqual(
                (repo / ".claude" / "skills" / "developer-playbook" / "SKILL.md").read_text(
                    encoding="utf-8"
                ),
                "# Playbook\n",
            )
            self.assertEqual(
                (repo / ".github" / "skills" / "developer-playbook" / "SKILL.md").read_text(
                    encoding="utf-8"
                ),
                "# Playbook\n",
            )

            # After sync, --check passes
            self.assertEqual(run_sync(repo, "--check").returncode, 0)

    def test_detects_and_removes_orphan_runtime_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pipeline" / "agents").mkdir(parents=True)
            (repo / "pipeline" / "agents" / "pipeline-developer.md").write_text(
                "# Dev\n", encoding="utf-8"
            )
            self.assertEqual(run_sync(repo).returncode, 0)

            # Plant stale orphans in .claude and .github
            orphan_agent = repo / ".github" / "agents" / "old-agent.agent.md"
            orphan_skill = repo / ".claude" / "skills" / "old-skill" / "SKILL.md"
            orphan_agent.parent.mkdir(parents=True, exist_ok=True)
            orphan_skill.parent.mkdir(parents=True, exist_ok=True)
            orphan_agent.write_text("stale", encoding="utf-8")
            orphan_skill.write_text("stale", encoding="utf-8")

            check_res = run_sync(repo, "--check")
            self.assertEqual(check_res.returncode, 1)
            self.assertIn("old-agent.agent.md", check_res.stderr)

            sync_res = run_sync(repo)
            self.assertEqual(sync_res.returncode, 0, sync_res.stderr)
            self.assertFalse(orphan_agent.exists())
            self.assertFalse(orphan_skill.exists())
            self.assertEqual(run_sync(repo, "--check").returncode, 0)

    def test_refuses_to_overwrite_or_delete_reviewer_without_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pipeline" / "agents").mkdir(parents=True)
            (repo / "pipeline" / "agents" / "pipeline-developer.md").write_text(
                "# Dev\n", encoding="utf-8"
            )
            reviewer_src = repo / "pipeline" / "agents" / "pipeline-reviewer.md"
            reviewer_src.write_text("# Reviewer v1\n", encoding="utf-8")

            # Initial sync (no existing reviewer copy yet) requires --allow-reviewer or succeeds?
            # Require --allow-reviewer only when overwriting/deleting an existing reviewer copy:
            self.assertEqual(run_sync(repo, "--allow-reviewer").returncode, 0)

            # Normal sync when reviewer is unchanged succeeds without --allow-reviewer
            self.assertEqual(run_sync(repo).returncode, 0)

            # Attempt to overwrite changed reviewer WITHOUT --allow-reviewer must fail
            reviewer_src.write_text("# Reviewer v2\n", encoding="utf-8")
            blocked = run_sync(repo)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertEqual(
                (repo / ".claude" / "agents" / "pipeline-reviewer.md").read_text(encoding="utf-8"),
                "# Reviewer v1\n",
            )

            # Passing --allow-reviewer updates the copies
            allowed = run_sync(repo, "--allow-reviewer")
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.assertEqual(
                (repo / ".claude" / "agents" / "pipeline-reviewer.md").read_text(encoding="utf-8"),
                "# Reviewer v2\n",
            )

            # Deleting kit reviewer must ALSO refuse to delete orphan runtime reviewer without flag
            reviewer_src.unlink()
            blocked_del = run_sync(repo)
            self.assertNotEqual(blocked_del.returncode, 0)
            self.assertTrue((repo / ".claude" / "agents" / "pipeline-reviewer.md").exists())

            allowed_del = run_sync(repo, "--allow-reviewer")
            self.assertEqual(allowed_del.returncode, 0, allowed_del.stderr)
            self.assertFalse((repo / ".claude" / "agents" / "pipeline-reviewer.md").exists())

    def test_renders_per_runtime_readonly_frontmatter_for_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pipeline" / "agents").mkdir(parents=True)
            canonical = (
                "---\n"
                "name: pipeline-reviewer\n"
                "description: Read-only acceptance reviewer.\n"
                "claude_tools: Read, Grep, Glob\n"
                "claude_disallowed_tools: Edit, Write, Bash\n"
                "copilot_tools: [read, search]\n"
                "---\n"
                "You are a read-only reviewer.\n"
            )
            (repo / "pipeline" / "agents" / "pipeline-reviewer.md").write_text(
                canonical, encoding="utf-8"
            )

            res = run_sync(repo, "--allow-reviewer")
            self.assertEqual(res.returncode, 0, res.stderr)

            claude_out = (repo / ".claude" / "agents" / "pipeline-reviewer.md").read_text(
                encoding="utf-8"
            )
            copilot_out = (repo / ".github" / "agents" / "pipeline-reviewer.agent.md").read_text(
                encoding="utf-8"
            )

            self.assertIn("tools: Read, Grep, Glob", claude_out)
            self.assertIn("disallowedTools: Edit, Write, Bash", claude_out)
            self.assertNotIn("copilot_tools:", claude_out)

            self.assertIn("tools: [read, search]", copilot_out)
            self.assertIn("strict-tools-list: true", copilot_out)
            self.assertNotIn("claude_tools:", copilot_out)
            self.assertNotIn("edit", copilot_out.split("---")[1])
            self.assertNotIn("shell", copilot_out.split("---")[1])

            # --check must agree with the rendered per-runtime files
            self.assertEqual(run_sync(repo, "--check").returncode, 0)


if __name__ == "__main__":
    unittest.main()
