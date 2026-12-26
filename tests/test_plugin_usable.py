"""The built plugin must be accepted by Claude Code and work from any project."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.build_plugin import PLUGIN_NAME, build, install_copilot_kit

PLUGIN_RUN = 'python3 "${CLAUDE_PLUGIN_ROOT}/lib/tools/pipeline.py" --project "$PWD"'
KIT_RUN = "python3 .github/pipeline-kit/lib/tools/pipeline.py --runtime copilot --project ."


class PluginUsableTests(unittest.TestCase):
    def test_bundled_skill_runs_the_bundled_pipeline_on_the_users_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            build(Path(tmp) / "out")
            plugin = Path(tmp) / "out" / "plugins" / PLUGIN_NAME
            skill = (plugin / "skills" / "pipeline" / "SKILL.md").read_text("utf-8")

        self.assertIn(PLUGIN_RUN + ' --goal "<user request>"', skill)
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/lib/tools/follow.py"', skill)
        self.assertNotIn("python3 tools/", skill)
        self.assertNotIn("--target repo", skill)

    def test_copilot_skill_runs_the_installed_kit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            install_copilot_kit(Path(tmp))
            skill = (Path(tmp) / ".github" / "skills" / "pipeline" / "SKILL.md").read_text("utf-8")

        self.assertIn(KIT_RUN + ' --goal "<user request>"', skill)
        self.assertNotIn("python3 tools/", skill)

    def test_running_the_kit_leaves_the_project_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            install_copilot_kit(Path(tmp))
            git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t"]
            for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "kit"]):
                subprocess.run([*git, *args], check=True)
            cache = Path(tmp) / ".github" / "pipeline-kit" / "lib" / "tools" / "__pycache__"
            cache.mkdir()
            (cache / "pipeline.cpython-312.pyc").write_bytes(b"x")
            rejected = cache.parents[1] / "pipeline-rejected-changes"
            rejected.mkdir()
            (rejected / "rules.md").write_text("rejected", encoding="utf-8")
            status = subprocess.run(
                [*git, "status", "--porcelain"], capture_output=True, text=True, check=True
            )

        self.assertEqual(status.stdout, "")

    @unittest.skipUnless(shutil.which("claude"), "needs the Claude Code CLI")
    def test_claude_code_accepts_the_marketplace_and_the_plugin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            build(out)
            self.assertTrue(json.loads((out / ".claude-plugin" / "marketplace.json").read_text()))
            env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(tmp) / "config")}
            for target in (out, out / "plugins" / PLUGIN_NAME):
                result = subprocess.run(
                    ["claude", "plugin", "validate", str(target)],
                    capture_output=True, text=True, env=env, timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which("claude"), "needs the Claude Code CLI")
    def test_the_installed_plugin_loads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            build(out)
            env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(tmp) / "config")}
            steps = (
                ["marketplace", "add", str(out)],
                ["install", f"{PLUGIN_NAME}@{PLUGIN_NAME}-marketplace"],
                ["list"],
            )
            for step in steps:
                result = subprocess.run(
                    ["claude", "plugin", *step],
                    capture_output=True, text=True, env=env, timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.assertIn(PLUGIN_NAME, result.stdout)
        self.assertNotIn("failed to load", result.stdout)


if __name__ == "__main__":
    unittest.main()
