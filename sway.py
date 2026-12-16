"""Source and PyInstaller entry point."""

import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from sway_game.client.application import main

if __name__ == "__main__":
    main()
