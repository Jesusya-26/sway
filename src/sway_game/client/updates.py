"""Install verified Windows releases without overwriting a running game."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit
from zipfile import ZipFile

import httpx

from sway_game import LAUNCHER_VERSION, SERVER

EXE = "SWAY REMASTERED.exe"
LIMIT = 1024**3


def version_key(version):
    """Sort numbered pre-releases before the corresponding stable release."""
    match = re.fullmatch(
        r"(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-(alpha|beta|rc)\.(\d{1,6}))?", version, re.ASCII
    )
    if not match:
        raise ValueError("Некорректная версия")
    a, b, c, stage, n = match.groups()
    return int(a), int(b), int(c), ("alpha", "beta", "rc", None).index(stage), int(n or 0)


@dataclass(frozen=True)
class Release:
    """Bind the Windows archive name to its version, byte count and SHA-256."""

    version: str
    size: int
    sha256: str

    def __post_init__(self):
        """Validate all untrusted manifest fields before deriving paths."""
        if not isinstance(self.version, str) or type(self.size) is not int or not 0 < self.size <= LIMIT:
            raise ValueError("Некорректное описание сборки")
        version_key(self.version)
        if not isinstance(self.sha256, str) or not re.fullmatch("[0-9a-f]{64}", self.sha256):
            raise ValueError("Некорректная контрольная сумма")

    @property
    def filename(self):
        """Return the archive name produced by tools/package.py."""
        return f"SWAY-Remastered-{self.version}-win64.zip"


def validate(feed):
    """Require a dedicated, authenticated HTTPS origin for every download."""
    url = urlsplit(feed)
    if url.scheme != "https" or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("Нужен HTTPS-адрес обновлений")


def check(feed, launcher=False):
    """Fetch bounded metadata from the configured server."""
    validate(feed)
    with httpx.stream("GET", feed + "/latest.json", timeout=12) as response:
        response.raise_for_status()
        data = bytearray()
        for block in response.iter_bytes(8192):
            data.extend(block)
            if len(data) > 8192:
                raise ValueError("Слишком большой файл версии")
        return (LauncherRelease if launcher else Release)(**json.loads(data))


def current(root):
    """Resolve the active installation, treating missing files as a fresh install."""
    try:
        version = (root / "current").read_text("ascii")
        version_key(version)
        if (root / version / EXE).is_file() and (root / version / "_internal").is_dir():
            return version
    except (OSError, ValueError):
        pass
    return ""


def _extract(archive, game):
    with ZipFile(archive) as z:
        if sum(item.file_size for item in z.infolist()) > 3 * LIMIT:
            raise ValueError("Слишком большой архив")
        for item in z.infolist():
            prefix, *parts = item.filename.split("/")
            if prefix != "SWAY REMASTERED" or any(
                p in (".", "..")
                or "\\" in p
                or ":" in p
                or p.endswith((" ", "."))
                or PureWindowsPath(p).is_reserved()
                for p in parts
            ):
                raise ValueError("Недопустимый путь в архиве")
            if item.is_dir():
                continue
            target = game.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(item) as source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
    if not (game / EXE).is_file() or not (game / "_internal").is_dir():
        raise ValueError("Неполная сборка")


def install(release, feed, root, progress):
    """Stage an entire release on the destination volume before switching the pointer."""
    validate(feed)
    root.mkdir(exist_ok=True, parents=True)
    if (root / "current").exists() and not current(root):
        stored = (root / "current").read_text("ascii")
        version_key(stored)
        if not (root / stored / ".sway-managed").is_file():
            raise FileExistsError(root / "current")
    with tempfile.TemporaryDirectory(dir=root) as work:
        stage = Path(work)
        archive = stage / "game.zip"
        download(release, feed, archive, progress)
        _extract(archive, stage / "game")
        (stage / "game" / ".sway-managed").write_text(release.sha256, "ascii")
        old = current(root)
        if old and version_key(old) >= version_key(release.version):
            raise ValueError("Версия уже установлена")
        dest = root / release.version
        if dest.exists():
            if not (dest / ".sway-managed").is_file() or current(root) == release.version:
                raise FileExistsError(dest)
            dest.rename(stage / "incomplete")
        (stage / "game").rename(dest)
        (stage / "current").write_text(release.version, "ascii")
        (stage / "current").replace(root / "current")
        if old and (root / old / ".sway-managed").is_file() and not (root / old).is_junction():
            shutil.rmtree(root / old, ignore_errors=True)


LAUNCHER_FEED = SERVER + "/releases/launcher"


class LauncherRelease(Release):
    """Describe a single-file, independently versioned launcher."""

    @property
    def filename(self):
        """Return the version-specific executable, never a URL from a manifest."""
        return f"SWAY-Launcher-{self.version}-win64.exe"


def download(release, feed, target, progress):
    """Stream a bounded file and check it before extraction or execution."""
    validate(feed)
    digest = hashlib.sha256()
    with target.open("xb") as out:
        with httpx.stream("GET", feed + "/" + release.filename, timeout=30) as response:
            response.raise_for_status()
            for block in response.iter_bytes(256 * 1024):
                if out.tell() + len(block) > release.size:
                    raise ValueError("Размер файла не совпадает")
                digest.update(block)
                out.write(block)
                progress(out.tell())
        if out.tell() != release.size or digest.hexdigest() != release.sha256:
            raise ValueError("Контрольная сумма не совпадает")


# Pass paths as data. Windows locks the running PyInstaller parent until the
# child has returned and the temporary runtime directory is cleaned up.
_REPLACE = r"""
$ErrorActionPreference = 'Stop'
$target = $env:SWAY_TARGET
$staged = $env:SWAY_STAGED
$backup = $staged + '.previous'
try {
    $stream=[IO.File]::OpenRead($staged)
    $sha=[Security.Cryptography.SHA256]::Create()
    try { $hash=[BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
    finally { $stream.Dispose(); $sha.Dispose() }
    if ($hash -ne $env:SWAY_DIGEST) { throw 'Invalid checksum' }
    for ($i=0; $i -lt 240; $i++) {
        try {
            [IO.File]::Replace($staged,$target,$backup)
            break
        } catch [IO.IOException], [UnauthorizedAccessException] { [Threading.Thread]::Sleep(250) }
    }
    if ([IO.File]::Exists($staged)) { throw 'Launcher locked' }
    try {
        $config=[Diagnostics.ProcessStartInfo]::new($target,'--smoke-test')
        $config.UseShellExecute=$false
        $config.CreateNoWindow=$true
        $p=[Diagnostics.Process]::Start($config)
        if (-not $p.WaitForExit(60000) -or $p.ExitCode -ne 0) { throw 'Smoke test failed' }
    } catch {
        [IO.File]::Replace($backup,$target,$staged)
        throw
    }
    [IO.File]::Delete($backup)
    [Diagnostics.Process]::Start($target)
} catch {
    if ([IO.File]::Exists($target)) { [Diagnostics.Process]::Start($target,'--update-failed') }
}
"""


def replace_launcher(release, progress):
    """Check a newer build from the publisher and hand off to an independent process."""
    if (
        sys.platform != "win32"
        or not getattr(sys, "frozen", False)
        or not isinstance(release, LauncherRelease)
    ):
        raise ValueError("Standalone launcher required")
    if version_key(release.version) <= version_key(LAUNCHER_VERSION):
        raise ValueError("Stale launcher")
    target = Path(sys.executable)
    staged = target.with_name(".sway-" + os.urandom(16).hex() + ".exe")
    try:
        download(release, LAUNCHER_FEED, staged, progress)
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.Popen(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _REPLACE],
            env={
                **os.environ,
                "SWAY_TARGET": str(target),
                "SWAY_STAGED": str(staged),
                "SWAY_DIGEST": release.sha256,
                "PYINSTALLER_RESET_ENVIRONMENT": "1",
            },
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except Exception:
        staged.unlink(missing_ok=True)
        raise
