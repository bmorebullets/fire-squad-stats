"""Encrypted SQLite persistence for FIRE Squad ban history."""

import sqlite3
import os
import time
import math
import errno

from contextlib import contextmanager

from pathlib import Path
from contextlib import closing

from ban_history import (
    initialize_ban_database,
    normalize_observed_at,
    daily_collection_id
)

from ban_history_encryption import (
    MAX_DATABASE_BYTES,
    validate_key,
    validate_key_version,
    read_versioned_archive,
    encrypt_versioned_bytes,
    decrypt_versioned_bytes,
    atomic_write
)

from pubgclans_api import (
    PUBGClansClient,
    PUBGClansAPIError
)


SQLITE_HEADER = b"SQLite format 3\x00"

EXPECTED_TABLES = {
    "players",
    "ban_collection_runs",
    "ban_collection_members",
    "player_ban_snapshots"
}


def configure_connection(connection):

    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA trusted_schema = OFF")
    connection.execute("PRAGMA temp_store = MEMORY")
    connection.execute("PRAGMA journal_mode = MEMORY")


ARCHIVE_SCHEMA_VERSION = 1



def initialize_archive(connection):


    if connection.in_transaction:
        raise ValueError(
            "Cannot initialize archive during a transaction."
        )

    existing_version = connection.execute(
        "PRAGMA main.user_version"
    ).fetchone()[0]

    existing_objects = connection.execute(
        "SELECT COUNT(*) FROM main.sqlite_master"
    ).fetchone()[0]

    if existing_objects or existing_version:
        raise ValueError(
            "Archive initialization requires an empty database."
        )


    if connection.in_transaction:
        raise RuntimeError(
            "Cannot initialize during an active transaction."
        )

    configure_connection(connection)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS players (
            account_id TEXT PRIMARY KEY NOT NULL
        )
    """)

    initialize_ban_database(connection)


    connection.execute(
        f"PRAGMA main.user_version = {ARCHIVE_SCHEMA_VERSION}"
    )


    connection.commit()


def schema_signature(connection):

    return connection.execute("""
        SELECT type, name, tbl_name, sql
        FROM sqlite_master
        ORDER BY type, name
    """).fetchall()


def expected_schema():

    with closing(
        sqlite3.connect(":memory:")
    ) as reference:

        initialize_archive(reference)

        return schema_signature(reference)


def validate_archive(connection):


    version = connection.execute(
        "PRAGMA main.user_version"
    ).fetchone()[0]

    if version != ARCHIVE_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported archive schema version: {version}."
        )


    if connection.in_transaction:
        raise RuntimeError(
            "Commit pending archive changes first."
        )

    if connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0] != 1:

        raise ValueError(
            "Archive foreign keys must be enabled."
        )

    if connection.execute(
        "PRAGMA trusted_schema"
    ).fetchone()[0] != 0:

        raise ValueError(
            "Trusted schema must be disabled."
        )

    if connection.execute(
        "PRAGMA temp_store"
    ).fetchone()[0] != 2:

        raise ValueError(
            "Temporary storage must remain in memory."
        )

    if schema_signature(connection) != expected_schema():

        raise ValueError(
            "Unexpected ban history archive schema."
        )

    if connection.execute(
        "PRAGMA integrity_check"
    ).fetchall() != [("ok",)]:

        raise ValueError(
            "Ban history database integrity failed."
        )

    if connection.execute(
        "PRAGMA foreign_key_check"
    ).fetchall():

        raise ValueError(
            "Ban history foreign key validation failed."
        )

    for account_id, in connection.execute("""
        SELECT account_id
        FROM players
    """):

        try:
            PUBGClansClient._validate_account_id(
                account_id
            )
        except PUBGClansAPIError as exc:
            raise ValueError(
                "Invalid archived account ID."
            ) from exc

    for collection_id, observed_at in connection.execute("""
        SELECT collection_id, observed_at
        FROM ban_collection_runs
    """):

        if (
            not isinstance(collection_id, str)
            or not collection_id.strip()
        ):

            raise ValueError(
                "Invalid archived collection ID."
            )

        if normalize_observed_at(
            observed_at
        ) != observed_at:

            raise ValueError(
                "Noncanonical archive timestamp."
            )

        if collection_id != daily_collection_id(observed_at):

            raise ValueError(
                "Archived collection ID does not match observation date."
            )

    for row in connection.execute("""
        SELECT
            account_id,
            player_name,
            platform,
            ban_type,
            banned_days
        FROM player_ban_snapshots
    """):

        try:
            PUBGClansClient._validate_ban_record({
                "player_id": row[0],
                "player_name": row[1],
                "platform": row[2],
                "ban_type": row[3],
                "banned_days": row[4]
            })
        except PUBGClansAPIError as exc:
            raise ValueError(
                "Invalid archived ban record."
            ) from exc

    inconsistent = connection.execute("""
        SELECT COUNT(*)
        FROM (
            SELECT r.collection_id
            FROM ban_collection_runs AS r

            LEFT JOIN player_ban_snapshots AS s
                ON s.collection_id = r.collection_id

            GROUP BY
                r.collection_id,
                r.returned_count

            HAVING COUNT(s.account_id) != r.returned_count
        )
    """).fetchone()[0]

    if inconsistent:

        raise ValueError(
            "Archive collection counts do not reconcile."
        )



    for row in connection.execute("""
        SELECT account_id, player_name, platform
        FROM ban_collection_members
    """):

        try:
            PUBGClansClient._validate_identity({
                "player_id": row[0],
                "player_name": row[1],
                "platform": row[2]
            })

        except PUBGClansAPIError as exc:

            raise ValueError(
                "Invalid archived roster member."
            ) from exc

    inconsistent_roster = connection.execute("""
        SELECT COUNT(*)
        FROM (
            SELECT r.collection_id
            FROM ban_collection_runs AS r

            LEFT JOIN ban_collection_members AS m
                ON m.collection_id = r.collection_id

            GROUP BY
                r.collection_id,
                r.requested_count

            HAVING COUNT(m.account_id) != r.requested_count
        )
    """).fetchone()[0]

    if inconsistent_roster:

        raise ValueError(
            "Archive roster counts do not reconcile."
        )

    unexpected_snapshots = connection.execute("""
        SELECT COUNT(*)
        FROM player_ban_snapshots AS s

        LEFT JOIN ban_collection_members AS m
            ON m.collection_id = s.collection_id
            AND m.account_id = s.account_id

        WHERE m.account_id IS NULL
            OR s.player_name != m.player_name
            OR s.platform != m.platform
    """).fetchone()[0]

    if unexpected_snapshots:

        raise ValueError(
            "Archive snapshots do not match historical roster."
        )


def open_archive(
    source,
    key,
    allow_create=False,
    *,
    key_version=1
):

    validate_key(key)
    validate_key_version(key_version)

    if type(allow_create) is not bool:
        raise ValueError("Invalid archive creation flag.")

    source = Path(source)

    connection = sqlite3.connect(":memory:")

    try:

        configure_connection(connection)

        if source.exists():

            plaintext = read_versioned_archive(
                source,
                key,
                key_version
            )

            if not 1 <= len(plaintext) <= MAX_DATABASE_BYTES:

                raise ValueError(
                    "Invalid archive database size."
                )

            if not plaintext.startswith(SQLITE_HEADER):

                raise ValueError(
                    "Invalid archive SQLite format."
                )

            connection.deserialize(plaintext)

            configure_connection(connection)

        elif allow_create:

            initialize_archive(connection)

        else:

            raise FileNotFoundError(
                "Expected ban history archive is missing."
            )

        validate_archive(connection)

        return connection

    except Exception:

        connection.close()
        raise



def validate_history_extension(previous, candidate):

    validate_archive(previous)
    validate_archive(candidate)

    tables = (
        "players",
        "ban_collection_runs",
        "ban_collection_members",
        "player_ban_snapshots"
    )

    for table in tables:

        previous_rows = set(
            previous.execute(
                f"SELECT * FROM {table}"
            ).fetchall()
        )

        candidate_rows = set(
            candidate.execute(
                f"SELECT * FROM {table}"
            ).fetchall()
        )

        if not previous_rows.issubset(candidate_rows):

            raise ValueError(
                f"Previously archived records changed: {table}."
            )

    previous_collections = {
        row[0]
        for row in previous.execute(
            "SELECT collection_id FROM ban_collection_runs"
        )
    }

    for table in (
        "ban_collection_members",
        "player_ban_snapshots"
    ):

        previous_rows = set(
            previous.execute(
                f"SELECT * FROM {table}"
            ).fetchall()
        )

        candidate_rows = set(
            candidate.execute(
                f"SELECT * FROM {table}"
            ).fetchall()
        )

        for row in candidate_rows - previous_rows:

            if row[0] in previous_collections:

                raise ValueError(
                    "Cannot add records to a historical collection."
                )



@contextmanager
def archive_writer_lock(destination, timeout=30.0):

    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout < 0
    ):
        raise ValueError("Invalid writer lock timeout.")

    if os.name not in ("nt", "posix"):
        raise RuntimeError("Unsupported locking platform.")

    destination = Path(destination).resolve()

    try:
        link_count = destination.stat().st_nlink
    except FileNotFoundError:
        pass
    else:
        if link_count != 1:
            raise ValueError("Multiply linked archive is not supported.")

    destination.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    lock_path = destination.with_name(
        destination.name + ".lock"
    )

    # Keep the lock file permanently. Removing it could
    # allow different processes to lock different files.

    with lock_path.open("a+b", buffering=0) as handle:

        if os.fstat(handle.fileno()).st_size == 0:
            handle.write(bytes([0]))

        deadline = time.monotonic() + timeout
        acquired = False

        try:

            while not acquired:

                handle.seek(0)

                try:

                    if os.name == "nt":

                        import msvcrt

                        msvcrt.locking(
                            handle.fileno(),
                            msvcrt.LK_NBLCK,
                            1
                        )

                    else:

                        import fcntl

                        fcntl.flock(
                            handle.fileno(),
                            fcntl.LOCK_EX | fcntl.LOCK_NB
                        )

                    acquired = True

                except OSError as exc:

                    contention = (
                        exc.errno in (
                            errno.EACCES,
                            errno.EAGAIN,
                            errno.EDEADLK
                        )
                        or getattr(exc, "winerror", None)
                        in (32, 33)
                    )

                    if not contention:
                        raise

                    remaining = deadline - time.monotonic()

                    if remaining <= 0:
                        raise TimeoutError(
                            "Ban archive writer lock unavailable."
                        ) from None

                    time.sleep(min(0.1, remaining))

            try:
                link_count = destination.stat().st_nlink
            except FileNotFoundError:
                pass
            else:
                if link_count != 1:
                    raise ValueError("Multiply linked archive is not supported.")
            yield

        finally:

            if acquired:

                handle.seek(0)

                if os.name == "nt":

                    msvcrt.locking(
                        handle.fileno(),
                        msvcrt.LK_UNLCK,
                        1
                    )

                else:

                    fcntl.flock(
                        handle.fileno(),
                        fcntl.LOCK_UN
                    )


def persist_archive(
    connection,
    destination,
    key,
    *,
    allow_create=False,
    lock_timeout=30.0,
    key_version=1
):

    validate_key(key)
    validate_key_version(key_version)

    if type(allow_create) is not bool:
        raise ValueError("Invalid archive creation flag.")

    destination = Path(destination).resolve()

    if destination.suffix.lower() != ".enc":
        raise ValueError("Archive must use the .enc extension.")

    databases = connection.execute(
        "PRAGMA database_list"
    ).fetchall()

    if any(
        name not in ("main", "temp") or filename
        for _, name, filename in databases
    ):
        raise ValueError(
            "Only in-memory archive databases are supported."
        )

    validate_archive(connection)

    with archive_writer_lock(
        destination,
        timeout=lock_timeout
    ):

        if destination.exists():

            with closing(
                open_archive(
                    destination,
                    key,
                    key_version=key_version
                )
            ) as previous:

                # The existing archive has been authenticated.
                # Ordinary persistence must not migrate legacy
                # archives. Use explicitly authorized rotation.
                with destination.open("rb") as handle:
                    archive_magic = handle.read(9)

                if archive_magic == b"FIREBAN01":
                    raise ValueError(
                        "Legacy archive is read-only; "
                        "authorized rotation is required."
                    )

                if archive_magic != b"FIREBAN02":
                    raise ValueError(
                        "Unexpected archive format."
                    )

                validate_history_extension(
                    previous,
                    connection
                )

        elif not allow_create:

            raise FileNotFoundError(
                "Archive creation was not authorized."
            )

        plaintext = connection.serialize()

        if not 1 <= len(plaintext) <= MAX_DATABASE_BYTES:
            raise ValueError("Invalid serialized archive size.")

        if not plaintext.startswith(SQLITE_HEADER):
            raise ValueError("Invalid serialized SQLite format.")

        payload = encrypt_versioned_bytes(
            plaintext,
            key,
            key_version
        )

        verified = decrypt_versioned_bytes(
            payload,
            key,
            key_version
        )

        if verified != plaintext:
            raise ValueError(
                "Archive encryption verification failed."
            )

        atomic_write(destination, payload)

        # Verify the installed bytes while retaining the writer lock.
        with destination.open("rb") as handle:
            installed_payload = handle.read(len(payload) + 1)

        if installed_payload != payload:
            raise OSError("Installed archive byte verification failed.")

        installed_plaintext = decrypt_versioned_bytes(
            installed_payload,
            key,
            key_version
        )

        if installed_plaintext != plaintext:
            raise ValueError("Installed archive plaintext verification failed.")
