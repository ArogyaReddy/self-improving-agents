"""Restart under the pipeline's own Python when started with an older system python3."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ENV_PYTHON = Path.home() / ".axon" / "envs" / "self-improving-agents" / "bin" / "python"


def ensure_supported_python() -> None:
    if sys.version_info < (3, 12):  # noqa: UP036 - reached from the system python3
        if not ENV_PYTHON.is_file():
            raise SystemExit(f"Python 3.12 is required. Missing: {ENV_PYTHON}")
        os.execv(str(ENV_PYTHON), [str(ENV_PYTHON), *sys.argv])
    if "--python-version" in sys.argv:
        print(f"{sys.version_info.major}.{sys.version_info.minor}")
        raise SystemExit(0)
