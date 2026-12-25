"""Section 9: credential store tests (Windows DPAPI machine)."""
import os

import pytest

from authentication.credentials import CredentialStore, Credential, redact_domain


@pytest.fixture()
def store(tmp_path):
    return CredentialStore(path=str(tmp_path / "creds.bin"))


def test_save_get_roundtrip(store):
    assert store.save("Example.com", "user@mail", "s3cret-pass")
    cred = store.get("example.com")   # domain is normalized to lowercase
    assert cred is not None
    assert cred.username == "user@mail"
    assert cred.password == "s3cret-pass"


def test_persistence_across_instances(tmp_path):
    path = str(tmp_path / "creds.bin")
    s1 = CredentialStore(path=path)
    s1.save("site.io", "alice", "pw1")
    s2 = CredentialStore(path=path)
    assert s2.get("site.io").password == "pw1"


def test_store_file_is_not_plaintext(tmp_path):
    path = str(tmp_path / "creds.bin")
    s = CredentialStore(path=path)
    s.save("site.io", "alice", "supersecretvalue123")
    raw = open(path, "rb").read()
    assert b"supersecretvalue123" not in raw
    assert b"alice" not in raw


def test_delete(store):
    store.save("site.io", "u", "p")
    assert store.delete("site.io")
    assert store.get("site.io") is None
    assert not store.delete("site.io")


def test_invalid_inputs_rejected(store):
    assert not store.save("", "u", "p")
    assert not store.save("dom", "u", "")


def test_corrupt_store_starts_empty(tmp_path):
    path = str(tmp_path / "creds.bin")
    with open(path, "wb") as f:
        f.write(b"garbage-not-encrypted")
    s = CredentialStore(path=path)
    assert s.domains() == []


def test_repr_and_redaction_never_leak():
    c = Credential(username="bob")
    c.set_password("topsecret")
    assert "topsecret" not in repr(c)
    assert "topsecret" not in str(c)
    assert "topsecret" not in redact_domain("x.com")
    assert "<redacted>" in redact_domain("x.com")


def test_wipe():
    c = Credential(username="bob")
    c.set_password("topsecret")
    c.wipe()
    assert c.password == ""
    assert c.username == ""
