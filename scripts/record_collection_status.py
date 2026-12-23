import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from backfill_teams import coverage

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "fire_squad.db"
STATUS_PATH = ROOT / "data" / "collection_status.json"
ROSTER_STATUS = ROOT / "data" / "roster_status.json"
EASTERN = ZoneInfo("America/New_York")


def parse_timestamp(value):

    timestamp = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if timestamp.utcoffset() is None:
        raise ValueError("Timestamp must include timezone")

    return timestamp.astimezone(timezone.utc)


def build_status():

    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()

    monday = today - timedelta(days=today.weekday())
    week = monday - timedelta(days=7)

    boundary = datetime.combine(
        monday,
        datetime.min.time(),
        tzinfo=EASTERN
    ).astimezone(timezone.utc)

    report_path = (
        ROOT / "reports" / f"weekly_{week}.json"
    )

    report = json.loads(
        report_path.read_text(encoding="utf-8")
    )

    roster = json.loads(
        ROSTER_STATUS.read_text(encoding="utf-8")
    )

    if report["period_start"] != week.isoformat():
        raise ValueError("Report start date mismatch")

    if report["period_end"] != (
        week + timedelta(days=6)
    ).isoformat():
        raise ValueError("Report end date mismatch")

    generated = parse_timestamp(
        report["generated_at"]
    )

    checked = parse_timestamp(
        roster["checked_at"]
    )

    if not boundary <= checked <= generated <= now:
        raise ValueError(
            "Collection and report timestamps are inconsistent"
        )

    with closing(sqlite3.connect(
        DB_PATH.as_uri() + "?mode=ro",
        uri=True
    )) as conn:

        integrity = conn.execute(
            "PRAGMA integrity_check"
        ).fetchall()

        if integrity != [("ok",)]:
            raise ValueError("Database integrity failed")

        if conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall():
            raise ValueError("Foreign key violations")

        unique_matches = conn.execute(
            "SELECT COUNT(*) FROM matches"
        ).fetchone()[0]

        player_matches = conn.execute(
            "SELECT COUNT(*) FROM player_matches"
        ).fetchone()[0]

        earliest, latest = conn.execute(
            "SELECT MIN(created_at), MAX(created_at) "
            "FROM matches"
        ).fetchone()

        bot_matches = conn.execute(
            "SELECT COUNT(*) FROM match_bot_stats"
        ).fetchone()[0]

        team = coverage(conn)

        if (
            team["total_player_records"]
            != player_matches
        ):
            raise ValueError(
                "Team player record count mismatch"
            )

        if team["total_matches"] != unique_matches:
            raise ValueError(
                "Team match count mismatch"
            )

        if (
            team["verified_assignments"]
            + team["missing_assignments"]
            != player_matches
        ):
            raise ValueError(
                "Team assignment accounting mismatch"
            )

        if not player_matches:
            team_status = "no_data"
        elif team["missing_assignments"] == 0:
            team_status = "complete"
        else:
            team_status = "incomplete"

    return {
        "schema_version": 1,
        "recorded_at": now.isoformat(),
        "collection_started_at": checked.isoformat(),
        "report_week": week.isoformat(),
        "report_generated_at": generated.isoformat(),
        "report_sha256": hashlib.sha256(
            report_path.read_bytes().replace(
                b"\r\n", b"\n"
            )
        ).hexdigest(),
        "database_sha256": hashlib.sha256(
            DB_PATH.read_bytes()
        ).hexdigest(),
        "database_integrity": "ok",
        "unique_matches": unique_matches,
        "player_matches": player_matches,
        "bot_covered_matches": bot_matches,
        "bot_coverage_pct": (
            round(bot_matches / unique_matches * 100, 2)
            if unique_matches else None
        ),
        "team_verified_assignments": (
            team["verified_assignments"]
        ),
        "team_missing_assignments": (
            team["missing_assignments"]
        ),
        "team_assignment_coverage_pct": (
            team["assignment_coverage_pct"]
            if player_matches else None
        ),
        "team_complete_matches": (
            team["complete_matches"]
        ),
        "team_incomplete_matches": (
            team["incomplete_matches"]
        ),
        "team_match_coverage_pct": (
            team["complete_match_coverage_pct"]
            if unique_matches else None
        ),
        "team_coverage_status": team_status,
        "earliest_match": earliest,
        "latest_match": latest,
        "active_members": roster["active_members"],
        "verified_members": roster["verified_members"],
        "roster_warnings": roster.get("warnings", []),
        "reference_status": report.get(
            "adjusted_rankings", {}
        ).get("status", "missing_reference"),
        "workflow_run_id": os.environ.get(
            "GITHUB_RUN_ID"
        ),
        "execution_source": (
            "github_actions"
            if os.environ.get("GITHUB_ACTIONS") == "true"
            else "local"
        )
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    status = build_status()

    print(json.dumps(status, indent=2))

    if args.dry_run:
        print("DRY RUN PASSED - NO STATUS FILE WRITTEN")
        return

    if status["execution_source"] != "github_actions":
        raise SystemExit(
            "Production collection records must be "
            "generated by GitHub Actions"
        )

    temporary = STATUS_PATH.with_suffix(".json.tmp")

    temporary.write_text(
        json.dumps(status, indent=2) + "\n",
        encoding="utf-8"
    )

    temporary.replace(STATUS_PATH)

    print("Collection status recorded")


if __name__ == "__main__":
    main()
