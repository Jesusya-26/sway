"""Zip the Windows build with the guide and verify every file before distribution."""

import json
import sys
from hashlib import file_digest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from sway_game import VERSION  # noqa: E402

folder = root / "artifacts/windows/SWAY REMASTERED"
target = root / f"artifacts/SWAY-Remastered-{VERSION}-win64.zip"
guide = root / "docs/SWAY REMASTERED — Правила и карты.docx"


def write_manifest():
    """Publish metadata for the exact archive next to the checksum."""
    with target.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    release = dict(version=VERSION, size=target.stat().st_size, sha256=digest)
    target.with_name("latest.json").write_text(json.dumps(release, indent=2), encoding="ascii")
    print(target.name, target.stat().st_size, digest)


def package():
    """Build and verify the Windows release archive, then write its SHA-256 checksum.

    Require the existing PyInstaller directory and include the guide, license and launch notes
    alongside the executable.
    """
    if not (folder / "SWAY REMASTERED.exe").is_file() or not (folder / "_internal").is_dir():
        raise FileNotFoundError("Run PyInstaller before packaging")
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=6) as out:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                out.write(f, f.relative_to(folder.parent))
        out.write(guide, folder.name + "/" + guide.name)
        out.write(root / "LICENSE.md", folder.name + "/LICENSE.md")
        out.writestr(
            folder.name + "/Запуск.txt",
            (
                f"SWAY REMASTERED  •  {VERSION}\r\n\r\n"
                "Распакуйте архив целиком. Запустите SWAY REMASTERED.exe рядом с папкой _internal.\r\n"
                "Локальная игра доступна без учётной записи. Оба игрока используют один компьютер.\r\n"
                "Нажмите «Резерв» для просмотра отряда. Перетащите бойца на точку или выберите портрет и точку.\r\n"
                "ПКМ открывает свою карту или отменяет выбор. Для боя нажмите на название точки.\r\n\r\n"
                "Для игры по сети сохраните HTTPS-адрес сервера организатора в настройках. "
                "Вернитесь в главное меню, войдите через Telegram и откройте сетевую игру.\r\n\r\n"
                "© Ruslan Babayev, 2022\r\n"
            ).encode("utf-8-sig"),
        )
    with ZipFile(target) as z:
        corrupt = z.testzip()
        if corrupt:
            raise OSError("Corrupt file: " + corrupt)
    write_manifest()


if __name__ == "__main__":
    package()
