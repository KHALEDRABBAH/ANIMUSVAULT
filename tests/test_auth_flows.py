"""Sections 8-9: browser session store + auth dialogs + redaction."""
import os

import pytest

from authentication.browser_session import BrowserSession, SessionStore
from authentication.credentials import CredentialStore


@pytest.fixture()
def session_store(tmp_path):
    return SessionStore(path=str(tmp_path / "sessions.bin"))


def test_browser_session_cookie_header():
    s = BrowserSession("example.com", {"sid": "abc", "tok": "xyz"})
    assert s.cookie_header() == "sid=abc; tok=xyz"


def test_browser_session_summary_is_redacted():
    s = BrowserSession("example.com", {"sid": "SECRETCOOKIEVALUE"})
    text = s.summary()
    assert "SECRETCOOKIEVALUE" not in text
    assert "<redacted>" in text


def test_session_store_roundtrip(session_store):
    s = BrowserSession("example.com", {"sid": "abc"}, "UA/1.0")
    assert session_store.save(s)
    loaded = session_store.get("example.com")
    assert loaded.cookies == {"sid": "abc"}
    assert loaded.user_agent == "UA/1.0"


def test_session_store_www_normalization(session_store):
    session_store.save(BrowserSession("www.example.com", {"a": "1"}))
    assert session_store.get("example.com") is not None
    assert session_store.get("www.example.com") is not None


def test_session_store_file_not_plaintext(tmp_path):
    path = str(tmp_path / "sessions.bin")
    store = SessionStore(path=path)
    store.save(BrowserSession("site.io", {"secretcookie": "TOPSECRET"}))
    raw = open(path, "rb").read()
    assert b"TOPSECRET" not in raw
    assert b"secretcookie" not in raw


def test_session_store_delete(session_store):
    session_store.save(BrowserSession("site.io", {"a": "1"}))
    assert session_store.delete("site.io")
    assert session_store.get("site.io") is None


def test_corrupt_session_store_starts_empty(tmp_path):
    path = str(tmp_path / "sessions.bin")
    with open(path, "wb") as f:
        f.write(b"garbage")
    store = SessionStore(path=path)
    assert store.domains() == []


def test_auth_prompt_dialog_choices(qapp):
    from ui.ui_components import AuthPromptDialog
    dlg = AuthPromptDialog("example.com", has_saved_session=True)
    assert dlg.choice == AuthPromptDialog.CANCELLED
    # all three options exposed for a saved session
    dlg._choose(AuthPromptDialog.USE_SESSION)
    assert dlg.choice == AuthPromptDialog.USE_SESSION

    dlg2 = AuthPromptDialog("example.com", has_saved_session=False)
    dlg2._show_credential_form()
    dlg2._user_edit.setText("user")
    dlg2._pass_edit.setText("pw")
    dlg2._remember_cb.setChecked(True)
    dlg2._submit_credentials()
    assert dlg2.choice == AuthPromptDialog.ENTER_CREDENTIALS
    assert dlg2.username == "user"
    assert dlg2.password == "pw"
    assert dlg2.remember is True


def test_credential_and_session_stores_are_separate(tmp_path):
    """Credentials (basic auth) and sessions (cookies) never mix stores."""
    cred = CredentialStore(path=str(tmp_path / "creds.bin"))
    ses = SessionStore(path=str(tmp_path / "sessions.bin"))
    cred.save("site.io", "u", "p")
    ses.save(BrowserSession("site.io", {"sid": "x"}))
    assert cred.get("site.io").password == "p"
    assert ses.get("site.io").cookies == {"sid": "x"}
    # no cross-contamination
    assert not hasattr(cred.get("site.io"), "cookies")
    assert not hasattr(ses.get("site.io"), "password")
