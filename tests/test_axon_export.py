"""The plugin copy inside the Axon framework: Axon's own rules, opt-in start, safe rules storage."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import rules_home
from tools.build_plugin import BuildError, build, export_to_axon
from tools.learn import approve_rule, reject_rule
from tools.runtimes import load_role_rules

MARKET = '{"name": "axon", "plugins": []}\n'


def _axon(tmp: str) -> Path:
    root = Path(tmp).resolve() / "axon"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "marketplace.json").write_text(MARKET, encoding="utf-8")
    return root


def _hook(plugin: Path, cwd: Path, env_extra: dict[str, str]) -> str:
    command = json.loads((plugin / "hooks" / "hooks.json").read_text("utf-8"))["hooks"][
        "UserPromptSubmit"
    ][0]["hooks"][0]["command"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PIPELINE_")}
    env.update(env_extra, CLAUDE_PLUGIN_ROOT=str(plugin))
    return subprocess.run(
        ["bash", "-c", command], input=json.dumps({"cwd": str(cwd)}),
        capture_output=True, text=True, env=env, check=True,
    ).stdout


class AxonExportTests(unittest.TestCase):
    def test_writes_only_its_own_plugin_folder_and_follows_axon_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _axon(tmp)
            plugin = export_to_axon(root)

            manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text("utf-8"))
            self.assertNotIn("version", manifest)
            self.assertEqual(plugin, root / "plugins" / "axon-pipeline")
            self.assertEqual(
                (root / ".claude-plugin" / "marketplace.json").read_text("utf-8"), MARKET
            )
            self.assertFalse((plugin / "agents").exists())
            self.assertEqual([p.name for p in (plugin / "skills").iterdir()], ["pipeline"])
            for path in plugin.rglob("*"):
                if path.is_file():
                    text = path.read_text("utf-8", errors="ignore")
                    self.assertNotIn("\u2014", text, path)
                    self.assertIsNone(re.search(r"/Users/[a-z]", text, re.I), path)
            skill = (plugin / "skills" / "pipeline" / "SKILL.md").read_text("utf-8")
            self.assertIn("PYTHONDONTWRITEBYTECODE=1 python3", skill)
            self.assertIn(".pipeline-autostart", skill)
            self.assertNotIn(".pipeline-no-autostart", skill)

    def test_automatic_start_is_off_until_a_project_switches_it_on(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plugin = export_to_axon(_axon(tmp))
            project = Path(tmp) / "project"
            project.mkdir()

            self.assertEqual(_hook(plugin, project, {}), "")
            self.assertIn("/pipeline", _hook(plugin, project, {"PIPELINE_AUTOSTART": "1"}))
            (project / ".pipeline-autostart").touch()
            self.assertIn("/pipeline", _hook(plugin, project, {}))
            self.assertEqual(_hook(plugin, project, {"PIPELINE_AUTOSTART": "0"}), "")

    def test_refuses_a_folder_that_is_not_the_axon_marketplace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(BuildError):
                export_to_axon(Path(tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])


class InstalledCopyRulesTests(unittest.TestCase):
    def test_an_installed_copy_keeps_rules_in_the_users_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            user = Path(tmp) / "user"
            build(Path(tmp) / "out")
            lib = Path(tmp) / "out" / "plugins" / "axon-pipeline" / "lib"
            with mock.patch.object(rules_home, "USER_HOME", user):
                saved = approve_rule(lib, "developer", "Keep this rule.")
                reject_rule(lib, "planner", "Not this one.")

                self.assertEqual(saved, user / "rules" / "developer.md")
                self.assertIn("Keep this rule.", load_role_rules(lib, "developer"))
                self.assertIn("Not this one.", (user / "rejected-rules.md").read_text("utf-8"))
            self.assertFalse((lib / "pipeline" / "rules" / "developer.md").exists())
            self.assertFalse((lib / "pipeline-rejected-changes").exists())

    def test_this_repository_still_keeps_its_rules_in_pipeline_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            saved = approve_rule(Path(tmp), "developer", "A repo rule.")

            self.assertEqual(saved, Path(tmp) / "pipeline" / "rules" / "developer.md")


if __name__ == "__main__":
    unittest.main()
