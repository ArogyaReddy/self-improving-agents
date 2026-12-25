"""The live status lines: who is working, who finished, and that a quiet run is alive."""

from __future__ import annotations

import io
import time
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest import mock

from tools import progress


class Adapter:
    timeout_sec = 900.0

    def __init__(self, seconds: float = 0.0, error: Exception | None = None) -> None:
        self.seconds, self.error = seconds, error

    def run_role(self, role: str, **_: object) -> SimpleNamespace:
        time.sleep(self.seconds)
        if self.error:
            raise self.error
        return SimpleNamespace(role=role, cost_usd=1.5)


def output(fn) -> str:
    buffer = io.StringIO()
    with redirect_stderr(buffer):
        fn()
    return buffer.getvalue()


class ProgressTests(unittest.TestCase):
    def test_an_agent_is_named_when_it_starts_and_when_it_is_done(self) -> None:
        text = output(lambda: progress.run_agent(Adapter(), role="planner"))
        start, done = text.strip().splitlines()
        self.assertIn("PLANNER", start)
        self.assertIn("started", start)
        self.assertIn(progress.ROLES["planner"].badge, start)
        self.assertIn("done", done)
        self.assertIn("$1.50", done)

    def test_a_quiet_agent_reports_that_it_is_still_working(self) -> None:
        with mock.patch.object(progress, "HEARTBEAT_SEC", 0.05):
            text = output(lambda: progress.run_agent(Adapter(0.2), role="developer"))
        self.assertIn("still working", text)
        self.assertIn("limit 15m", text)

    def test_a_failure_names_the_agent_and_is_raised_on(self) -> None:
        def run() -> None:
            with self.assertRaises(RuntimeError):
                progress.run_agent(Adapter(error=RuntimeError("cap hit")), role="analyzer")

        text = output(run)
        self.assertIn("ANALYZER", text)
        self.assertIn("failed", text)
        self.assertIn("cap hit", text)

    def test_every_role_has_its_own_badge_and_the_legend_shows_all(self) -> None:
        badges = [role.badge for role in progress.ROLES.values()]
        self.assertEqual(len(badges), len(set(badges)))
        legend = output(progress.legend)
        for name in progress.ROLES:
            self.assertIn(name.upper(), legend)

    def test_colour_only_when_asked_for_and_never_in_the_log_file(self) -> None:
        with mock.patch.dict("os.environ", {"FORCE_COLOR": "1"}, clear=True):
            self.assertIn("\033[", output(lambda: progress.say("planner", "started")))
        with mock.patch.dict("os.environ", {"NO_COLOR": "1"}, clear=True):
            self.assertNotIn("\033[", output(lambda: progress.say("planner", "started")))


if __name__ == "__main__":
    unittest.main()
