import argparse
import json
import sqlite3
import time
import urllib.request
import urllib.error

from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone, timedelta

from team_stats import (
    initialize_team_database,
    store_team_assignment,
    TEAM_LIMITS
)

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "fire_squad.db"

BASE_URL = (
    "https://api.pubg.com/shards/console/matches/"
)


def utc_now():
    return datetime.now(timezone.utc)


def initialize_backfill_database(conn):

    initialize_team_database(conn)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS team_backfill_status (
            match_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            attempts INTEGER NOT NULL,
            last_attempt TEXT NOT NULL,
            next_retry TEXT,
            reason TEXT,

            FOREIGN KEY (match_id)
                REFERENCES matches(match_id),

            CHECK (attempts >= 1),

            CHECK (
                status IN (
                    'complete',
                    'unavailable',
                    'retry'
                )
            )
        )
    """)


def validate_database(conn):

    if conn.execute(
        "PRAGMA integrity_check"
    ).fetchall() != [("ok",)]:
        raise RuntimeError("Database integrity failed")

    if conn.execute(
        "PRAGMA foreign_key_check"
    ).fetchall():
        raise RuntimeError("Foreign key violations")


def pending_matches(conn, now):

    return conn.execute("""
        SELECT DISTINCT m.match_id, m.created_at
        FROM matches m

        JOIN player_matches pm
            ON pm.match_id = m.match_id

        LEFT JOIN match_team_assignments t
            ON t.match_id = pm.match_id
            AND t.account_id = pm.account_id

        LEFT JOIN team_backfill_status s
            ON s.match_id = m.match_id

        WHERE t.account_id IS NULL

          AND m.match_type = 'official'

          AND m.game_mode IN (
              'solo', 'solo-fpp',
              'duo', 'duo-fpp',
              'squad', 'squad-fpp'
          )

          AND (
              s.match_id IS NULL
              OR s.status = 'complete'
              OR (
                  s.status = 'retry'
                  AND s.next_retry <= ?
              )
          )

        ORDER BY m.created_at ASC, m.match_id
    """, (now.isoformat(),)).fetchall()


def record_status(
    conn, match_id, status, reason=None
):

    now = utc_now()

    previous = conn.execute("""
        SELECT attempts
        FROM team_backfill_status
        WHERE match_id = ?
    """, (match_id,)).fetchone()

    attempts = previous[0] + 1 if previous else 1

    next_retry = None

    if status == "retry":

        delay_hours = min(
            24 * (2 ** min(attempts - 1, 3)),
            168
        )

        next_retry = (
            now + timedelta(hours=delay_hours)
        ).isoformat()

    conn.execute("""
        INSERT INTO team_backfill_status (
            match_id,
            status,
            attempts,
            last_attempt,
            next_retry,
            reason
        )
        VALUES (?, ?, ?, ?, ?, ?)

        ON CONFLICT(match_id) DO UPDATE SET
            status = excluded.status,
            attempts = excluded.attempts,
            last_attempt = excluded.last_attempt,
            next_retry = excluded.next_retry,
            reason = excluded.reason

    """, (
        match_id,
        status,
        attempts,
        now.isoformat(),
        next_retry,
        reason
    ))


def fetch_match(match_id, timeout=30):

    request = urllib.request.Request(
        BASE_URL + match_id,
        headers={
            "Accept": "application/vnd.api+json",
            "User-Agent": "FIRE-Squad-Stats"
        }
    )

    with urllib.request.urlopen(
        request, timeout=timeout
    ) as response:
        return json.load(response)


def recover_match(conn, match_id, payload):

    stored = conn.execute("""
        SELECT game_mode, match_type
        FROM matches
        WHERE match_id = ?
    """, (match_id,)).fetchone()

    if stored is None:
        raise ValueError("Unknown stored match")

    details = payload["data"]["attributes"]

    if (
        details.get("gameMode") != stored[0]
        or details.get("matchType") != stored[1]
        or stored[0] not in TEAM_LIMITS
    ):
        raise ValueError("Stored match metadata mismatch")

    accounts = conn.execute("""
        SELECT account_id
        FROM player_matches
        WHERE match_id = ?
        ORDER BY account_id
    """, (match_id,)).fetchall()

    if not accounts:
        raise ValueError("No tracked player records")

    inserted = 0

    with conn:

        for (account_id,) in accounts:

            inserted += int(
                store_team_assignment(
                    conn,
                    match_id,
                    account_id,
                    payload
                )
            )

        record_status(
            conn,
            match_id,
            "complete"
        )

    return inserted


def coverage(conn):

    total_players = conn.execute("""
        SELECT COUNT(*) FROM player_matches
    """).fetchone()[0]

    verified_players = conn.execute("""
        SELECT COUNT(*) FROM match_team_assignments
    """).fetchone()[0]

    total_matches = conn.execute("""
        SELECT COUNT(DISTINCT match_id)
        FROM player_matches
    """).fetchone()[0]

    incomplete_matches = conn.execute("""
        SELECT COUNT(DISTINCT pm.match_id)
        FROM player_matches pm

        LEFT JOIN match_team_assignments t
            ON t.match_id = pm.match_id
            AND t.account_id = pm.account_id

        WHERE t.account_id IS NULL
    """).fetchone()[0]

    return {
        "total_player_records": total_players,
        "verified_assignments": verified_players,
        "missing_assignments": (
            total_players - verified_players
        ),
        "total_matches": total_matches,
        "complete_matches": (
            total_matches - incomplete_matches
        ),
        "incomplete_matches": incomplete_matches,
        "assignment_coverage_pct": round(
            verified_players / total_players * 100, 2
        ) if total_players else 0,
        "complete_match_coverage_pct": round(
            (total_matches - incomplete_matches)
            / total_matches * 100, 2
        ) if total_matches else 0
    }


def run_backfill(
    conn,
    max_matches=30,
    max_seconds=300,
    fetcher=fetch_match
):

    if max_matches < 1 or max_seconds < 1:
        raise ValueError("Recovery limits must be positive")

    if conn.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0] != 1:
        raise RuntimeError("Foreign keys must be enabled")

    validate_database(conn)

    initialize_backfill_database(conn)
    conn.commit()

    started = time.monotonic()

    pending = pending_matches(conn, utc_now())

    summary = {
        "pending_at_start": len(pending),
        "attempted": 0,
        "recovered_matches": 0,
        "new_assignments": 0,
        "unavailable": 0,
        "deferred": 0
    }

    for match_id, created_at in pending:

        remaining = max_seconds - (
            time.monotonic() - started
        )

        if (
            summary["attempted"] >= max_matches
            or remaining < 1
        ):
            break

        summary["attempted"] += 1

        try:

            payload = fetcher(
                match_id,
                timeout=min(30, remaining)
            )

            inserted = recover_match(
                conn, match_id, payload
            )

        except urllib.error.HTTPError as error:

            status = (
                "unavailable"
                if error.code in (404, 410)
                else "retry"
            )

            with conn:

                record_status(
                    conn,
                    match_id,
                    status,
                    f"HTTP {error.code}"
                )

            if status == "unavailable":
                summary["unavailable"] += 1
            else:
                summary["deferred"] += 1

            print(
                f"{status.upper()}: "
                f"{match_id} HTTP {error.code}",
                flush=True
            )

            if error.code in (401, 403, 429):
                print("Stopping after API access error")
                break

        except (
            urllib.error.URLError,
            TimeoutError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError
        ) as error:

            with conn:

                record_status(
                    conn,
                    match_id,
                    "retry",
                    type(error).__name__
                )

            summary["deferred"] += 1

            print(
                f"DEFERRED: {match_id} "
                f"{type(error).__name__}",
                flush=True
            )

        else:

            summary["recovered_matches"] += 1
            summary["new_assignments"] += inserted

            print(
                f"RECOVERED: {created_at} | "
                f"{inserted} new assignments",
                flush=True
            )

        if time.monotonic() - started < max_seconds:
            time.sleep(0.25)

    validate_database(conn)

    summary.update(coverage(conn))

    return summary


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--max-matches",
        type=int,
        default=30
    )

    parser.add_argument(
        "--max-seconds",
        type=int,
        default=300
    )

    args = parser.parse_args()

    if args.max_matches < 1 or args.max_seconds < 1:
        parser.error("Recovery limits must be positive")

    if not DB.is_file():
        raise SystemExit("Production database not found")

    with closing(sqlite3.connect(DB)) as conn:

        conn.execute("PRAGMA foreign_keys = ON")

        summary = run_backfill(
            conn,
            max_matches=args.max_matches,
            max_seconds=args.max_seconds
        )

    print("\nTEAM BACKFILL SUMMARY")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
