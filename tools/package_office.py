"""Pack everything a second laptop needs into pipeline/axon-pipeline-office.zip.

Run `python3 tools/package_office.py` after changing the pipeline, then commit the zip.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.build_plugin import build  # noqa: E402

ZIP_PATH = ROOT / "pipeline" / "axon-pipeline-office.zip"
FOLDER = "axon-pipeline-office"


def package(zip_path: Path = ZIP_PATH) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve() / FOLDER
        build(stage / "plugin")
        for name in ("install.sh", "START-HERE.md"):
            shutil.copy2(ROOT / "tools" / "office" / name, stage / name)
        (stage / "install.sh").chmod(0o755)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(stage.parent))
    return zip_path


if __name__ == "__main__":
    print(f"Wrote {package()}")
