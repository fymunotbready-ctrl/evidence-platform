"""Optional at-rest encryption for uploaded policy files.

This is *optional* and *honest*: real authenticated encryption is used only when
the ``cryptography`` package is installed and ``EP_AT_REST_KEY`` is set.  Without
either, data is stored in plaintext and ``encrypt``/``decrypt`` are no-ops, so
the app never pretends to protect data it cannot protect.

Install the optional dependency with::

    pip install cryptography

then set ``EP_AT_REST_KEY`` to a strong passphrase.  Removing the key or the
library later leaves existing ciphertext unreadable, so back up before rotating.
"""
import base64
import hashlib
import os

_KEY_ENV = "EP_AT_REST_KEY"


def _fernet():
    try:
        from cryptography.fernet import Fernet
    except Exception:
        return None
    key = os.environ.get(_KEY_ENV, "").strip()
    if not key:
        return None
    # Derive a 32-byte url-safe key from the passphrase (no salt stored; this
    # is a convenience layer, not a KDF-grade scheme - use a long passphrase).
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def available():
    return _fernet() is not None


def is_encrypted(data):
    f = _fernet()
    if f is None or not isinstance(data, (bytes, bytearray)):
        return False
    try:
        f.decrypt(bytes(data))
        return True
    except Exception:
        return False


def encrypt(data):
    f = _fernet()
    if f is None or not isinstance(data, (bytes, bytearray)):
        return data
    return f.encrypt(bytes(data))


def decrypt(data):
    f = _fernet()
    if f is None or not isinstance(data, (bytes, bytearray)):
        return data
    try:
        return f.decrypt(bytes(data))
    except Exception:
        return data
