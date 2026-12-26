"""`tools/build_plugin.py` builds a self-contained `axon-pipeline` Claude Code plugin bundle."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import needs_host
from tools.build_plugin import AGENT_NAMES, PLUGIN_NAME, SKILL_NAMES, BuildError, build

ROOT = Path(__file__).resolve().parents[1]

LIB = "exports.add = (a, b) => a + b;\n"
TEST_JS = (
    "const assert = require('node:assert');\n"
    "const { add } = require('../lib.js');\n"
    "assert.strictEqual(add(2, 2), 4);\n"
)
CHECK = "require('./tests/add.test.js');\n"

_RUNNER_SCRIPT = """
import json
import sys
from pathlib import Path

lib_dir, repo, runs_root = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, lib_dir)

from tools.pipeline import run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter

tools_file = str(Path(sys.modules["tools"].__file__).resolve())
if not tools_file.startswith(str(Path(lib_dir).resolve())):
    raise SystemExit(f"imported tools from the wrong place: {tools_file}")

OK = {"passed": True, "summary": "ok", "issues": []}


def developer_patches_lib(work, call, resume):
    current = (work / "lib.js").read_text(encoding="utf-8")
    (work / "lib.js").write_text(current + "// patched\\n", encoding="utf-8")
    return {"text": "done"}


adapter = FakeRuntimeAdapter(
    developer_fn=developer_patches_lib, reviewer_outputs=[OK], tester_outputs=[OK]
)
state = run_pipeline_start(
    repo,
    adapter,
    goal="Add a comment to lib.js.",
    lite=True,
    target="project",
    runs_root=runs_root,
)
print(json.dumps({"status": state["status"], "findings": state.get("findings")}))
"""


def _iter_files(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def _make_git_project(tmp: Path) -> Path:
    repo = tmp / "project"
    files = {
        "lib.js": LIB,
        "check.js": CHECK,
        "tests/add.test.js": TEST_JS,
        ".axon/config.json": json.dumps({"verify": {"commands": ["node check.js"]}}),
    }
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    return repo


class BuildLayoutTests(unittest.TestCase):
    def test_build_writes_expected_marketplace_and_plugin_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "bundle"
            build(dest)

            marketplace = json.loads((dest / ".claude-plugin" / "marketplace.json").read_text())
            self.assertEqual(marketplace["plugins"][0]["name"], PLUGIN_NAME)
            self.assertEqual(marketplace["plugins"][0]["source"], f"./plugins/{PLUGIN_NAME}")

            plugin_dir = dest / "plugins" / PLUGIN_NAME
            plugin_json = json.loads(
                (plugin_dir / ".claude-plugin" / "plugin.json").read_text()
            )
            self.assertEqual(plugin_json["name"], PLUGIN_NAME)
            self.assertIn("version", plugin_json)
            # Claude Code loads hooks/hooks.json itself; listing it again stops the load.
            self.assertNotIn("hooks", plugin_json)

            for name in AGENT_NAMES:
                self.assertTrue((plugin_dir / "agents" / name).is_file())
            for name in SKILL_NAMES:
                self.assertTrue((plugin_dir / "skills" / name / "SKILL.md").is_file())

            hooks_json = json.loads((plugin_dir / "hooks" / "hooks.json").read_text())
            command = hooks_json["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
            self.assertIn("pipeline-autostart.sh", command)
            self.assertTrue((plugin_dir / "hooks" / "pipeline-autostart.sh").is_file())

            self.assertTrue((plugin_dir / "lib" / "tools" / "pipeline.py").is_file())
            self.assertTrue(
                (
                    plugin_dir
                    / "lib"
                    / "pipeline"
                    / "skills"
                    / "developer-playbook"
                    / "SKILL.md"
                ).is_file()
            )
            self.assertEqual(list((plugin_dir / "lib").rglob("__pycache__")), [])

    def test_build_is_deterministic_across_two_fresh_destinations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest_a = Path(tmp) / "a"
            dest_b = Path(tmp) / "b"
            build(dest_a)
            build(dest_b)
            self.assertEqual(_iter_files(dest_a), _iter_files(dest_b))

    def test_building_twice_into_the_same_destination_is_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "bundle"
            build(dest)
            first = _iter_files(dest)
            build(dest)
            second = _iter_files(dest)
            self.assertEqual(first, second)


class BuildSafetyTests(unittest.TestCase):
    def test_a_destination_that_is_itself_a_symlink_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "real"
            real.mkdir()
            link = Path(tmp) / "link"
            link.symlink_to(real)
            with self.assertRaises(BuildError):
                build(link)
            self.assertEqual(list(real.iterdir()), [])

    def test_a_destination_whose_parent_escapes_through_a_symlink_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            inside = Path(tmp) / "inside"
            inside.symlink_to(outside)
            dest = inside / "bundle"
            with self.assertRaises(BuildError):
                build(dest)
            self.assertEqual(list(outside.iterdir()), [])

    def test_preexisting_contents_escaping_through_a_symlink_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            dest = Path(tmp) / "bundle"
            dest.mkdir()
            (dest / "plugins").symlink_to(outside)
            with self.assertRaises(BuildError):
                build(dest)
            self.assertEqual(list(outside.iterdir()), [])

    def test_a_nested_preexisting_symlink_escaping_dest_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            dest = Path(tmp) / "bundle"
            (dest / "plugins" / PLUGIN_NAME).mkdir(parents=True)
            (dest / "plugins" / PLUGIN_NAME / "lib").symlink_to(outside)
            with self.assertRaises(BuildError):
                build(dest)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertFalse((dest / "plugins" / PLUGIN_NAME / "agents").exists())

    def test_a_missing_required_source_file_aborts_before_any_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "bundle"
            hook = ROOT / "pipeline" / "hooks" / "pipeline-autostart.sh"
            backup = Path(tmp) / "pipeline-autostart.sh.bak"
            shutil.move(str(hook), str(backup))
            try:
                with self.assertRaises(BuildError) as ctx:
                    build(dest)
                self.assertIn("pipeline-autostart.sh", str(ctx.exception))
            finally:
                shutil.move(str(backup), str(hook))
            self.assertFalse(dest.exists())

    def test_cli_exits_non_zero_and_names_the_missing_file_leaving_nothing_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "bundle"
            agent = ROOT / "pipeline" / "agents" / "pipeline-advisor.md"
            backup = Path(tmp) / "pipeline-advisor.md.bak"
            shutil.move(str(agent), str(backup))
            try:
                result = subprocess.run(
                    [sys.executable, str(ROOT / "tools" / "build_plugin.py"), str(dest)],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("pipeline-advisor.md", result.stderr)
            finally:
                shutil.move(str(backup), str(agent))
            self.assertFalse(dest.exists())


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class EndToEndStandaloneTests(unittest.TestCase):
    def test_the_vendored_bundle_alone_runs_a_lite_task_to_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dest = tmp_path / "bundle"
            build(dest)
            lib_dir = dest / "plugins" / PLUGIN_NAME / "lib"

            repo = _make_git_project(tmp_path)
            runs_root = tmp_path / "runs"

            runner = tmp_path / "runner.py"
            runner.write_text(_RUNNER_SCRIPT, encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(runner), str(lib_dir), str(repo), str(runs_root)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout.strip().splitlines()[-1])
            self.assertEqual(payload["status"], "DONE", payload.get("findings"))


if __name__ == "__main__":
    unittest.main()
