"""Script checks for a target repo run that repo's own verify commands (phase 1 of docs/05)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.support import needs_host
from tools import workspace_checks as wc

ROOT = Path(__file__).resolve().parents[1]

LIB = "exports.add = (a, b) => a + b;\n"
TEST = (
    "const assert = require('node:assert');\n"
    "const { add } = require('../lib.js');\n"
    "assert.strictEqual(add(2, 2), 4);\n"
)
CHECK = "require('./tests/add.test.js');\n"


def config(*commands: str, **extra: Any) -> str:
    return json.dumps({"verify": {"commands": list(commands)}, **extra})


def project(tmp: str, files: dict[str, str] | None = None) -> tuple[Path, Path]:
    """A base export and the Developer's copy of a tiny JavaScript repo."""
    base = Path(tmp) / "base"
    defaults = {
        "lib.js": LIB,
        "check.js": CHECK,
        "tests/add.test.js": TEST,
        ".axon/config.json": config("node check.js"),
    }
    for rel, text in (defaults if files is None else files).items():
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_text(text, encoding="utf-8")
    dev = Path(tmp) / "dev"
    wc.create_temp_practice_git_repo(base, dev)
    return base, dev


def write(work: Path, rel: str, text: str) -> None:
    (work / rel).parent.mkdir(parents=True, exist_ok=True)
    (work / rel).write_text(text, encoding="utf-8")


def check(
    base: Path, dev: Path, expected: tuple[str, ...] = (), deps: Path | None = None
) -> wc.ScriptCheckOutcome:
    changes = [{"test_name": name, "reason": "r"} for name in expected]
    return wc.run_script_checks(dev, base, None, changes, target="project", deps_dir=deps)


