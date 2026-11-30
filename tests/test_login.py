"""Meta sign-in flow around the embedded login window (no network, no real window)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bandcontrol import meta  # noqa: E402
from bandcontrol.login_window import EXIT_CLOSED, EXIT_UNAVAILABLE, is_callback  # noqa: E402

NATIVE = "native-sso-token"


class FakeWindow:
    """Stands in for the login window process."""

    def __init__(self, code=None, callback=None, home=None):
        self.code, self.callback, self.home = code, callback, home
        self.returncode = None
        self.polls = 0
        self.terminated = False

    def poll(self):
        self.polls += 1
        if self.polls >= 2:
            if self.callback:
                (self.home / meta.CALLBACK_FILE).write_text(self.callback, encoding="utf-8")
                self.callback = None
            self.returncode = self.code
        return self.returncode

    def terminate(self):
        self.terminated = True


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("BANDCONTROL_HOME", str(tmp_path))
    monkeypatch.setattr(meta, "tokens_query", lambda: (NATIVE, "etoken"))
    monkeypatch.setattr(meta, "decrypt_blob", lambda blob, native: f"frl:{blob}")
    monkeypatch.setattr(meta, "ar_login", lambda token: meta.MetaSession(token, "user", "device", 0))
    opened = []
    monkeypatch.setattr(meta.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setattr(meta.LinkHandler, "install", lambda self: None)
    return tmp_path, opened


def good_callback() -> str:
    return f"fb-viewapp://frl_login?token={meta.expected_callback_token(NATIVE)}&blob=BLOB"


def test_is_callback():
    assert is_callback("fb-viewapp://frl_login?token=a&blob=b")
    assert is_callback("FB-VIEWAPP://x")
    assert is_callback("https://www.meta.com/frl_login?x=1")
    assert not is_callback("https://auth.meta.com/login")


def test_sign_in_through_login_window(setup, monkeypatch):
    home, opened = setup
    window = FakeWindow(code=0, callback=good_callback(), home=home)
    monkeypatch.setattr(meta, "_start_login_window", lambda url: window)
    session = meta.sign_in(timeout=10)
    assert session.access_token == "frl:BLOB"
    assert opened == []  # the browser was never needed


def test_closing_the_window_cancels(setup, monkeypatch):
    home, opened = setup
    monkeypatch.setattr(meta, "_start_login_window", lambda url: FakeWindow(code=EXIT_CLOSED, home=home))
    with pytest.raises(meta.MetaAuthError, match="abgebrochen"):
        meta.sign_in(timeout=10)
    assert opened == []


def test_falls_back_to_browser_without_webview(setup, monkeypatch):
    home, opened = setup
    monkeypatch.setattr(meta, "_start_login_window", lambda url: FakeWindow(code=EXIT_UNAVAILABLE, home=home))

    def browser(url):
        opened.append(url)
        (home / meta.CALLBACK_FILE).write_text(good_callback(), encoding="utf-8")
    monkeypatch.setattr(meta.webbrowser, "open", browser)
    session = meta.sign_in(timeout=10)
    assert session.access_token == "frl:BLOB"
    assert opened and opened[0].startswith(meta.AUTH_ENTRY)


def test_wrong_token_is_rejected(setup, monkeypatch):
    home, _ = setup
    bad = "fb-viewapp://frl_login?token=0000000000000000&blob=BLOB"
    monkeypatch.setattr(meta, "_start_login_window", lambda url: FakeWindow(code=0, callback=bad, home=home))
    with pytest.raises(meta.MetaAuthError, match="nicht bestätigt"):
        meta.sign_in(timeout=10)
