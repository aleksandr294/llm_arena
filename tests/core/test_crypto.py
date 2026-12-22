import pytest
from cryptography.fernet import Fernet

from components.core.crypto import CredentialCipher
from components.core.exceptions import CredentialDecryptionError

PAYLOAD = {"secret": "s3cr3t-token", "secret_args": {"headers": {"X": "1"}}}


def _key() -> str:
    return Fernet.generate_key().decode()


def test_round_trip_hides_plaintext() -> None:
    cipher = CredentialCipher([_key()])

    token = cipher.encrypt(PAYLOAD)

    assert "s3cr3t-token" not in token
    assert cipher.decrypt(token) == PAYLOAD


def test_rotation() -> None:
    key_a, key_b = _key(), _key()
    token_a = CredentialCipher([key_a]).encrypt(PAYLOAD)
    rotating = CredentialCipher([key_b, key_a])

    assert rotating.decrypt(token_a) == PAYLOAD
    rotated = rotating.rotate(token_a)
    assert CredentialCipher([key_b]).decrypt(rotated) == PAYLOAD
    with pytest.raises(CredentialDecryptionError):
        CredentialCipher([key_a]).decrypt(rotated)


def test_tampered_token_fails_without_leaking() -> None:
    key = _key()
    cipher = CredentialCipher([key])
    token = cipher.encrypt(PAYLOAD)
    tampered = token[:-6] + ("A" if token[-6] != "A" else "B") + token[-5:]

    with pytest.raises(CredentialDecryptionError) as exc:
        cipher.decrypt(tampered)

    message = str(exc.value)
    assert tampered not in message
    assert key not in message
    assert exc.value.__cause__ is None


@pytest.mark.parametrize("token", ["", "garbage", "\udcff"])
def test_malformed_token(token: str) -> None:
    with pytest.raises(CredentialDecryptionError):
        CredentialCipher([_key()]).decrypt(token)


def test_wrong_key_fails() -> None:
    token = CredentialCipher([_key()]).encrypt(PAYLOAD)

    with pytest.raises(CredentialDecryptionError):
        CredentialCipher([_key()]).decrypt(token)


def test_non_object_payload_rejected() -> None:
    key = _key()
    token = Fernet(key.encode()).encrypt(b"[1, 2]").decode()

    with pytest.raises(CredentialDecryptionError):
        CredentialCipher([key]).decrypt(token)


def test_requires_a_key() -> None:
    with pytest.raises(ValueError, match="at least one key"):
        CredentialCipher([])
