"""The Meta sign-in window (WebView2 via pywebview), run as its own process: `BandControl login <url>`.

Like Kinesis' MetaLoginView: Meta's page ends the sign-in by navigating to `fb-viewapp://frl_login?...`
(or a URL containing `frl_login`). A normal browser drops that silently (seen with Brave), so we show the
page in an embedded web view and catch that navigation ourselves. The URL goes to the callback file that
`meta.sign_in` is waiting for.

Exit codes: 0 = callback written, 2 = window closed without signing in, 3 = no web view available.
"""

from __future__ import annotations

import logging
import sys
import threading

log = logging.getLogger("bandcontrol.login")

EXIT_DONE, EXIT_CLOSED, EXIT_UNAVAILABLE = 0, 2, 3
TITLE = "Mit Meta anmelden – BandControl"


def is_callback(url: str) -> bool:
    return url.lower().startswith("fb-viewapp:") or "frl_login" in url


def bring_to_front() -> None:
    """Put the sign-in window in front once (it is started from a background program)."""
    if sys.platform != "win32":
        return
    import ctypes
    import time
    user32 = ctypes.windll.user32
    for _ in range(20):
        hwnd = user32.FindWindowW(None, TITLE)
        if hwnd:
            break
        time.sleep(0.1)
    else:
        return
    flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)   # HWND_TOPMOST ...
    user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)   # ... and right back to normal: now it is on top
    user32.SetForegroundWindow(hwnd)


def run(url: str) -> int:
    try:
        import webview
        from webview.platforms import edgechromium
    except Exception:
        log.exception("Anmeldefenster nicht verfügbar (pywebview/WebView2)")
        return EXIT_UNAVAILABLE

    from .meta import write_callback

    result = {"url": None}
    window_holder = {}
    original_start = edgechromium.EdgeChrome.on_navigation_start
    original_ready = edgechromium.EdgeChrome.on_webview_ready

    def caught(target: str) -> None:
        if result["url"] is not None:
            return
        result["url"] = target
        log.info("Meta-Anmeldung abgeschlossen, Rückgabe abgefangen")
        write_callback(target)
        window = window_holder.get("window")
        if window is not None:
            window.destroy()

    def on_navigation_start(self, sender, args):
        target = str(args.Uri)
        if is_callback(target):
            args.Cancel = True
            caught(target)
            return
        log.info("Anmeldefenster lädt %s", target.split("?")[0])
        original_start(self, sender, args)

    def on_webview_ready(self, sender, args):
        original_ready(self, sender, args)
        try:  # second safety net: WebView2 asks before handing a custom scheme to Windows
            def on_external(_, event):
                target = str(event.Uri)
                event.Cancel = True
                if is_callback(target):
                    caught(target)
            sender.CoreWebView2.LaunchingExternalUriScheme += on_external
        except Exception:
            log.debug("LaunchingExternalUriScheme nicht verfügbar", exc_info=True)

    edgechromium.EdgeChrome.on_navigation_start = on_navigation_start
    edgechromium.EdgeChrome.on_webview_ready = on_webview_ready
    # Popups ("in neuem Fenster") stay in this window instead of opening the normal browser.
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    try:
        window = webview.create_window(TITLE, url, width=520, height=780, min_size=(420, 600))
        window_holder["window"] = window
        # Not pywebview's on_top: switching it off again while Meta's page loads crashed WebView2
        # (seen when accepting the cookie banner). Plain Win32 calls once the window is shown are safe.
        window.events.shown += lambda: threading.Thread(target=bring_to_front, daemon=True).start()
        webview.start(gui="edgechromium", private_mode=True)
    except Exception:
        log.exception("Anmeldefenster konnte nicht starten")
        return EXIT_UNAVAILABLE if result["url"] is None else EXIT_DONE
    return EXIT_DONE if result["url"] else EXIT_CLOSED


def command(*extra: str) -> list[str]:
    """How to start this window as a separate process."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "login", *extra]
    from pathlib import Path
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    launcher = Path(__file__).resolve().parents[1] / "BandControl.pyw"
    return [str(pythonw if pythonw.exists() else python), str(launcher), "login", *extra]
