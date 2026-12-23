import sqlite3

from pathlib import Path

from discovery_cache import (
    initialize_cache,
    initialize_budget
)

from cache_encryption import (
    save_encrypted_cache,
    read_encrypted_cache
)


EXPECTED_TABLES = {
    "candidates",
    "verification_budget"
}

MAX_CACHE_BYTES = 16 * 1024 * 1024


def validate_cache(connection):

    if connection.execute(
        "PRAGMA integrity_check"
    ).fetchall() != [("ok",)]:
        raise ValueError("Cache integrity validation failed")

    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }

    if tables != EXPECTED_TABLES:
        raise ValueError("Unexpected cache database schema")

    connection.execute(
        "SELECT account_id, first_seen, last_seen, "
        "last_checked, next_check, status FROM candidates LIMIT 0"
    )

    connection.execute(
        "SELECT budget_date, reserved "
        "FROM verification_budget LIMIT 0"
    )


def open_cache(source, key, allow_create=False):

    source = Path(source)

    connection = sqlite3.connect(":memory:")

    try:

        connection.execute("PRAGMA trusted_schema = OFF")
        connection.execute("PRAGMA temp_store = MEMORY")

        if source.exists():

            if source.stat().st_size > MAX_CACHE_BYTES + 64:
                raise ValueError("Encrypted cache exceeds size limit")

            plaintext = read_encrypted_cache(source, key)

            if len(plaintext) > MAX_CACHE_BYTES:
                raise ValueError("Cache exceeds size limit")

            if not plaintext.startswith(b"SQLite format 3\x00"):
                raise ValueError("Invalid SQLite cache format")

            connection.deserialize(plaintext)

        elif allow_create:

            initialize_cache(connection)
            initialize_budget(connection)
            connection.commit()

        else:

            raise FileNotFoundError(
                "Expected encrypted cache is missing"
            )

        validate_cache(connection)

        return connection

    except Exception:

        connection.close()
        raise


def persist_cache(connection, destination, key):

    if connection.in_transaction:
        raise RuntimeError(
            "Commit pending cache changes before persistence"
        )

    validate_cache(connection)

    plaintext = connection.serialize()

    if len(plaintext) > MAX_CACHE_BYTES:
        raise ValueError("Cache exceeds size limit")

    save_encrypted_cache(
        plaintext,
        destination,
        key
    )
