"""`--runtime copilot` must fail fast, before any session starts, if Copilot CLI isn't ready."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import unittest
from unittest import mock

from tools import pipeline

READY_ENV = {"COPILOT_GITHUB_TOKEN": "a-token"}


class _BuildAdapterCalled(Exception):
    """Sentinel raised by a stubbed build_adapter so tests can assert it was reached."""


def _run_main(argv: list[str], env: dict[str, str]) -> tuple[Exception | None, str]:
    out, err = io.StringIO(), io.StringIO()
    build_adapter = mock.Mock(side_effect=_BuildAdapterCalled)
    with mock.patch.object(pipeline, "build_adapter", build_adapter), mock.patch.object(
        sys, "argv", ["tools/pipeline.py", *argv]
    ), mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(
        out
    ), contextlib.redirect_stderr(err):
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

    def test_claude_runtime_never_triggers_the_copilot_check(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            exc, _text = _run_main(["--runtime", "claude", "--quick"], {})
        self.assertIsInstance(exc, _BuildAdapterCalled)


if __name__ == "__main__":
    unittest.main()
