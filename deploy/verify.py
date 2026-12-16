"""Verify the exact binaries referenced by both public manifests."""

import hashlib
import json
import re
import sys
from pathlib import Path


def verify(folder, tag, public=None):
    """Reject missing, corrupted or incorrectly versioned packages before deployment."""
    for name, template in (
        ("latest.json", "SWAY-Remastered-{}-win64.zip"),
        ("launcher-latest.json", "SWAY-Launcher-{}-win64.exe"),
    ):
        info = json.loads((folder / name).read_bytes())
        version = info["version"]
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise ValueError(version)
        if name == "latest.json" and "v" + version != tag:
            raise ValueError(tag)
        path = folder / template.format(version)
        digest = hashlib.sha256()
        with path.open("rb") as binary:
            while block := binary.read(1024 * 1024):
                digest.update(block)
        if info["size"] != path.stat().st_size or info["sha256"] != digest.hexdigest():
            raise ValueError(path)
        if public is None:
            continue
        directory = public if name == "latest.json" else public / "launcher"
        previous = directory / "latest.json"
        if previous.exists():
            old = json.loads(previous.read_bytes())
            if tuple(map(int, old["version"].split("."))) > tuple(map(int, version.split("."))):
                raise ValueError(f"Refusing downgrade of {name}")
            if old["version"] == version:
                if old != info and name == "latest.json":
                    raise ValueError("Game version already published with different content")
                if name == "launcher-latest.json":
                    continue
        if name == "launcher-latest.json":
            print(path.name)


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]) if len(sys.argv) > 3 else None)
