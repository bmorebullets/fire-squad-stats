import os
import base64
import binascii
import tempfile

from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


ROOT = Path(__file__).resolve().parents[1]

ENCRYPTED_CACHE_PATH = ROOT / "data" / "discovery_cache.enc"

KEY_ENVIRONMENT_VARIABLE = "DISCOVERY_CACHE_KEY"

MAGIC = b"FIRECACHE01"
CONTEXT = b"fire-squad-discovery-cache-v1"

NONCE_SIZE = 12
KEY_SIZE = 32
TAG_SIZE = 16


def load_key():

    encoded = os.environ.get(KEY_ENVIRONMENT_VARIABLE)

    if not encoded:
        raise ValueError("Discovery cache encryption key missing")

    try:
        key = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError(
            "Invalid discovery cache key encoding"
        ) from None

    if len(key) != KEY_SIZE:
        raise ValueError("Invalid discovery cache key length")

    return key


def encrypt_bytes(plaintext, key):

    if not isinstance(plaintext, bytes):
        raise TypeError("Plaintext must be bytes")

    if not isinstance(key, bytes) or len(key) != KEY_SIZE:
        raise ValueError("Invalid encryption key")

    nonce = os.urandom(NONCE_SIZE)

    ciphertext = AESGCM(key).encrypt(
        nonce,
        plaintext,
        CONTEXT + MAGIC
    )

    return MAGIC + nonce + ciphertext


def decrypt_bytes(payload, key):

    if not isinstance(payload, bytes):
        raise TypeError("Encrypted payload must be bytes")

    if not isinstance(key, bytes) or len(key) != KEY_SIZE:
        raise ValueError("Invalid encryption key")

    minimum_size = len(MAGIC) + NONCE_SIZE + TAG_SIZE

    if len(payload) < minimum_size:
        raise ValueError("Encrypted cache is truncated")

    if not payload.startswith(MAGIC):
        raise ValueError("Unsupported encrypted cache format")

    start = len(MAGIC)
    end = start + NONCE_SIZE

    nonce = payload[start:end]
    ciphertext = payload[end:]

    return AESGCM(key).decrypt(
        nonce,
        ciphertext,
        CONTEXT + MAGIC
    )


def atomic_write(destination, content):

    destination = Path(destination)

    destination.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary_path = None

    try:

        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=destination.parent,
            prefix=".fire-cache-",
            delete=False
        ) as temporary:

            temporary_path = Path(temporary.name)

            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())

        os.replace(temporary_path, destination)

    finally:

        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def save_encrypted_cache(plaintext, destination, key):

    payload = encrypt_bytes(plaintext, key)

    atomic_write(destination, payload)


def read_encrypted_cache(source, key):

    source = Path(source)

    return decrypt_bytes(
        source.read_bytes(),
        key
    )
