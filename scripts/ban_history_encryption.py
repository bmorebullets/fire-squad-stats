"""Authenticated encryption for FIRE Squad ban history."""

import os
import base64
import binascii
import tempfile

from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


ROOT = Path(__file__).resolve().parents[1]

ARCHIVE_PATH = ROOT / "data" / "ban_history.enc"

KEY_ENVIRONMENT_VARIABLE = "BAN_HISTORY_KEY"

MAGIC = b"FIREBAN01"
CONTEXT = b"fire-squad-ban-history-v1"

KEY_SIZE = 32
NONCE_SIZE = 12
TAG_SIZE = 16

MAX_DATABASE_BYTES = 64 * 1024 * 1024

MAX_ARCHIVE_BYTES = (
    MAX_DATABASE_BYTES
    + len(MAGIC)
    + NONCE_SIZE
    + TAG_SIZE
)


def validate_key(key):

    if not isinstance(key, bytes) or len(key) != KEY_SIZE:
        raise ValueError(
            "Invalid ban history encryption key."
        )


def load_key():
    """Load a strictly canonical Base64-encoded AES-256 key."""

    encoded = os.environ.get(KEY_ENVIRONMENT_VARIABLE)

    if encoded is None or encoded == "":
        raise ValueError("Ban history encryption key is missing.")

    if len(encoded) != 44 or not encoded.isascii():
        raise ValueError("Invalid ban history encryption key encoding.")

    try:
        decoded = base64.b64decode(
            encoded,
            validate=True
        )
    except (ValueError, TypeError):
        raise ValueError(
            "Invalid ban history encryption key encoding."
        ) from None

    if len(decoded) != 32:
        raise ValueError("Invalid ban history encryption key encoding.")

    validate_key(decoded)

    canonical = base64.b64encode(decoded).decode("ascii")

    if canonical != encoded:
        raise ValueError(
            "Noncanonical ban history encryption key encoding."
        )

    return decoded




def decrypt_bytes(payload, key):

    validate_key(key)

    if not isinstance(payload, bytes):
        raise TypeError(
            "Encrypted payload must be bytes."
        )

    minimum_size = (
        len(MAGIC)
        + NONCE_SIZE
        + TAG_SIZE
        + 1
    )

    if not minimum_size <= len(payload) <= MAX_ARCHIVE_BYTES:
        raise ValueError(
            "Invalid ban history archive size."
        )

    if not payload.startswith(MAGIC):
        raise ValueError(
            "Unsupported ban history archive format."
        )

    start = len(MAGIC)
    end = start + NONCE_SIZE

    nonce = payload[start:end]
    ciphertext = payload[end:]

    try:

        plaintext = AESGCM(key).decrypt(
            nonce,
            ciphertext,
            CONTEXT + MAGIC
        )

    except InvalidTag:

        raise ValueError(
            "Ban history archive authentication failed."
        ) from None

    return plaintext


def read_encrypted_archive(source, key):

    source = Path(source)

    with source.open("rb") as handle:

        payload = handle.read(
            MAX_ARCHIVE_BYTES + 1
        )

    return decrypt_bytes(payload, key)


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
            prefix=".fire-ban-",
            suffix=".tmp",
            delete=False
        ) as temporary:

            temporary_path = Path(
                temporary.name
            )

            temporary.write(content)
            temporary.flush()

            os.fsync(
                temporary.fileno()
            )

        os.replace(
            temporary_path,
            destination
        )

    finally:

        if temporary_path is not None:

            temporary_path.unlink(
                missing_ok=True
            )





# Versioned encryption envelope.
# FIREBAN01 is supported for authenticated reads only.
# All new ban history encryption uses FIREBAN02.

VERSIONED_MAGIC = b"FIREBAN02"
VERSIONED_CONTEXT = b"fire-squad-ban-history-v2"

KEY_VERSION_SIZE = 4
MIN_KEY_VERSION = 1
MAX_KEY_VERSION = (1 << 32) - 1

VERSIONED_HEADER_SIZE = (
    len(VERSIONED_MAGIC) + KEY_VERSION_SIZE
)

