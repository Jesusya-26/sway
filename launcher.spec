"""Build a standalone launcher with optional publisher endpoints."""

import json
import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH)
defaults = root / "artifacts/launcher-defaults.json"
defaults.parent.mkdir(exist_ok=True)
sys.path.insert(0, str(root / "src"))
import pygame as pg
from sway_game.client.resources import CARDS, portrait_source, cover

# Independent crops keep opening a profile from decoding several full atlases.
portraits = defaults.parent / "launcher-portraits"
portraits.mkdir(exist_ok=True)
for key in CARDS:
    pg.image.save(cover(portrait_source(key), (384, 512)), str(portraits / f"{key}.png"))
defaults.write_text(
    json.dumps(
        {
            "updates": os.getenv("SWAY_RELEASE_URL", ""),
            "server": os.getenv("SWAY_GAME_URL", ""),
        }
    ),
    encoding="utf8",
)
datas = [
    (str(defaults), "."),
    (str(root / "resources/shinobi-way-logo.svg"), "resources"),
    (str(root / "resources/landscapes/bridge.png"), "resources/landscapes"),
    (str(portraits), "resources/portraits"),
    (str(root / "resources/launcher"), "resources/launcher"),
    (str(root / "resources/fonts"), "resources/fonts"),
    (str(root / "src/sway_game/content/cards.json"), "sway_game/content"),
    (str(root / "src/sway_game/content/rules.json"), "sway_game/content"),
    (str(root / "src/sway_game/content/patch.md"), "sway_game/content"),
] + copy_metadata("keyring")
a = Analysis(
    ["launcher.py"],
    pathex=[str(root / "src")],
    datas=datas,
    hiddenimports=["keyring.backends.Windows", "websockets.asyncio.client"],
    excludes=["numpy", "psycopg", "pytest", "uvicorn", "fastapi", "mypy", "pygame_gui"],
)
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SWAY Launcher",
    console=False,
    icon="icon.ico",
    upx=False,
)
