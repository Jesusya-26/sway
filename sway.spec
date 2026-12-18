"""Bundle desktop resources and credential backends while excluding server-only packages."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH)
assets = root / "resources"
assert all((assets / "score" / f"{name}.ogg").is_file() for name in ("dusk", "crossing"))
datas = [(str(assets / x), "resources/" + x) for x in ("landscapes", "score", "fonts")]
datas.extend((str(path), "resources/cards") for path in (assets / "cards").glob("*.jpg"))
datas.append((str(assets / "entry.json"), "resources"))
datas.extend(
    [
        (str(assets / "back_and_buttons/icon.jpg"), "resources/back_and_buttons"),
        (str(root / "src/sway_game/content/cards.json"), "sway_game/content"),
        (str(root / "src/sway_game/content/rules.json"), "sway_game/content"),
        (str(root / "src/sway_game/content/patch.md"), "sway_game/content"),
    ]
)
for package in ("pygame_gui", "pygame"):
    datas += collect_data_files(package)
datas += copy_metadata("keyring")
a = Analysis(
    ["sway.py"],
    pathex=[str(root / "src")],
    datas=datas,
    hiddenimports=["keyring.backends.Windows", "websockets.asyncio.client"],
    excludes=["numpy", "tkinter", "psycopg", "pytest", "uvicorn", "fastapi", "mypy"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SWAY REMASTERED",
    console=False,
    icon="icon.ico",
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="SWAY REMASTERED", upx=False)