@needs_host
@unittest.skipUnless(shutil.which("node"), "needs Node")
class ProjectCheckTests(unittest.TestCase):
    def test_a_configured_command_decides_the_result(self) -> None:  # AC1
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = project(tmp)
            write(dev, "lib.js", LIB + "// note\n")
            outcome = check(base, dev)
            self.assertTrue(outcome.passed, outcome.issues)
            write(dev, "lib.js", "exports.add = (a, b) => a - b;\n")
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertIn("node check.js", outcome.issues[0]["message"])
            self.assertIn("AssertionError", outcome.issues[0]["message"])

    def test_package_scripts_are_the_fallback(self) -> None:  # AC2
        with tempfile.TemporaryDirectory() as tmp:
            package = json.dumps({"scripts": {"test": "node -e \"process.exit(3)\""}})
            base, dev = project(tmp, {"package.json": package, "lib.js": LIB})
            write(dev, "lib.js", LIB + "// note\n")
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertIn("npm test", outcome.issues[0]["message"])

    def test_no_checks_at_all_never_passes(self) -> None:  # AC2
        cases = {
            "nothing": {"lib.js": LIB},
            "empty list": {"lib.js": LIB, ".axon/config.json": config()},
        }
        for name, files in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                base, dev = project(tmp, files)
                write(dev, "lib.js", LIB + "// note\n")
                outcome = check(base, dev)
                self.assertFalse(outcome.passed)
                self.assertIn("no verify commands", outcome.issues[0]["message"])

    def test_a_broken_config_fails_instead_of_falling_back(self) -> None:  # AC2
        with tempfile.TemporaryDirectory() as tmp:
            package = json.dumps({"scripts": {"test": "node -e 0"}})
            base, dev = project(tmp, {"package.json": package, ".axon/config.json": "{oops"})
            write(dev, "lib.js", LIB)
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertIn(".axon/config.json", outcome.issues[0]["message"])

    def test_edits_that_would_change_what_passing_means_are_refused(self) -> None:  # AC3
        files = {
            "lib.js": LIB,
            "package.json": json.dumps({"scripts": {"test": "node check.js"}}),
            "check.js": "process.exit(0);\n",
            "infra/prod.json": "{}\n",
            ".axon/config.json": config("node check.js", protected={"paths": ["infra/**"]}),
        }
        edits = {
            ".axon/config.json": config("true"),
            "package.json": json.dumps({"scripts": {"test": "true"}}),
            "infra/prod.json": '{"a": 1}\n',
            "node_modules/left/index.js": "module.exports = 1;\n",
            ".npmrc": "script-shell=/usr/bin/true\n",
        }
        for rel, text in edits.items():
            with self.subTest(rel), tempfile.TemporaryDirectory() as tmp:
                base, dev = project(tmp, files)
                write(dev, rel, text)
                with mock.patch.object(wc, "run_confined") as run:
                    outcome = check(base, dev)
                run.assert_not_called()
                self.assertFalse(outcome.passed)
                self.assertIn("protected", outcome.issues[0]["message"])
                self.assertIn(rel, outcome.issues[0]["message"])

    def test_a_package_change_that_keeps_the_scripts_is_allowed(self) -> None:  # AC3
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = project(tmp, {"package.json": '{"scripts": {"test": "node -e 0"}}'})
            write(dev, "package.json", '{"name": "x", "scripts": {"test": "node -e 0"}}')
            outcome = check(base, dev)
            self.assertTrue(outcome.passed, outcome.issues)

    def test_rewriting_an_old_test_to_hide_a_break_fails(self) -> None:  # AC4
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = project(tmp)
            write(dev, "lib.js", "exports.add = (a, b) => a * b * 2;\n")
            write(dev, "tests/add.test.js", TEST.replace("4);", "8);"))
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertEqual(outcome.issues[0]["kind"], "broke-existing")
            self.assertEqual(outcome.modified_existing_tests, ["tests/add.test.js"])
            outcome = check(base, dev, expected=("tests/add.test.js",))
            self.assertTrue(outcome.passed, outcome.issues)

    def test_dependencies_are_used_from_a_copy(self) -> None:  # AC5
        with tempfile.TemporaryDirectory() as tmp:
            deps = Path(tmp) / "source"
            write(deps, "node_modules/dep/index.js", "module.exports = 7;\n")
            script = (
                "require('node:assert').strictEqual(require('dep'), 7);\n"
                "require('node:fs').writeFileSync('node_modules/dep/cache', 'x');\n"
            )
            base, dev = project(
                tmp, {"check.js": script, ".axon/config.json": config("node check.js")}
            )
            write(dev, "lib.js", LIB)
            outcome = check(base, dev, deps=deps)
            self.assertTrue(outcome.passed, outcome.issues)
            self.assertFalse((deps / "node_modules/dep/cache").exists())

    def test_node_runs_without_home_files_or_internet(self) -> None:  # AC6
        secret = ROOT / "pipeline-checks/developer/CHECKSUMS"
        script = f"""
const assert = require('node:assert');
const fs = require('node:fs');
assert.throws(() => fs.readFileSync({json.dumps(str(secret))}), /EPERM/);
const socket = require('node:net').connect(443, '1.1.1.1');
socket.on('connect', () => process.exit(1));
socket.on('error', (e) => process.exit(e.code === 'EPERM' ? 0 : 2));
"""
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = project(
                tmp, {"check.js": script, ".axon/config.json": config("node check.js")}
            )
            write(dev, "lib.js", LIB)
            outcome = check(base, dev)
            self.assertTrue(outcome.passed, outcome.issues)

    def test_a_byte_order_mark_does_not_hide_a_script_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bom = "\ufeff"
            base, dev = project(tmp, {"package.json": bom + '{"scripts": {"test": "node -e 0"}}'})
            write(dev, "package.json", bom + '{"scripts": {"test": "true"}}')
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertIn("protected", outcome.issues[0]["message"])

    def test_an_unreadable_package_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = project(tmp)
            write(dev, "sub/package.json", "// not JSON\n{}")
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertIn("sub/package.json", outcome.issues[0]["message"])

    def test_every_usual_way_of_naming_a_protected_path_works(self) -> None:
        cases = {
            "jest.config.js": "pkg/jest.config.js",
            "*.config.js": "pkg/jest.config.js",
            "infra/": "infra/prod.json",
            "infra": "infra/prod.json",
            "./infra/**": "infra/prod.json",
            "**/*.{json,yml}": "infra/prod.json",
        }
        for pattern, rel in cases.items():
            with self.subTest(pattern), tempfile.TemporaryDirectory() as tmp:
                marker = config("echo ran; exit 9", protected={"paths": [pattern]})
                base, dev = project(tmp, {".axon/config.json": marker, rel: "1\n"})
                write(dev, rel, "2\n")
                outcome = check(base, dev)
                self.assertIn("protected", outcome.issues[0]["message"])
                self.assertNotIn("exited 9", outcome.issues[0]["message"])

    def test_a_wrong_shaped_config_fails_with_a_reason(self) -> None:
        cases = {
            "verify string": {".axon/config.json": '{"verify": "npm test"}'},
            "verify list": {".axon/config.json": '{"verify": ["x"]}'},
            "paths string": {".axon/config.json": config("true", protected={"paths": "infra/**"})},
            "patterns string": {".axon/config.json": config("true", tests={"patterns": "s/**"})},
            "scripts list": {"package.json": '{"scripts": ["a"]}'},
        }
        for name, files in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                base, dev = project(tmp, {"lib.js": LIB, **files})
                write(dev, "lib.js", LIB + "// note\n")
                outcome = check(base, dev)
                self.assertFalse(outcome.passed)
                self.assertEqual(outcome.issues[0]["kind"], "script-failure")

    def test_a_diff_that_breaks_the_restore_step_fails_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = project(
                tmp, {"lib.js": LIB, "tests/a.js": "", ".axon/config.json": config("true")}
            )
            shutil.rmtree(dev / "tests")
            write(dev, "tests", "now a file\n")
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertEqual(outcome.issues[0]["kind"], "script-failure")

    def test_unusual_dependency_layouts_work(self) -> None:
        script = "require('node:assert').strictEqual(require('dep'), 7);\n"
        files = {"check.js": script, ".axon/config.json": config("node check.js")}
        for layout in ("linked folder", "base already has node_modules"):
            with self.subTest(layout), tempfile.TemporaryDirectory() as tmp:
                deps = Path(tmp) / "source"
                if layout == "linked folder":
                    write(Path(tmp), "store/dep/index.js", "module.exports = 7;\n")
                    deps.mkdir()
                    (deps / "node_modules").symlink_to(Path(tmp) / "store")
                    base, dev = project(tmp, files)
                else:
                    write(deps, "node_modules/dep/index.js", "module.exports = 7;\n")
                    base, dev = project(tmp, {**files, "node_modules/old/index.js": ""})
                write(dev, "lib.js", LIB)
                outcome = check(base, dev, deps=deps)
                self.assertTrue(outcome.passed, outcome.issues)

    def test_files_in_the_home_folder_cannot_be_read(self) -> None:
        with tempfile.NamedTemporaryFile("w", dir=Path.home(), prefix=".pipeline-test-") as secret:
            script = (
                "require('node:assert').throws(() => require('node:fs')"
                f".readFileSync({json.dumps(secret.name)}), /EPERM/);\n"
            )
            with tempfile.TemporaryDirectory() as tmp:
                base, dev = project(
                    tmp, {"check.js": script, ".axon/config.json": config("node check.js")}
                )
                write(dev, "lib.js", LIB)
                outcome = check(base, dev)
                self.assertTrue(outcome.passed, outcome.issues)

    def test_a_node_in_a_shallow_home_folder_opens_nothing(self) -> None:
        for found in (".local/bin/node", ".asdf/shims/node", "bin/node"):
            with mock.patch.object(wc.shutil, "which", return_value=str(Path.home() / found)):
                self.assertEqual(wc._node_install(), [], found)

    def test_a_folder_name_cannot_satisfy_an_allow_pattern(self) -> None:
        guard = {"paths": ["infra/**"], "allow": ["infra/*.md"]}
        files = {"lib.js": LIB, ".axon/config.json": config("true", protected=guard)}
        for rel, allowed in (("infra/notes.md", True), ("infra/x.md/evil.tf", False)):
            with self.subTest(rel), tempfile.TemporaryDirectory() as tmp:
                base, dev = project(tmp, files)
                write(dev, rel, "x\n")
                self.assertEqual(check(base, dev).passed, allowed)

    def test_a_deeply_nested_package_file_is_refused_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base, dev = project(tmp)
            write(dev, "sub/package.json", "[" * 200_000 + "]" * 200_000)
            outcome = check(base, dev)
            self.assertFalse(outcome.passed)
            self.assertIn("sub/package.json", outcome.issues[0]["message"])

    def test_package_manager_settings_cannot_be_changed(self) -> None:
        settings = (
            ".yarnrc", ".yarnrc.yml", ".yarn/releases/y.cjs", ".pnpmfile.cjs",
            "pnpm-workspace.yaml",
        )
        for rel in settings:
            with self.subTest(rel), tempfile.TemporaryDirectory() as tmp:
                base, dev = project(tmp)
                write(dev, rel, "x\n")
                outcome = check(base, dev)
                self.assertFalse(outcome.passed)
                self.assertIn("protected", outcome.issues[0]["message"])

    def test_a_pipeline_run_may_not_edit_this_loader(self) -> None:
        self.assertTrue(wc.is_protected("tools/project_config.py"))
        self.assertTrue(wc.is_protected("tests/test_project_checks.py"))


if __name__ == "__main__":
    unittest.main()
