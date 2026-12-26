"""Unit tests for the autostart opt-out helper and the pipeline-autostart.sh hook."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pipeline import autostart_opt_out

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "pipeline" / "hooks" / "pipeline-autostart.sh"


def make_project_repo(tmp: str, name: str = "project") -> Path:
    """A minimal git repo that passes validate_project_target for --project runs."""
    project = Path(tmp) / name
    (project / ".axon").mkdir(parents=True)
    (project / ".axon" / "config.json").write_text(
        json.dumps({"verify": {"commands": ["true"]}}), encoding="utf-8"
    )
    subprocess.run(["git", "init", "-q", "-b", "main", str(project)], check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=project, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=project, check=True)
    subprocess.run(["git", "add", "."], cwd=project, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=project, check=True)
    return project


def run_hook(
    stdin_text: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    full_env = dict(os.environ)
    full_env.pop("PIPELINE_AUTOSTART", None)
    if env:
        full_env.update(env)
    return subprocess.run(
        ["bash", str(HOOK)],
        input=stdin_text,
        capture_output=True,
        text=True,
        env=full_env,
        check=False,
    )


class AutostartOptOutTests(unittest.TestCase):
    def test_on_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {}, clear=False
        ):
            os.environ.pop("PIPELINE_AUTOSTART", None)
            self.assertFalse(autostart_opt_out(Path(tmp)))

    def test_marker_file_opts_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.pop("PIPELINE_AUTOSTART", None)
            (Path(tmp) / ".pipeline-no-autostart").write_text("", encoding="utf-8")
            self.assertTrue(autostart_opt_out(Path(tmp)))

    def test_env_var_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for value in ("0", "false", "FALSE", "False"):
                with mock.patch.dict(os.environ, {"PIPELINE_AUTOSTART": value}):
                    self.assertTrue(autostart_opt_out(Path(tmp)), value)
            for value in ("1", "true", "", "yes"):
                with mock.patch.dict(os.environ, {"PIPELINE_AUTOSTART": value}):
                    self.assertFalse(autostart_opt_out(Path(tmp)), value)


def run_check_autostart(project: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop("PIPELINE_AUTOSTART", None)
    return subprocess.run(
        ["python3", str(ROOT / "tools" / "pipeline.py"), "--project", str(project),
         "--check-autostart"],
        capture_output=True, text=True, check=False, env=env,
    )


class CheckAutostartCliTests(unittest.TestCase):
    def test_prints_on_and_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project_repo(tmp)
            self.assertEqual(run_check_autostart(project).stdout.strip(), "on")

            (project / ".pipeline-no-autostart").write_text("", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=project, check=True)
            subprocess.run(["git", "commit", "-qm", "opt out"], cwd=project, check=True)
            res_off = run_check_autostart(project)
            self.assertEqual(res_off.returncode, 0)
            self.assertEqual(res_off.stdout.strip(), "off")

    def test_readonly_project_directory_still_reports_and_never_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project_repo(tmp)
            marker = project / ".pipeline-no-autostart"
            self.assertFalse(marker.exists())
            os.chmod(project, 0o555)
            try:
                res = run_check_autostart(project)
                self.assertEqual(res.returncode, 0)
                self.assertEqual(res.stdout.strip(), "on")
                self.assertFalse(marker.exists())
            finally:
                os.chmod(project, 0o755)


class PipelineAutostartHookTests(unittest.TestCase):
    def test_injects_additional_context_when_not_opted_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = json.dumps({"cwd": tmp, "prompt": "add a login page"})
            res = run_hook(payload)
            self.assertEqual(res.returncode, 0)
            out = json.loads(res.stdout)
            self.assertEqual(
                out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit"
            )
            self.assertIn("/pipeline", out["hookSpecificOutput"]["additionalContext"])

    def test_marker_file_suppresses_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".pipeline-no-autostart").write_text("", encoding="utf-8")
            payload = json.dumps({"cwd": tmp})
            res = run_hook(payload)
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, "")

    def test_env_var_suppresses_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = json.dumps({"cwd": tmp})
            res = run_hook(payload, env={"PIPELINE_AUTOSTART": "0"})
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, "")

    def test_malformed_or_empty_or_non_json_stdin_never_crashes(self) -> None:
        for bad_stdin in ("", "not json", "{", "[1, 2, 3]", '"just a string"', "{}"):
            with self.subTest(stdin=bad_stdin):
                res = run_hook(bad_stdin)
                self.assertEqual(res.returncode, 0)
                self.assertEqual(res.stdout, "")


if __name__ == "__main__":
    unittest.main()
