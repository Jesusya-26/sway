"""Render the release Markdown offline in either desktop application."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from sway_game import VERSION
from sway_game.client import resources
from sway_game.client.ui import wrapped_lines

BUNDLED = Path(__file__).parents[1] / "content" / "patch.md"


class PatchNotes:
    """Read one release's notes and share dismissal between the launcher and game."""

    def __init__(self, root: Path | None = None, version: str = ""):
        """Prefer the installed game's text so future updates work with older launchers."""
        self.page = 0
        self.version = version or VERSION
        self.text = ""
        if root and version:
            self.text = _read(root / version / "_internal" / "sway_game" / "content" / "patch.md")
        if not self.text:
            self.version = VERSION
            self.text = _read(BUNDLED)
        self.marker = resources.HOME / "patch-seen.txt"
        self.identity = self.version + "-" + sha256(self.text.encode()).hexdigest()

    def unread(self) -> bool:
        """Treat an edited draft or a new version as a new announcement."""
        return bool(self.text and _read(self.marker) != self.identity)

    def dismiss(self):
        """Keep the menu usable even when the profile directory is read-only."""
        try:
            self.marker.parent.mkdir(exist_ok=True, parents=True)
            self.marker.write_text(self.identity, "ascii")
        except OSError:
            pass

    def draw(self, u, font, heading, body):
        """Lay out the same headings and bullets using each application's own font."""
        pages = _pages(self.text, font, u.px(1010))
        self.page = max(0, min(self.page, len(pages) - 1))
        for y, kind, line in pages[self.page]:
            if kind == "heading":
                u.text(line, 191, y, 24, heading, True, "left", 1058)
            else:
                if kind == "bullet":
                    u.diamond(202, y, 4, heading)
                u.text(line, 223, y, 20, body, False, "left", 1010)
        if len(pages) > 1:
            u.text(f"{self.page + 1}  /  {len(pages)}", 392, 692, 19, body, True)
        return len(pages)


def _read(path):
    try:
        with path.open(encoding="utf-8-sig") as file:
            text = file.read(65537)
            return text.strip() if len(text) <= 65536 and "\x00" not in text else ""
    except (OSError, UnicodeError):
        return ""


@lru_cache(maxsize=4)
def _pages(text, font, width):
    """Wrap Markdown paragraphs at actual glyph widths and keep short bullets together."""
    pages: list[list[tuple[int, str, str]]] = [[]]
    y = 187
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        if raw.startswith("#"):
            if y > 592:
                pages.append([])
                y = 187
            if pages[-1]:
                y += 10
            pages[-1].append((y, "heading", raw.lstrip("# ")))
            y += 34
            continue
        bullet = raw.startswith(("- ", "* "))
        lines = list(wrapped_lines(raw[2:] if bullet else raw, font, width))
        if y + 26 * (len(lines) - 1) > 637 and pages[-1] and pages[-1][-1][1] != "heading":
            pages.append([])
            y = 187
        for i, line in enumerate(lines):
            if y > 637:
                pages.append([])
                y = 187
            pages[-1].append((y, "bullet" if bullet and not i else "text", line))
            y += 26
        y += 5
    return pages
