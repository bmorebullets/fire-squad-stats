import sqlite3
import argparse
import json
import time
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "fire_squad.db"

BASE_URL = "https://api.pubg.com/shards/console/matches/"
HEAVY_THRESHOLD = 80

def fetch_bot_stats(match_id):

    request = urllib.request.Request(
        BASE_URL + match_id,
        headers={
            "Accept": "application/vnd.api+json"
        }
    )

    for attempt in range(3):

        try:
            with urllib.request.urlopen(
                request, timeout=60
            ) as response:
                match = json.load(response)

            participants = [
                item["attributes"]["stats"]
                for item in match.get("included", [])
                if item["type"] == "participant"
            ]

            bots = sum(
                (p.get("playerId") or "").startswith("ai.")
                for p in participants
            )

            humans = sum(
                (p.get("playerId") or "").startswith("account.")
                for p in participants
            )

            total = len(participants)
            unknown = total - bots - humans

            if total == 0 or unknown:
                raise ValueError(
                    f"Invalid participants: "
                    f"total={total}, unknown={unknown}"
                )

            percentage = bots / total * 100

            return {
                "bots": bots,
                "humans": humans,
                "total": total,
                "percentage": percentage,
                "heavy": int(
                    percentage > HEAVY_THRESHOLD
                )
            }

        except urllib.error.HTTPError as error:

            if error.code in (404, 410):
                print(
                    f"UNAVAILABLE: {match_id} "
                    f"HTTP {error.code}",
                    flush=True
                )
                return None

            if attempt == 2:
                print(f"FAILED: {match_id}: {error}")
                return None

            time.sleep(10 * (attempt + 1))

        except Exception as error:

            if attempt == 2:
                print(f"FAILED: {match_id}: {error}")
                return None

            time.sleep(5 * (attempt + 1))

def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--max-matches",
        type=int,
        default=0,
        help="Maximum recovery attempts; zero means unlimited"
    )

    parser.add_argument(
        "--max-seconds",
        type=int,
        default=0,
        help="Recovery time budget; zero means unlimited"
    )

    args = parser.parse_args()

    if args.max_matches < 0 or args.max_seconds < 0:
        parser.error("Recovery limits cannot be negative")

    started = time.monotonic()

    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys = ON")

    if conn.execute(
        "PRAGMA integrity_check"
    ).fetchall() != [("ok",)]:
        raise SystemExit("Database integrity failed.")

    if conn.execute(
        "PRAGMA foreign_key_check"
    ).fetchall():
        raise SystemExit("Existing foreign key violations.")

    missing = conn.execute("""
        SELECT m.match_id, m.created_at
        FROM matches m
        LEFT JOIN match_bot_stats b
            ON m.match_id = b.match_id
        WHERE b.match_id IS NULL
        ORDER BY m.created_at DESC, m.match_id
    """).fetchall()

    print("FIRE SQUAD BOT DATA BACKFILL")
    print("=" * 75)
    print("Missing matches:", len(missing))
    print()

    inserted = 0
    unavailable = []

    for index, (match_id, created_at) in enumerate(
        missing, 1
    ):

        if args.max_matches and index > args.max_matches:
            print("Recovery match limit reached.")
            break

        if (
            args.max_seconds
            and time.monotonic() - started >= args.max_seconds
        ):
            print("Recovery time budget reached.")
            break

        stats = fetch_bot_stats(match_id)

        if stats is None:
            unavailable.append({
                "match_id": match_id,
                "created_at": created_at
            })
            continue

        with conn:

            cursor = conn.execute("""
                INSERT INTO match_bot_stats (
                    match_id,
                    bot_count,
                    human_count,
                    participant_count,
                    bot_percentage,
                    bot_heavy,
                    source,
                    imported_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO NOTHING
            """, (
                match_id,
                stats["bots"],
                stats["humans"],
                stats["total"],
                stats["percentage"],
                stats["heavy"],
                "PUBG_API",
                datetime.now(timezone.utc).isoformat()
            ))

        inserted += cursor.rowcount

        print(
            f"[{index}/{len(missing)}] "
            f"{created_at} | "
            f"Humans: {stats['humans']:3} | "
            f"Bots: {stats['bots']:3} | "
            f"Bot %: {stats['percentage']:6.2f}%"
            + (
                " | BOT-HEAVY"
                if stats["heavy"] else ""
            ),
            flush=True
        )

        time.sleep(0.25)

    total = conn.execute("""
        SELECT COUNT(*) FROM matches
    """).fetchone()[0]

    covered = conn.execute("""
        SELECT COUNT(*) FROM match_bot_stats
    """).fetchone()[0]

    heavy = conn.execute("""
        SELECT COUNT(*)
        FROM match_bot_stats
        WHERE bot_heavy = 1
    """).fetchone()[0]

    integrity = conn.execute(
        "PRAGMA integrity_check"
    ).fetchall()

    violations = conn.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()

    print()
    print("BACKFILL RESULTS")
    print("=" * 75)
    print("New bot records:", inserted)
    print("Failed or unavailable:", len(unavailable))
    print("Total matches:", total)
    print("Matches with bot data:", covered)
    print("Missing bot records:", total - covered)
    print("Observed bot-heavy matches:", heavy)

    coverage = covered / total * 100 if total else 0

    print(f"Bot data coverage: {coverage:.2f}%")
    print("Database integrity:", integrity)
    print("Foreign key violations:", len(violations))

    print()
    print("OBSERVED BOT-HEAVY MATCHES")
    print("=" * 75)

    rows = conn.execute("""
        SELECT
            p.name,
            m.created_at,
            m.game_mode,
            b.bot_count,
            b.human_count,
            b.bot_percentage
        FROM match_bot_stats b
        JOIN matches m
            ON b.match_id = m.match_id
        JOIN player_matches pm
            ON b.match_id = pm.match_id
        JOIN players p
            ON pm.account_id = p.account_id
        WHERE b.bot_heavy = 1
        ORDER BY p.name, m.created_at
    """).fetchall()

    for name, date, mode, bots, humans, pct in rows:

        print(
            f"{name:22} | {date} | "
            f"{mode:10} | Bots: {bots:3} | "
            f"Humans: {humans:3} | {pct:.2f}%"
        )

    conn.close()

    if unavailable:
        print()
        print("UNAVAILABLE MATCH RECORDS")

        for item in unavailable:
            print(
                item["created_at"],
                item["match_id"]
            )

    if integrity != [("ok",)] or violations:
        raise SystemExit("Database validation failed.")

    print()

    if covered == total:
        print("STEP 67 COMPLETE - FULL COVERAGE")
    else:
        print("STEP 67 COMPLETE - PARTIAL COVERAGE")

if __name__ == "__main__":
    main()
