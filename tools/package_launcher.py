"""Publish the self-update files separately from game releases."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from sway_game import LAUNCHER_VERSION  # noqa: E402


def package():
    """Stage a stable URL for first installs and an immutable version for updates."""
    folder = root / "artifacts/launcher"
    folder.mkdir(exist_ok=True, parents=True)
    target = folder / f"SWAY-Launcher-{LAUNCHER_VERSION}-win64.exe"
    shutil.copyfile(root / "artifacts/SWAY Launcher.exe", target)
    with target.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    (folder / "latest.json").write_text(
        json.dumps(dict(version=LAUNCHER_VERSION, size=target.stat().st_size, sha256=digest), indent=2),
        encoding="ascii",
    )


if __name__ == "__main__":
    package()
