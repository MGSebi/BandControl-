"""Keyboard, media and mouse output on Windows (SendInput via ctypes).

`Actions` is the interface the controller uses; `WindowsActions` implements it,
`RecordingActions` records calls for tests.
"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger("bandcontrol.actions")

VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11, "alt": 0x12, "pause": 0x13,
    "capslock": 0x14, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23,
    "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C, "insert": 0x2D,
    "delete": 0x2E, "win": 0x5B, "apps": 0x5D,
    "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "media_next": 0xB0, "media_prev": 0xB1,
    "media_stop": 0xB2, "media_play_pause": 0xB3, "browser_back": 0xA6, "browser_forward": 0xA7,
    "plus": 0xBB, "comma": 0xBC, "minus": 0xBD, "period": 0xBE,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
VK.update({chr(c): c for c in range(ord("0"), ord("9") + 1)})
VK.update({chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)})
VK.update({"control": VK["ctrl"], "strg": VK["ctrl"], "windows": VK["win"], "super": VK["win"], "return": VK["enter"],
           "pgup": VK["pageup"], "pgdn": VK["pagedown"], "del": VK["delete"]})

# Keys that need KEYEVENTF_EXTENDEDKEY.
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D, 0xA6, 0xA7,
            0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}


def parse_combo(text: str) -> list[int]:
    """'ctrl+win+left' -> [VK_CONTROL, VK_LWIN, VK_LEFT]."""
    codes = []
    for part in text.lower().replace(" ", "").split("+"):
        if not part:
            continue
        if part not in VK:
            raise ValueError(f"Unbekannte Taste: '{part}'")
        codes.append(VK[part])
    if not codes:
        raise ValueError("Leere Tastenkombination")
    return codes


class Actions:
    def keys(self, combo: str) -> None: ...
    def mouse_button(self, button: str, down: bool) -> None: ...
    def scroll(self, notches: int) -> None: ...
    def type_text(self, text: str) -> None: ...
    def cursor_position(self) -> tuple[int, int] | None: ...
    def move_cursor(self, x: float, y: float) -> tuple[int, int]: ...
    def pixels_per_point(self) -> float: return 1.0


class RecordingActions(Actions):
    def __init__(self, width: int = 1920, height: int = 1080):
        self.calls: list[tuple] = []
        self.width, self.height = width, height
        self.position = (width // 2, height // 2)

    def keys(self, combo):
        parse_combo(combo)
        self.calls.append(("keys", combo))

    def mouse_button(self, button, down):
        self.calls.append(("mouse", button, down))

    def scroll(self, notches):
        self.calls.append(("scroll", notches))

    def type_text(self, text):
        self.calls.append(("text", text))

    def cursor_position(self):
        return self.position

    def move_cursor(self, x, y):
        self.position = (max(0, min(self.width - 1, round(x))), max(0, min(self.height - 1, round(y))))
        self.calls.append(("move", self.position))
        return self.position


if sys.platform == "win32":
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x0001, 0x0002
    MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
    MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_WHEEL = 0x0008, 0x0010, 0x0800
    MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
    KEYEVENTF_UNICODE = 0x0004
    MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT

    def enable_dpi_awareness() -> None:
        try:
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                pass

    def _keyboard_input(vk: int, flags: int) -> INPUT:
        item = INPUT()
        item.type = INPUT_KEYBOARD
        item.ki = KEYBDINPUT(vk, 0, flags, 0, 0)
        return item

    def _mouse_input(dx: int, dy: int, data: int, flags: int) -> INPUT:
        item = INPUT()
        item.type = INPUT_MOUSE
        item.mi = MOUSEINPUT(dx, dy, data, flags, 0, 0)
        return item

    class WindowsActions(Actions):
        def _send(self, inputs: list[INPUT]) -> None:
            array = (INPUT * len(inputs))(*inputs)
            if user32.SendInput(len(inputs), array, ctypes.sizeof(INPUT)) != len(inputs):
                log.warning("SendInput wurde blockiert (z. B. von einem Admin-Fenster): %s", ctypes.get_last_error())

        @staticmethod
        def _key(vk: int, up: bool) -> INPUT:
            flags = (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0) | (KEYEVENTF_KEYUP if up else 0)
            return _keyboard_input(vk, flags)

        def keys(self, combo: str) -> None:
            codes = parse_combo(combo)
            self._send([self._key(c, False) for c in codes] + [self._key(c, True) for c in reversed(codes)])

        def mouse_button(self, button: str, down: bool) -> None:
            if button == "left":
                flag = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
            elif button == "middle":
                flag = MOUSEEVENTF_MIDDLEDOWN if down else MOUSEEVENTF_MIDDLEUP
            else:
                flag = MOUSEEVENTF_RIGHTDOWN if down else MOUSEEVENTF_RIGHTUP
            self._send([_mouse_input(0, 0, 0, flag)])

        def type_text(self, text: str) -> None:
            inputs = []
            for char in text.replace("\r\n", "\n"):
                if char == "\n":
                    inputs += [self._key(VK["enter"], False), self._key(VK["enter"], True)]
                    continue
                data = char.encode("utf-16-le")
                for i in range(0, len(data), 2):  # surrogate pairs become two units
                    unit = int.from_bytes(data[i:i + 2], "little")
                    down = INPUT()
                    down.type = INPUT_KEYBOARD
                    down.ki = KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0)
                    up = INPUT()
                    up.type = INPUT_KEYBOARD
                    up.ki = KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
                    inputs += [down, up]
            for start in range(0, len(inputs), 200):
                self._send(inputs[start:start + 200])

        def scroll(self, notches: int) -> None:
            data = ctypes.c_ulong(notches * 120 & 0xFFFFFFFF).value
            self._send([_mouse_input(0, 0, data, MOUSEEVENTF_WHEEL)])

        def cursor_position(self) -> tuple[int, int] | None:
            point = wintypes.POINT()
            if not user32.GetCursorPos(ctypes.byref(point)):
                return None
            return point.x, point.y

        def move_cursor(self, x: float, y: float) -> tuple[int, int]:
            left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
            top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
            width = max(1, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
            height = max(1, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
            tx = max(left, min(left + width - 1, round(x)))
            ty = max(top, min(top + height - 1, round(y)))
            nx = round((tx - left) * 65535 / max(1, width - 1))
            ny = round((ty - top) * 65535 / max(1, height - 1))
            self._send([_mouse_input(nx, ny, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)])
            return tx, ty

        def pixels_per_point(self) -> float:
            try:
                return user32.GetDpiForSystem() / 96.0
            except Exception:
                return 1.0
else:
    def enable_dpi_awareness() -> None:
        pass

    WindowsActions = None  # type: ignore
