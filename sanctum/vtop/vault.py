"""On-device encrypted store for VTOP credentials — the VITals strategy.

Used ONLY by the `vtop_pull` command, which runs on the student's own machine or phone.
The credentials are encrypted with AES-256-GCM under a key derived from a local passphrase
(PBKDF2-HMAC-SHA256, 200k iterations) and written to a 0600 file in the student's home
directory. Nothing here ever runs on Sanctum's server, and the plaintext password is never
written to disk — only the ciphertext is. `forget()` overwrites and removes the file, so
signing out on the device clears the saved login, exactly as VITals does.

This module must never be imported by server-side views; it exists for the local companion.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

ITERATIONS = 200_000
DEFAULT_PATH = Path.home() / ".sanctum" / "vtop-credentials.enc"


class VaultError(Exception):
    """Raised when the vault cannot be opened — wrong passphrase or a corrupt file."""


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def _key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    return kdf.derive(passphrase.encode("utf-8"))


def exists(path=DEFAULT_PATH) -> bool:
    return Path(path).is_file()


def save(data: dict, passphrase: str, path=DEFAULT_PATH) -> Path:
    """Encrypt ``data`` (e.g. {"username": ..., "password": ...}) and write it to ``path``."""
    if not passphrase:
        raise VaultError("A passphrase is required to protect the saved login.")
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _key(passphrase, salt)
    plaintext = json.dumps(data).encode("utf-8")
    ct = AESGCM(key).encrypt(nonce, plaintext, None)
    blob = {"v": 1, "kdf": "pbkdf2-sha256", "iter": ITERATIONS,
            "salt": _b64(salt), "nonce": _b64(nonce), "ct": _b64(ct)}
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Write with owner-only permissions from the start.
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(blob, fh)
    os.chmod(p, 0o600)
    return p


def load(passphrase: str, path=DEFAULT_PATH) -> dict:
    """Decrypt and return the stored credentials, or raise :class:`VaultError`."""
    p = Path(path)
    if not p.is_file():
        raise VaultError("No saved login on this device.")
    try:
        blob = json.loads(p.read_text())
        salt, nonce, ct = _unb64(blob["salt"]), _unb64(blob["nonce"]), _unb64(blob["ct"])
    except (ValueError, KeyError) as exc:
        raise VaultError("The saved login file is unreadable.") from exc
    key = _key(passphrase, salt)
    try:
        plaintext = AESGCM(key).decrypt(nonce, ct, None)
    except Exception as exc:  # cryptography raises InvalidTag on a wrong passphrase
        raise VaultError("Wrong passphrase, or the saved login was tampered with.") from exc
    return json.loads(plaintext.decode("utf-8"))


def forget(path=DEFAULT_PATH) -> bool:
    """Overwrite and delete the vault. Returns True if a file was removed."""
    p = Path(path)
    if not p.is_file():
        return False
    try:
        size = p.stat().st_size
        with open(p, "r+b") as fh:
            fh.write(os.urandom(max(size, 64)))
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        pass
    p.unlink(missing_ok=True)
    return True
