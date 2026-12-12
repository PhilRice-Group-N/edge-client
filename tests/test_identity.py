"""Device credential storage (EDGE-M2-01 #12) and the backend-owned device-auth vector."""

import base64
import hashlib
import hmac
import io
import json
import stat

import pytest

from edge import identity
from edge.identity.__main__ import main

# api-server tests/contracts/device_auth_vectors.json at f3dc6ff (BE-M4-01), copied verbatim.
VECTOR = {
    "pepper": "synthetic-test-pepper",
    "entropy_hex": "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f",
    "token": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8",
    "secret_hash": "273d31ca85cd3cf8c8f11068d789cd6db1f8e5b739f5a9afb74d3ed7c560d3ce",
}
DEVICE_ID = "0B5E1C1A-5F6E-4C1D-9A51-5E7D3C9B2A10"


def test_reproduces_the_backend_device_auth_vector():
    entropy = bytes.fromhex(VECTOR["entropy_hex"])
    token = base64.urlsafe_b64encode(entropy).rstrip(b"=").decode()
    assert token == VECTOR["token"] == identity.validate_token(VECTOR["token"])
    # The server keeps only this HMAC; the edge stores and sends the token itself.
    digest = hmac.new(VECTOR["pepper"].encode(), token.encode(), hashlib.sha256).hexdigest()
    assert digest == VECTOR["secret_hash"]


@pytest.mark.parametrize(
    "token",
    [
        VECTOR["token"][:-1],  # 42 characters
        VECTOR["token"] + "A",  # 44 characters
        VECTOR["token"] + "=",  # padded
        VECTOR["token"][:-1] + "+",  # base64, not base64url
        VECTOR["token"][:-1] + "i",  # non-canonical final character
        VECTOR["secret_hash"],  # a hash is not a token
    ],
)
def test_rejects_malformed_tokens(token):
    with pytest.raises(ValueError):
        identity.validate_token(token)


def test_device_id_must_be_a_uuid_and_is_canonicalized():
    assert identity.validate_device_id(f" {DEVICE_ID} ") == DEVICE_ID.lower()
    with pytest.raises(ValueError):
        identity.validate_device_id("dev_syn_01")


def test_save_and_load_round_trip_without_exposing_the_token(tmp_path):
    credential = identity.Credential.parse(DEVICE_ID, VECTOR["token"])
    assert VECTOR["token"] not in repr(credential) + str(credential)
    assert identity.load(tmp_path) is None

    path = identity.save(tmp_path, credential)

    assert identity.load(tmp_path) == credential
    assert json.loads(path.read_text()) == {
        "device_id": DEVICE_ID.lower(),
        "token": VECTOR["token"],  # the token itself, never a hash
    }
    assert not path.with_suffix(".tmp").exists()
    if identity.POSIX:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


@pytest.mark.skipif(not identity.POSIX, reason="POSIX file modes")
def test_refuses_a_credential_file_others_can_read(tmp_path):
    path = identity.save(tmp_path, identity.Credential.parse(DEVICE_ID, VECTOR["token"]))
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        identity.load(tmp_path)


@pytest.mark.skipif(not identity.POSIX, reason="POSIX file modes")
def test_save_tightens_an_existing_loose_directory(tmp_path):
    identity.credential_path(tmp_path).parent.mkdir(mode=0o755)
    path = identity.save(tmp_path, identity.Credential.parse(DEVICE_ID, VECTOR["token"]))
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_a_corrupt_file_errors_without_echoing_its_contents(tmp_path):
    path = identity.credential_path(tmp_path)
    path.parent.mkdir()
    path.write_text(json.dumps({"device_id": DEVICE_ID, "token": "leaky-secret"}))
    if identity.POSIX:
        path.chmod(0o600)
    with pytest.raises(ValueError) as info:
        identity.load(tmp_path)
    assert "leaky-secret" not in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_console_enroll_status_and_clear(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(VECTOR["token"] + "\n"))
    assert main(["enroll", "--device-id", DEVICE_ID, "--data-dir", str(tmp_path)]) == 0
    assert main(["status", "--data-dir", str(tmp_path)]) == 0
    assert main(["clear", "--data-dir", str(tmp_path)]) == 0
    assert identity.load(tmp_path) is None
    out = capsys.readouterr().out
    assert f"enrolled: {DEVICE_ID.lower()}" in out
    assert VECTOR["token"] not in out


def test_console_enroll_rejects_a_bad_token_and_stores_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("not-a-token\n"))
    assert main(["enroll", "--device-id", DEVICE_ID, "--data-dir", str(tmp_path)]) == 2
    assert identity.load(tmp_path) is None
    assert "not-a-token" not in capsys.readouterr().err


def test_region_filter_is_stored_apart_from_the_credential(tmp_path):
    assert identity.load_region(tmp_path) is None
    identity.save_region(tmp_path, "region-3")
    assert identity.load_region(tmp_path) == "region-3"
    assert not identity.credential_path(tmp_path).exists()
    for corrupt in ('{"region_', "[]", '{"region_id": 3}', "{}"):
        identity.region_path(tmp_path).write_text(corrupt)
        assert identity.load_region(tmp_path) is None
    identity.clear_region(tmp_path)
    identity.clear_region(tmp_path)  # idempotent
    assert not identity.region_path(tmp_path).exists()
