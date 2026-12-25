"""Following a run must end when the run ends, or when it has plainly died."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from tools.follow import follow


def watch(text: str, quiet_sec: float = 5.0) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "run.log"
        log.write_text(text, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = follow(log, quiet_sec=quiet_sec, poll_sec=0.01)
        return code, out.getvalue()


START = "[1] 🟩 DEVELOPER ▶ started - writes the code\n"


class FollowTests(unittest.TestCase):
    def test_it_stops_at_the_final_status(self) -> None:
        code, out = watch(START + "Status:  DONE\nCost:    $0.14 | Calls: 2\nBranch:  task/x\n")
        self.assertEqual(code, 0)
        self.assertIn("▶ started", out)
        self.assertIn("Branch:  task/x", out)

    def test_heartbeats_and_noise_are_left_out(self) -> None:
        _, out = watch(START + "[2] 🟩 DEVELOPER … still working (30s)\nnoise\nStatus:  DONE\n")
        self.assertNotIn("still working", out)
        self.assertNotIn("noise", out)

    def test_a_crash_ends_it_with_an_error(self) -> None:
        code, out = watch(START + "Traceback (most recent call last):\nRuntimeError: dirty\n")
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: dirty", out)

    def test_a_silent_run_is_reported_dead_instead_of_waited_on(self) -> None:
        code, out = watch(START, quiet_sec=0.05)
        self.assertEqual(code, 1)
        self.assertIn("no sign of life", out)

    def test_a_log_that_never_appears_ends_too(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(follow(Path("/nonexistent/log"), 0.05, 0.01), 1)


if __name__ == "__main__":
    unittest.main()
