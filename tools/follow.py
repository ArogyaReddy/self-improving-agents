#!/usr/bin/env python3
"""Show a run's status lines from its output file, and stop when the run does.

`tail -f` never ends, so whatever watches it is left waiting on a finished run.
Usage: python3 tools/follow.py <file the run's output goes to>
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

SHOWN = ("▶", "✔", "✖", "⏸", "■", "verdict", "Status:", "Cost:", "Reason:", "Branch:", "Next:")
# A live run prints a heartbeat every 30s, so this much silence means it is gone.
QUIET_LIMIT_SEC = 300.0


def follow(log: Path, quiet_sec: float = QUIET_LIMIT_SEC, poll_sec: float = 1.0) -> int:
    """Return 0 when the run reports its status, 1 when it crashed or went silent."""
    offset, partial, crashed = 0, b"", False
    last_news = time.monotonic()
    while True:
        chunk = b""
        if log.is_file():
            with log.open("rb") as handle:
                handle.seek(offset)
                chunk = handle.read()
        if chunk:
            offset += len(chunk)
            last_news = time.monotonic()
            *lines, partial = (partial + chunk).split(b"\n")
            status = None
            for line in (raw.decode("utf-8", "replace") for raw in lines):
                crashed = crashed or line.startswith("Traceback")
                if crashed or any(mark in line for mark in SHOWN):
                    print(line, flush=True)
                if line.startswith("Status:"):
                    status = line.split()[-1]
            # The summary is written in one go at exit, so it is all in this read.
            if status:
                return 0
            continue
        quiet = time.monotonic() - last_news
        if crashed and quiet >= min(quiet_sec, 2.0):
            return 1
        if quiet >= quiet_sec:
            reason = f"no sign of life for {int(quiet_sec)}s: the run ended or was killed"
            print(f"✖ {reason}", flush=True)
            return 1
        time.sleep(poll_sec)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log", type=Path)
    return follow(parser.parse_args().log)


if __name__ == "__main__":
    sys.exit(main())
