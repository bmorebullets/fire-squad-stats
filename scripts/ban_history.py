"""Historical PUBGClans.net ban observation storage."""

import math
import sqlite3
from zoneinfo import ZoneInfo

from datetime import datetime, timezone

from pubgclans_api import PUBGClansClient


SOURCE = "pubgclans.net"

COLLECTION_TIMEZONE = ZoneInfo("America/New_York")
COLLECTION_PREFIX = "pubgclans-ban-"

VALID_STATUSES = {
    "complete",
    "partial",
    "failed"
}


def initialize_ban_database(connection):

    if not connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:

        raise ValueError(
            "SQLite foreign keys must be enabled."
        )

    connection.executescript("""
        CREATE TABLE IF NOT EXISTS ban_collection_runs (

            collection_id TEXT PRIMARY KEY,

            observed_at TEXT NOT NULL,

            source TEXT NOT NULL
                CHECK (source = 'pubgclans.net'),

            requested_count INTEGER NOT NULL
                CHECK (
                    typeof(requested_count) = 'integer'
                    AND requested_count > 0
                ),

            returned_count INTEGER NOT NULL
                CHECK (
                    typeof(returned_count) = 'integer'
                    AND returned_count >= 0
                    AND returned_count <= requested_count
                ),

            coverage_pct REAL NOT NULL
                CHECK (
                    coverage_pct >= 0
                    AND coverage_pct <= 100
                ),

            status TEXT NOT NULL
                CHECK (
                    status IN (
                        'complete',
                        'partial',
                        'failed'
                    )
                ),

            CHECK (
                (status = 'complete'
                    AND returned_count = requested_count)

                OR

                (status = 'partial'
                    AND returned_count < requested_count)

                OR

                (status = 'failed'
                    AND returned_count = 0)
            ),

            CHECK (
                ABS(
                    coverage_pct -
                    ROUND(
                        returned_count * 100.0 /
                        requested_count, 2
                    )
                ) < 0.000001
            )
        );

        CREATE TABLE IF NOT EXISTS player_ban_snapshots (

            collection_id TEXT NOT NULL,

            account_id TEXT NOT NULL,

            player_name TEXT NOT NULL
                CHECK (length(trim(player_name)) > 0),

            platform TEXT NOT NULL
                CHECK (platform IN ('xbox', 'psn')),

            ban_type TEXT NOT NULL
                CHECK (length(trim(ban_type)) > 0),

            banned_days INTEGER NOT NULL
                CHECK (
                    typeof(banned_days) = 'integer'
                    AND banned_days >= 0
                ),

            PRIMARY KEY (
                collection_id,
                account_id
            ),

            FOREIGN KEY (collection_id)
                REFERENCES ban_collection_runs(
                    collection_id
                ),

            FOREIGN KEY (account_id)
                REFERENCES players(account_id)
        );

        CREATE TABLE IF NOT EXISTS ban_collection_members (

            collection_id TEXT NOT NULL,

            account_id TEXT NOT NULL,

            player_name TEXT NOT NULL
                CHECK (length(trim(player_name)) > 0),

            platform TEXT NOT NULL
                CHECK (platform IN ('xbox', 'psn')),

            PRIMARY KEY (
                collection_id,
                account_id
            ),

            FOREIGN KEY (collection_id)
                REFERENCES ban_collection_runs(
                    collection_id
                ),

            FOREIGN KEY (account_id)
                REFERENCES players(account_id)
        );

        CREATE INDEX IF NOT EXISTS
            idx_ban_collection_member_account

        ON ban_collection_members(account_id);


        CREATE INDEX IF NOT EXISTS
            idx_ban_collection_observed

        ON ban_collection_runs(observed_at);

        CREATE INDEX IF NOT EXISTS
            idx_ban_snapshot_account

        ON player_ban_snapshots(account_id);
    """)


def normalize_observed_at(value=None):

    now = datetime.now(timezone.utc)

    if value is None:
        return now.isoformat()

    if isinstance(value, str):
        value = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

    if not isinstance(value, datetime):
        raise ValueError(
            "Invalid observation timestamp."
        )

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(
            "Observation timestamp must include timezone."
        )

    value = value.astimezone(timezone.utc)

    if value > now:
        raise ValueError(
            "Observation timestamp cannot be in the future."
        )

    return value.isoformat()



def daily_collection_id(observed_at=None):

    normalized = normalize_observed_at(observed_at)

    observed = datetime.fromisoformat(normalized)

    eastern_date = observed.astimezone(
        COLLECTION_TIMEZONE
    ).date()

    return COLLECTION_PREFIX + eastern_date.isoformat()


def resolve_collection_id(observed_at, collection_id=None):

    expected = daily_collection_id(observed_at)

    if collection_id is not None:

        if (
            not isinstance(collection_id, str)
            or collection_id != expected
        ):
            raise ValueError(
                "Collection ID must match Eastern observation date."
            )

    return expected


def validate_expected_members(expected_members):
    if not isinstance(expected_members, dict):
        raise ValueError(
            "Expected roster must be indexed by account ID."
        )

    if not expected_members:
        raise ValueError("Expected roster is empty.")

    for account_id, member in expected_members.items():

        PUBGClansClient._validate_account_id(
            account_id
        )

        if not isinstance(member, dict):
            raise ValueError("Invalid roster member.")

        if member.get("account_id") != account_id:
            raise ValueError("Roster account ID mismatch.")

        PUBGClansClient._validate_identity({
            "player_id": account_id,
            "player_name": member.get("name"),
            "platform": member.get("platform")
        })


    return expected_members


