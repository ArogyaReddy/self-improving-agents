"""`--runtime copilot` must fail fast, before any session starts, if Copilot CLI isn't ready."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import pipeline

READY_ENV = {"COPILOT_GITHUB_TOKEN": "a-token"}


class _BuildAdapterCalled(Exception):
    """Sentinel raised by a stubbed build_adapter so tests can assert it was reached."""


NO_TOKEN_FILE = Path("/nonexistent/copilot-token")


def _run_main(
    argv: list[str], env: dict[str, str], token_file: Path = NO_TOKEN_FILE
) -> tuple[Exception | None, str]:
    out, err = io.StringIO(), io.StringIO()
    build_adapter = mock.Mock(side_effect=_BuildAdapterCalled)
    with mock.patch.object(pipeline, "build_adapter", build_adapter), mock.patch.object(
        sys, "argv", ["tools/pipeline.py", *argv]
    ), mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(
        out
    ), contextlib.redirect_stderr(err), mock.patch.object(
        pipeline, "COPILOT_TOKEN_FILE", token_file
    ):
        try:
            pipeline.main()
        except (SystemExit, _BuildAdapterCalled) as exc:
            return exc, out.getvalue() + err.getvalue()
    return None, out.getvalue() + err.getvalue()


class CopilotPreflightTests(unittest.TestCase):
    def test_missing_copilot_on_path_exits_before_any_session(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            exc, text = _run_main(["--runtime", "copilot", "--quick"], READY_ENV)
        self.assertIsInstance(exc, SystemExit)
        self.assertEqual(exc.code, 1)
        self.assertIn("Copilot CLI not found", text)

    def test_missing_token_exits_before_any_session(self) -> None:
        with mock.patch("shutil.which", return_value="/usr/local/bin/copilot"):
            exc, text = _run_main(["--runtime", "copilot", "--quick"], {})
        self.assertIsInstance(exc, SystemExit)
        self.assertEqual(exc.code, 1)
        self.assertIn("COPILOT_GITHUB_TOKEN", text)

    def test_whitespace_only_token_treated_as_unset(self) -> None:
        with mock.patch("shutil.which", return_value="/usr/local/bin/copilot"):
            exc, text = _run_main(
                ["--runtime", "copilot", "--quick"], {"COPILOT_GITHUB_TOKEN": "   "}
            )
        self.assertIsInstance(exc, SystemExit)
        self.assertEqual(exc.code, 1)
        self.assertIn("COPILOT_GITHUB_TOKEN", text)

    def test_ready_copilot_proceeds_to_build_adapter_unchanged(self) -> None:
        with mock.patch("shutil.which", return_value="/usr/local/bin/copilot"):
            exc, _text = _run_main(["--runtime", "copilot", "--quick"], READY_ENV)
        self.assertIsInstance(exc, _BuildAdapterCalled)

    def test_the_saved_token_file_is_used_when_the_variable_is_unset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            token_file = Path(tmp) / "token"
            token_file.write_text("saved-token\n", encoding="utf-8")
            seen: list[str | None] = []
            with mock.patch("shutil.which", return_value="/usr/local/bin/copilot"):
                with mock.patch.object(
                    pipeline.sys, "exit", side_effect=AssertionError("refused")
                ):
                    with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(
                        pipeline, "COPILOT_TOKEN_FILE", token_file
                    ):
                        pipeline._require_copilot_ready()
                        seen.append(os.environ.get("COPILOT_GITHUB_TOKEN"))

        self.assertEqual(seen, ["saved-token"])

    def test_claude_runtime_never_triggers_the_copilot_check(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            exc, _text = _run_main(["--runtime", "claude", "--quick"], {})
        self.assertIsInstance(exc, _BuildAdapterCalled)


if __name__ == "__main__":
    unittest.main()
