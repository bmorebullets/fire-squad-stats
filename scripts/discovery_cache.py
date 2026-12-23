import sqlite3

from datetime import datetime, timedelta, timezone
from pathlib import Path

from member_discovery import valid_account_id


ROOT = Path(__file__).resolve().parents[1]

CACHE_PATH = ROOT / "data" / "discovery_cache.db"

MAX_DAILY_CANDIDATES = 30
BATCH_SIZE = 10

NONMEMBER_COOLDOWN = timedelta(days=7)
UNRESOLVED_COOLDOWN = timedelta(hours=24)
CANDIDATE_RETENTION = timedelta(days=30)


def utc_now():
    return datetime.now(timezone.utc)


def timestamp(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")

    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def initialize_cache(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS candidates (
            account_id TEXT PRIMARY KEY,
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            last_checked TEXT,
            next_check TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (
                    status IN (
                        'pending',
                        'nonmember',
                        'unresolved'
                    )
                )
        );

        CREATE INDEX IF NOT EXISTS idx_candidate_next_check
        ON candidates(next_check);
    ''')


def observe_candidates(connection, account_ids, now=None):
    now = now or utc_now()
    observed = timestamp(now)

    ids = sorted(set(account_ids))

    if any(not valid_account_id(pid) for pid in ids):
        raise ValueError("Invalid candidate account ID")

    for account_id in ids:
        connection.execute('''
            INSERT INTO candidates (
                account_id,
                first_seen,
                last_seen,
                next_check
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(account_id) DO UPDATE SET
                last_seen = MAX(
                    candidates.last_seen,
                    excluded.last_seen
                )
        ''', (
            account_id,
            observed,
            observed,
            observed
        ))


def due_candidates(connection, known_accounts, now=None,
                   limit=MAX_DAILY_CANDIDATES):

    if type(limit) is not int or not 1 <= limit <= MAX_DAILY_CANDIDATES:
        raise ValueError("Invalid candidate limit")

    now = now or utc_now()
    known = set(known_accounts)

    rows = connection.execute('''
        SELECT account_id
        FROM candidates
        WHERE next_check <= ?
          AND last_seen >= ?
        ORDER BY next_check, first_seen, account_id
    ''', (
        timestamp(now),
        timestamp(now - CANDIDATE_RETENTION)
    ))

    return [
        row[0] for row in rows
        if row[0] not in known
    ][:limit]


def record_verification(connection, account_id, status,
                        now=None):

    if not valid_account_id(account_id):
        raise ValueError("Invalid candidate account ID")

    if status not in (
        "confirmed",
        "nonmember",
        "unresolved"
    ):
        raise ValueError("Invalid verification status")

    now = now or utc_now()

    if status == "confirmed":
        connection.execute(
            "DELETE FROM candidates WHERE account_id = ?",
            (account_id,)
        )
        return

    cooldown = (
        NONMEMBER_COOLDOWN
        if status == "nonmember"
        else UNRESOLVED_COOLDOWN
    )

    connection.execute('''
        UPDATE candidates
        SET status = ?,
            last_checked = ?,
            next_check = ?
        WHERE account_id = ?
    ''', (
        status,
        timestamp(now),
        timestamp(now + cooldown),
        account_id
    ))


def prune_candidates(connection, known_accounts, now=None):
    now = now or utc_now()

    expired = connection.execute('''
        DELETE FROM candidates
        WHERE last_seen < ?
    ''', (
        timestamp(now - CANDIDATE_RETENTION),
    )).rowcount

    removed = 0

    for account_id in set(known_accounts):
        removed += connection.execute(
            "DELETE FROM candidates WHERE account_id = ?",
            (account_id,)
        ).rowcount

    return {
        "expired": expired,
        "known_removed": removed
    }



def initialize_budget(connection):

    connection.execute('''
        CREATE TABLE IF NOT EXISTS verification_budget (
            budget_date TEXT PRIMARY KEY,
            reserved INTEGER NOT NULL
                CHECK (reserved BETWEEN 0 AND 30)
        )
    ''')


def budget_date(now):

    timestamp(now)

    return now.astimezone(timezone.utc).date().isoformat()


def remaining_budget(connection, now=None):

    now = now or utc_now()

    row = connection.execute('''
        SELECT reserved
        FROM verification_budget
        WHERE budget_date = ?
    ''', (budget_date(now),)).fetchone()

    used = row[0] if row else 0

    return MAX_DAILY_CANDIDATES - used


def reserve_candidates(connection, known_accounts,
                       now=None, limit=MAX_DAILY_CANDIDATES):

    if type(limit) is not int or not 1 <= limit <= MAX_DAILY_CANDIDATES:
        raise ValueError("Invalid candidate limit")

    now = now or utc_now()

    if connection.in_transaction:
        raise RuntimeError("Commit pending cache changes first")

    connection.execute("BEGIN IMMEDIATE")

    try:

        available = remaining_budget(connection, now)

        if available == 0:
            connection.commit()
            return []

        selected = due_candidates(
            connection,
            known_accounts,
            now,
            limit=min(limit, available)
        )

        if selected:

            connection.execute('''
                INSERT INTO verification_budget (
                    budget_date,
                    reserved
                )
                VALUES (?, ?)
                ON CONFLICT(budget_date) DO UPDATE SET
                    reserved = reserved + excluded.reserved
            ''', (
                budget_date(now),
                len(selected)
            ))

            for account_id in selected:

                record_verification(
                    connection,
                    account_id,
                    "unresolved",
                    now
                )

        connection.commit()

        return selected

    except Exception:

        connection.rollback()
        raise
