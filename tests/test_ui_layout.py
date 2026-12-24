"""ISS-0011: the chat page fits a phone screen and requests no missing favicon."""

from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

from tests.support import needs_host

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "practice-repo"))
from mini_roll.server import create_server  # noqa: E402


@needs_host
class UILayoutTests(unittest.TestCase):
    def test_no_horizontal_scroll_and_no_console_errors(self) -> None:
        server = create_server(port=0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            for width in (320, 390, 1280):
                page = browser.new_page(viewport={"width": width, "height": 800})
                errors: list[str] = []
                page.on("console", lambda m, log=errors: m.type == "error" and log.append(m.text))
                page.goto(url)
                for text in ("preview payroll", "set rate Maya Lin to 26"):
                    page.fill("#message-input", text)
                    page.click("#send-btn")
                page.wait_for_load_state("networkidle")
                # Measured with clipping switched off, so overflow cannot be merely hidden.
                scroll = page.evaluate(
                    "(document.documentElement.style.overflowX = 'visible',"
                    " document.body.style.overflowX = 'visible',"
                    " document.documentElement.scrollWidth)"
                )
                self.assertLessEqual(scroll, width, f"horizontal scroll at {width}px")
                self.assertEqual(errors, [], f"console errors at {width}px")
            browser.close()


if __name__ == "__main__":
    unittest.main()
