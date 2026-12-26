"""`tools/build_plugin.py install_copilot_kit` installs the kit straight into a target project."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import needs_host
from tools.build_plugin import (
    AGENT_NAMES,
    COPILOT_KIT_DIR,
    SKILL_NAMES,
    BuildError,
    install_copilot_kit,
)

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
        ".gitignore": "__pycache__/\n",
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


class CopilotKitLayoutTests(unittest.TestCase):
    def test_install_writes_expected_github_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project"
            target.mkdir()
            install_copilot_kit(target)

            for name in AGENT_NAMES:
                agent_path = target / ".github" / "agents" / f"{Path(name).stem}.agent.md"
                self.assertTrue(agent_path.is_file())

            for name in SKILL_NAMES:
                self.assertTrue((target / ".github" / "skills" / name / "SKILL.md").is_file())

            lib_dir = target / COPILOT_KIT_DIR / "lib"
            self.assertTrue((lib_dir / "tools" / "pipeline.py").is_file())
            self.assertTrue(
                (lib_dir / "pipeline" / "skills" / "developer-playbook" / "SKILL.md").is_file()
            )
            self.assertEqual(list(lib_dir.rglob("__pycache__")), [])

            # No Claude Code plugin manifest of any kind is written.
            self.assertFalse((target / ".claude-plugin").exists())

    def test_agent_files_are_rendered_copilot_shaped_not_claude_shaped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project"
            target.mkdir()
            install_copilot_kit(target)

            developer_agent = (
                target / ".github" / "agents" / "pipeline-developer.agent.md"
            ).read_text(encoding="utf-8")
            self.assertIn("strict-tools-list: true", developer_agent)
            self.assertNotIn("disallowedTools:", developer_agent)
            self.assertNotIn("copilot_tools:", developer_agent)

    def test_install_is_deterministic_across_two_fresh_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target_a = Path(tmp) / "a"
            target_b = Path(tmp) / "b"
            target_a.mkdir()
            target_b.mkdir()
            install_copilot_kit(target_a)
            install_copilot_kit(target_b)
            files_a = {
                p.relative_to(target_a).as_posix(): p.read_bytes()
                for p in (target_a / ".github").rglob("*")
                if p.is_file()
            }
            files_b = {
                p.relative_to(target_b).as_posix(): p.read_bytes()
                for p in (target_b / ".github").rglob("*")
                if p.is_file()
            }
            self.assertEqual(files_a, files_b)


class CopilotKitSafetyTests(unittest.TestCase):
    def test_an_escaping_symlink_at_github_is_refused_before_any_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            target = Path(tmp) / "project"
            target.mkdir()
            (target / ".github").symlink_to(outside)

            with self.assertRaises(BuildError):
                install_copilot_kit(target)

            self.assertEqual(list(outside.iterdir()), [])

    def test_an_escaping_symlink_nested_under_github_is_refused_before_any_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            target = Path(tmp) / "project"
            (target / ".github").mkdir(parents=True)
            (target / ".github" / "agents").symlink_to(outside)

            with self.assertRaises(BuildError):
                install_copilot_kit(target)

            self.assertEqual(list(outside.iterdir()), [])
            self.assertFalse((target / ".github" / "skills").exists())

    def test_a_missing_required_source_file_aborts_before_any_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project"
            target.mkdir()
            agent = ROOT / "pipeline" / "agents" / "pipeline-advisor.md"
            backup = Path(tmp) / "pipeline-advisor.md.bak"
            shutil.move(str(agent), str(backup))
            try:
                with self.assertRaises(BuildError) as ctx:
                    install_copilot_kit(target)
                self.assertIn("pipeline-advisor.md", str(ctx.exception))
            finally:
                shutil.move(str(backup), str(agent))
            self.assertFalse((target / ".github").exists())

    def test_cli_runtime_copilot_exits_non_zero_and_names_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project"
            target.mkdir()
            agent = ROOT / "pipeline" / "agents" / "pipeline-advisor.md"
            backup = Path(tmp) / "pipeline-advisor.md.bak"
            shutil.move(str(agent), str(backup))
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "tools" / "build_plugin.py"),
                        "--runtime",
                        "copilot",
                        "--target-project",
                        str(target),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("pipeline-advisor.md", result.stderr)
            finally:
                shutil.move(str(backup), str(agent))
            self.assertFalse((target / ".github").exists())


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class CopilotKitEndToEndTests(unittest.TestCase):
    def test_the_installed_kit_alone_runs_a_lite_task_to_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = _make_git_project(tmp_path)
            install_copilot_kit(repo)
            lib_dir = repo / COPILOT_KIT_DIR / "lib"
            # A real install is committed into the target project, the same as any other
            # project file; the lite run below requires a clean working tree to start.
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "install axon-pipeline copilot kit")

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
