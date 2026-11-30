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

log = logging.getLogger("bandcontrol.login")

EXIT_DONE, EXIT_CLOSED, EXIT_UNAVAILABLE = 0, 2, 3


def is_callback(url: str) -> bool:
    return url.lower().startswith("fb-viewapp:") or "frl_login" in url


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
        window = webview.create_window("Mit Meta anmelden – BandControl", url, width=520, height=780,
                                       min_size=(420, 600), on_top=True)
        window_holder["window"] = window

        def settle():  # in front at first, then a normal window again
            try:
                window.on_top = False
            except Exception:
                pass
        window.events.loaded += settle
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