VERSIONED_ARCHIVE_OVERHEAD = (
    VERSIONED_HEADER_SIZE + NONCE_SIZE + TAG_SIZE
)

MAX_VERSIONED_ARCHIVE_BYTES = (
    MAX_DATABASE_BYTES + VERSIONED_ARCHIVE_OVERHEAD
)


def validate_key_version(key_version):
    """Require a nonzero unsigned 32-bit key version."""

    if (
        type(key_version) is not int
        or not MIN_KEY_VERSION <= key_version <= MAX_KEY_VERSION
    ):
        raise ValueError("Invalid ban history key version.")


def inspect_archive_header(payload):
    """Parse an untrusted header without authenticating it."""

    if not isinstance(payload, bytes):
        raise TypeError("Encrypted payload must be bytes.")

    if payload.startswith(MAGIC):
        if not (
            len(MAGIC) + NONCE_SIZE + TAG_SIZE + 1
            <= len(payload)
            <= MAX_ARCHIVE_BYTES
        ):
            raise ValueError("Invalid legacy archive size.")

        return 1, 1

    if not payload.startswith(VERSIONED_MAGIC):
        raise ValueError("Unsupported ban history archive format.")

    if not (
        VERSIONED_ARCHIVE_OVERHEAD + 1
        <= len(payload)
        <= MAX_VERSIONED_ARCHIVE_BYTES
    ):
        raise ValueError("Invalid versioned archive size.")

    key_version = int.from_bytes(
        payload[len(VERSIONED_MAGIC):VERSIONED_HEADER_SIZE],
        byteorder="big",
        signed=False
    )

    validate_key_version(key_version)

    return 2, key_version


def encrypt_versioned_bytes(plaintext, key, key_version):
    """Encrypt bytes using the authenticated FIREBAN02 header."""

    validate_key(key)
    validate_key_version(key_version)

    if not isinstance(plaintext, bytes):
        raise TypeError("Plaintext must be bytes.")

    if not 1 <= len(plaintext) <= MAX_DATABASE_BYTES:
        raise ValueError("Invalid ban history plaintext size.")

    header = (
        VERSIONED_MAGIC
        + key_version.to_bytes(
            KEY_VERSION_SIZE,
            byteorder="big",
            signed=False
        )
    )

    nonce = os.urandom(NONCE_SIZE)

    ciphertext = AESGCM(key).encrypt(
        nonce,
        plaintext,
        VERSIONED_CONTEXT + header
    )

    return header + nonce + ciphertext


def decrypt_versioned_bytes(
    payload,
    key,
    expected_key_version
):
    """Authenticate and decrypt a legacy or versioned archive."""

    validate_key(key)
    validate_key_version(expected_key_version)

    format_version, key_version = inspect_archive_header(payload)

    if key_version != expected_key_version:
        raise ValueError("Unexpected ban history key version.")

    if format_version == 1:
        return decrypt_bytes(payload, key)

    header = payload[:VERSIONED_HEADER_SIZE]

    nonce_start = VERSIONED_HEADER_SIZE
    nonce_end = nonce_start + NONCE_SIZE

    nonce = payload[nonce_start:nonce_end]
    ciphertext = payload[nonce_end:]

    try:
        plaintext = AESGCM(key).decrypt(
            nonce,
            ciphertext,
            VERSIONED_CONTEXT + header
        )

    except InvalidTag:
        raise ValueError(
            "Ban history archive authentication failed."
        ) from None

    if not 1 <= len(plaintext) <= MAX_DATABASE_BYTES:
        raise ValueError("Invalid ban history plaintext size.")

    return plaintext


def read_versioned_archive(
    source,
    key,
    expected_key_version
):
    """Read and authenticate a size-bounded encrypted archive."""

    source = Path(source)

    with source.open("rb") as handle:
        payload = handle.read(
            MAX_VERSIONED_ARCHIVE_BYTES + 1
        )

    return decrypt_versioned_bytes(
        payload,
        key,
        expected_key_version
    )
