"""Спайк этапа B: доказать, что нативная cryptography ставится и работает под Chaquopy."""
import os

import cryptography
import fastapi
import telethon
import uvicorn


def run() -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = os.urandom(32)
    nonce = os.urandom(12)
    blob = AESGCM(key).encrypt(nonce, b"holder-sfera", None)
    plain = AESGCM(key).decrypt(nonce, blob, None)
    assert plain == b"holder-sfera"
    return (
        "ok "
        f"cryptography={cryptography.__version__} "
        f"fastapi={fastapi.__version__} "
        f"telethon={telethon.__version__} "
        f"uvicorn={uvicorn.__version__}"
    )