def store_collection_members(
    connection,
    collection_id,
    expected_members
):

    connection.executemany("""
        INSERT INTO ban_collection_members (
            collection_id,
            account_id,
            player_name,
            platform
        )
        VALUES (?, ?, ?, ?)
    """, [
        (
            collection_id,
            account_id,
            member["name"],
            member["platform"]
        )
        for account_id, member in expected_members.items()
    ])


def get_missing_accounts(connection, collection_id):

    exists = connection.execute("""
        SELECT 1
        FROM ban_collection_runs
        WHERE collection_id = ?
    """, (collection_id,)).fetchone()

    if not exists:
        raise ValueError("Unknown collection ID.")

    return [
        row[0]
        for row in connection.execute("""
            SELECT m.account_id
            FROM ban_collection_members AS m

            LEFT JOIN player_ban_snapshots AS s
                ON s.collection_id = m.collection_id
                AND s.account_id = m.account_id

            WHERE m.collection_id = ?
                AND s.account_id IS NULL

            ORDER BY m.account_id
        """, (collection_id,))
    ]


def store_ban_collection(
    connection,
    expected_members,
    result,
    observed_at=None,
    collection_id=None
):

    if not connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:

        raise ValueError(
            "SQLite foreign keys must be enabled."
        )

    validate_expected_members(expected_members)

    if not isinstance(result, dict):
        raise ValueError("Invalid collection result.")

    records = result.get("players")

    if not isinstance(records, dict):
        raise ValueError("Invalid player records.")

    requested = set(expected_members)

    returned = set(records)

    if not returned.issubset(requested):
        raise ValueError(
            "Unexpected account in collection."
        )

    missing = sorted(
        requested.difference(returned)
    )

    requested_count = len(requested)

    returned_count = len(returned)

    coverage = round(
        returned_count / requested_count * 100,
        2
    )

    expected_metadata = {
        "requested_count": requested_count,
        "returned_count": returned_count,
        "missing_count": len(missing),
        "missing_accounts": missing,
        "complete": not missing
    }

    for field, expected in expected_metadata.items():

        actual = result.get(field)

        if (
            type(actual) is not type(expected)
            or actual != expected
        ):
            raise ValueError(
                f"Collection metadata mismatch: {field}"
            )

    supplied_coverage = result.get("coverage_pct")

    if (
        type(supplied_coverage) not in (int, float)
        or not math.isfinite(supplied_coverage)
        or abs(supplied_coverage - coverage) > 0.000001
    ):
        raise ValueError(
            "Collection coverage mismatch."
        )

    validated = []

    for account_id, record in records.items():

        record = PUBGClansClient._validate_ban_record(
            record
        )

        member = expected_members[account_id]

        if record["player_id"] != account_id:
            raise ValueError(
                "Returned account ID mismatch."
            )

        if record["player_name"] != member["name"]:
            raise ValueError(
                "Returned player name mismatch."
            )

        if record["platform"] != member["platform"]:
            raise ValueError(
                "Returned platform mismatch."
            )

        validated.append(record)

    status = (
        "complete" if not missing else "partial"
    )

    observed_at = normalize_observed_at(
        observed_at
    )

    collection_id = resolve_collection_id(
        observed_at,
        collection_id
    )

    connection.execute(
        "SAVEPOINT ban_collection"
    )

    try:

        connection.execute("""
            INSERT INTO ban_collection_runs (
                collection_id,
                observed_at,
                source,
                requested_count,
                returned_count,
                coverage_pct,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            collection_id,
            observed_at,
            SOURCE,
            requested_count,
            returned_count,
            coverage,
            status
        ))

        store_collection_members(
            connection,
            collection_id,
            expected_members
        )

        connection.executemany("""
            INSERT INTO player_ban_snapshots (
                collection_id,
                account_id,
                player_name,
                platform,
                ban_type,
                banned_days
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, [
            (
                collection_id,
                record["player_id"],
                record["player_name"],
                record["platform"],
                record["ban_type"],
                record["banned_days"]
            )
            for record in validated
        ])

        connection.execute(
            "RELEASE SAVEPOINT ban_collection"
        )

    except Exception:

        connection.execute(
            "ROLLBACK TO SAVEPOINT ban_collection"
        )

        connection.execute(
            "RELEASE SAVEPOINT ban_collection"
        )

        raise

    return {
        "collection_id": collection_id,
        "observed_at": observed_at,
        "status": status,
        "requested_count": requested_count,
        "returned_count": returned_count,
        "coverage_pct": coverage,
        "missing_accounts": missing
    }



def record_failed_collection(
    connection,
    expected_members,
    observed_at=None,
    collection_id=None
):

    if not connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:

        raise ValueError(
            "SQLite foreign keys must be enabled."
        )

    validate_expected_members(expected_members)

    requested_count = len(expected_members)

    observed_at = normalize_observed_at(observed_at)

    collection_id = resolve_collection_id(
        observed_at,
        collection_id
    )

    connection.execute(
        "SAVEPOINT failed_ban_collection"
    )

    try:

        connection.execute("""
            INSERT INTO ban_collection_runs (
                collection_id,
                observed_at,
                source,
                requested_count,
                returned_count,
                coverage_pct,
                status
            )
            VALUES (?, ?, ?, ?, 0, 0, 'failed')
        """, (
            collection_id,
            observed_at,
            SOURCE,
            requested_count
        ))

        store_collection_members(
            connection,
            collection_id,
            expected_members
        )

        connection.execute(
            "RELEASE SAVEPOINT failed_ban_collection"
        )

    except Exception:

        connection.execute(
            "ROLLBACK TO SAVEPOINT failed_ban_collection"
        )

        connection.execute(
            "RELEASE SAVEPOINT failed_ban_collection"
        )

        raise

    return collection_id
