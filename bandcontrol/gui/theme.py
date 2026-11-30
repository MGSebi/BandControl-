"""Colors, fonts and icon glyphs for the dark, gray UI."""

from __future__ import annotations

import os
import sys
from functools import lru_cache

BG = "#111113"
SIDEBAR = "#161618"
SURFACE = "#1b1b1e"
SURFACE_2 = "#232327"
SURFACE_3 = "#2d2d32"
HOVER = "#2a2a2f"
BORDER = "#29292e"
TEXT = "#ececee"
TEXT_2 = "#a3a3aa"
TEXT_3 = "#6f6f77"
PRIMARY = "#e4e4e7"
PRIMARY_HOVER = "#ffffff"
PRIMARY_TEXT = "#111113"
DANGER = "#3a2224"
DANGER_HOVER = "#4a2a2d"
DANGER_TEXT = "#f2a7a2"
FLASH = "#3a3a41"

OK = "#4fbf7f"
WARN = "#e0a43a"
ERR = "#e05a52"
INFO = "#6d9eeb"
OFF = "#6b6c73"

STATE_COLORS = {"connected": OK, "mouse": INFO, "paused": WARN, "error": ERR, "offline": OFF}
STATE_LABELS = {"connected": "Verbunden", "mouse": "Maus-Modus", "paused": "Pausiert", "error": "Problem",
                "offline": "Nicht verbunden"}

# Segoe Fluent Icons / MDL2 code points.
ICONS = {
    "overview": "\ue80f", "setup": "\ue702", "bindings": "\ue7c9", "commands": "\ue943", "settings": "\ue713",
    "updates": "\ue895", "add": "\ue710", "delete": "\ue74d", "edit": "\ue70f", "up": "\ue74a", "down": "\ue74b",
    "play": "\ue768", "record": "\ue7c8", "folder": "\ue8b7", "copy": "\ue8c8", "check": "\ue73e",
    "link": "\ue71b", "search": "\ue721", "info": "\ue946", "chevron": "\ue70d", "close": "\ue711",
}

_FAMILIES: set[str] | None = None


def _families() -> set[str]:
    global _FAMILIES
    if _FAMILIES is None:
        import tkinter.font
        try:
            _FAMILIES = set(tkinter.font.families())
        except Exception:
            _FAMILIES = set()
    return _FAMILIES


def family(display: bool = False) -> str:
    wanted = ["Segoe UI Variable Display" if display else "Segoe UI Variable Text", "Segoe UI", "Helvetica"]
    return next((f for f in wanted if f in _families()), "TkDefaultFont")


def font(size: int = 13, weight: str = "normal", display: bool = False):
    import customtkinter as ctk
    return ctk.CTkFont(family=family(display or size >= 20), size=size, weight=weight)


def mono(size: int = 12):
    import customtkinter as ctk
    fam = next((f for f in ("Cascadia Mono", "Consolas", "Courier New") if f in _families()), "TkFixedFont")
    return ctk.CTkFont(family=fam, size=size)


def _icon_font_path() -> str | None:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in ("SegoeIcons.ttf", "segmdl2.ttf"):
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path):
            return path
    return None


@lru_cache(maxsize=128)
def icon_pil(name: str, size: int = 18, color: str = TEXT_2):
    """The glyph as a PIL image (rendered at 3x for sharpness), or None without the icon font."""
    path = _icon_font_path() if sys.platform == "win32" else None
    if not path or name not in ICONS:
        return None
    from PIL import Image, ImageDraw, ImageFont
    scale = 3
    px = size * scale
    image = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    glyph_font = ImageFont.truetype(path, int(px * 0.86))
    draw = ImageDraw.Draw(image)
    box = draw.textbbox((0, 0), ICONS[name], font=glyph_font)
    x = (px - (box[2] - box[0])) / 2 - box[0]
    y = (px - (box[3] - box[1])) / 2 - box[1]
    draw.text((x, y), ICONS[name], font=glyph_font, fill=color)
    return image


_CTK_ICONS: dict = {}


def icon(name: str, size: int = 18, color: str = TEXT_2):
    key = (name, size, color)
    if key not in _CTK_ICONS:
        image = icon_pil(name, size, color)
        if image is None:
            _CTK_ICONS[key] = None
        else:
            import customtkinter as ctk
            _CTK_ICONS[key] = ctk.CTkImage(light_image=image, dark_image=image, size=(size, size))
    return _CTK_ICONS[key]
