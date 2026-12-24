
"""Controlled local rotation of encrypted ban history archives.

No command-line interface, network operations or key logging.
Production orchestration and distributed coordination are separate.
"""

import hashlib
import hmac
import os
import re
import sqlite3

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from ban_history_encryption import (
    MAX_VERSIONED_ARCHIVE_BYTES,
    validate_key,
    validate_key_version,
    inspect_archive_header,
    encrypt_versioned_bytes,
    decrypt_versioned_bytes,
    atomic_write,
)

from ban_history_persistence import (
    SQLITE_HEADER,
    archive_writer_lock,
    configure_connection,
    validate_archive,
)


def _sha256(content):
    return hashlib.sha256(content).hexdigest().upper()


def _read_archive(path):
    with path.open("rb") as handle:
        payload = handle.read(MAX_VERSIONED_ARCHIVE_BYTES + 1)

    if len(payload) > MAX_VERSIONED_ARCHIVE_BYTES:
        raise ValueError("Encrypted archive exceeds size limit.")

    return payload


def _validate_database(plaintext):
    if not plaintext.startswith(SQLITE_HEADER):
        raise ValueError("Invalid archive SQLite format.")

    with closing(sqlite3.connect(":memory:")) as connection:
        configure_connection(connection)
        connection.deserialize(plaintext)
        configure_connection(connection)
        validate_archive(connection)


def _write_recovery_backup(destination, payload):
    created = False

    try:
        with destination.open("xb") as handle:
            created = True
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())

        if _read_archive(destination) != payload:
            raise OSError("Recovery backup verification failed.")

    except Exception:
        if created:
            destination.unlink(missing_ok=True)
        raise


def rotate_archive(
    source,
    current_key,
    replacement_key,
    *,
    current_key_version,
    replacement_key_version,
    expected_archive_sha256,
    backup_destination,
    authorize_rotation=False,
    lock_timeout=30.0
):
    """Rotate an authenticated archive under its cooperative writer lock.

    The caller must independently authorize the operation, establish
    the expected archive fingerprint, and coordinate external writers.

    An encrypted recovery backup is retained once successfully written.
    If an error occurs after replacement, the caller must reconcile
    the installed archive before attempting any further operation.
    """

    if authorize_rotation is not True:
        raise PermissionError("Archive rotation was not authorized.")

    validate_key(current_key)
    validate_key(replacement_key)

    validate_key_version(current_key_version)
    validate_key_version(replacement_key_version)

    if replacement_key_version != current_key_version + 1:
        raise ValueError("Replacement key version must increment by one.")

    if hmac.compare_digest(current_key, replacement_key):
        raise ValueError("Replacement key must differ from current key.")

    if (
        not isinstance(expected_archive_sha256, str)
        or re.fullmatch(
            r"[0-9a-fA-F]{64}",
            expected_archive_sha256
        ) is None
    ):
        raise ValueError("Invalid expected archive fingerprint.")

    source = Path(source).resolve()
    backup_destination = Path(backup_destination).resolve()

    if source.suffix.lower() != ".enc":
        raise ValueError("Source archive must use the .enc extension.")

    if backup_destination.suffix.lower() != ".enc":
        raise ValueError("Recovery backup must use the .enc extension.")

    if source == backup_destination:
        raise ValueError("Recovery backup must be a separate file.")

    repository_root = Path(__file__).resolve().parent.parent

    if backup_destination.is_relative_to(repository_root):
        raise ValueError(
            "Recovery backup must be outside the public repository."
        )

    if not backup_destination.parent.is_dir():
        raise FileNotFoundError("Recovery backup directory is missing.")

    with archive_writer_lock(source, timeout=lock_timeout):

        if not source.is_file():
            raise FileNotFoundError("Expected archive is missing.")

        if backup_destination.exists():
            raise FileExistsError("Recovery backup already exists.")

        original = _read_archive(source)
        original_hash = _sha256(original)

        if not hmac.compare_digest(
            original_hash,
            expected_archive_sha256.upper()
        ):
            raise ValueError("Archive fingerprint mismatch.")

        plaintext = decrypt_versioned_bytes(
            original,
            current_key,
            current_key_version
        )

        _validate_database(plaintext)

        candidate = encrypt_versioned_bytes(
            plaintext,
            replacement_key,
            replacement_key_version
        )

        verified = decrypt_versioned_bytes(
            candidate,
            replacement_key,
            replacement_key_version
        )

        if verified != plaintext:
            raise ValueError("Rotation changed serialized database bytes.")

        _validate_database(verified)

        if inspect_archive_header(candidate) != (
            2, replacement_key_version
        ):
            raise ValueError("Replacement archive header mismatch.")

        _write_recovery_backup(
            backup_destination,
            original
        )

        if _read_archive(source) != original:
            raise ValueError("Source archive changed during rotation.")

        atomic_write(source, candidate)

        installed = _read_archive(source)

        if installed != candidate:
            raise OSError(
                "Installed archive verification failed; "
                "recovery reconciliation required."
            )

        installed_plaintext = decrypt_versioned_bytes(
            installed,
            replacement_key,
            replacement_key_version
        )

        if installed_plaintext != plaintext:
            raise ValueError(
                "Installed database mismatch; "
                "recovery reconciliation required."
            )

        _validate_database(installed_plaintext)

        if _read_archive(backup_destination) != original:
            raise OSError(
                "Recovery backup changed; "
                "recovery reconciliation required."
            )

        return {
            "schema_version": 1,
            "operation": "ban_history_key_rotation",
            "completed_at_utc": datetime.now(
                timezone.utc
            ).isoformat(),
            "previous_key_version": current_key_version,
            "active_key_version": replacement_key_version,
            "previous_archive_sha256": original_hash,
            "active_archive_sha256": _sha256(installed),
            "recovery_archive_sha256": _sha256(original),
            "archive_size_bytes": len(installed),
            "database_bytes_preserved": True,
            "recovery_backup_verified": True,
            "key_material_included": False,
        }
