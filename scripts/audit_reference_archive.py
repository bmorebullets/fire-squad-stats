import argparse
import hashlib
import json
import sys
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from weekly_bot_stats import load_reference

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports"
REFERENCE_DIR = ROOT / "data" / "bot_reference"
EASTERN = ZoneInfo("America/New_York")


def audit_archive():

    now = datetime.now(EASTERN)

    current_monday = now.date() - timedelta(
        days=now.weekday()
    )

    latest_completed = current_monday - timedelta(days=7)

    weeks = []
    report_weeks = set()

    for path in sorted(REPORT_DIR.glob("weekly_*.json")):

        report = json.loads(
            path.read_text(encoding="utf-8")
        )

        start = report["period_start"]
        end = report["period_end"]
        week = date.fromisoformat(start)

        if (
            week.weekday() != 0
            or end != (week + timedelta(days=6)).isoformat()
            or path.name != f"weekly_{start}.json"
            or week > latest_completed
        ):
            raise ValueError(
                f"Invalid reporting period: {path.name}"
            )

        report_weeks.add(start)

        eligible = {
            player["account_id"]: player["name"]
            for player in report["players"]
            if player["eligible"]
        }

        reference_path = REFERENCE_DIR / f"{start}.json"

        entry = {
            "period_start": start,
            "period_end": end,
            "eligible_players": len(eligible),
            "reference_records": 0,
            "eligible_covered": 0,
            "eligible_coverage_pct": (
                0.0 if eligible else None
            ),
            "missing_players": sorted(eligible.values()),
            "observed_at": None,
            "sha256": None,
            "status": "missing"
        }

        if reference_path.exists():

            entry["sha256"] = hashlib.sha256(
                reference_path.read_bytes().replace(
                    b"\r\n", b"\n"
                )
            ).hexdigest()

            with redirect_stdout(sys.stderr):
                snapshot = load_reference(start, end)

            if snapshot is None:

                entry["status"] = "invalid"

            else:

                covered = (
                    eligible.keys()
                    & snapshot["players"].keys()
                )

                missing = eligible.keys() - covered

                entry.update({
                    "reference_records": len(
                        snapshot["players"]
                    ),
                    "eligible_covered": len(covered),
                    "eligible_coverage_pct": (
                        round(
                            len(covered) / len(eligible) * 100,
                            2
                        )
                        if eligible else None
                    ),
                    "missing_players": sorted(
                        eligible[key] for key in missing
                    ),
                    "observed_at": snapshot["observed_at"],
                    "status": (
                        "no_eligible_players"
                        if not eligible
                        else "valid_incomplete"
                        if missing
                        else "valid_complete"
                    )
                })

        weeks.append(entry)

    missing_report_weeks = []

    if report_weeks:

        cursor = date.fromisoformat(min(report_weeks))

        while cursor <= latest_completed:

            if cursor.isoformat() not in report_weeks:
                missing_report_weeks.append(
                    cursor.isoformat()
                )

            cursor += timedelta(days=7)

    else:

        missing_report_weeks.append(
            latest_completed.isoformat()
        )

    orphans = sorted(
        path.name
        for path in REFERENCE_DIR.glob("*.json")
        if path.stem not in report_weeks
    )

    counts = {
        status: sum(
            entry["status"] == status
            for entry in weeks
        )
        for status in (
            "valid_complete",
            "valid_incomplete",
            "no_eligible_players",
            "missing",
            "invalid"
        )
    }

    latest = next(
        (
            entry for entry in weeks
            if entry["period_start"]
            == latest_completed.isoformat()
        ),
        None
    )

    return {
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "timezone": "America/New_York",
        "latest_completed_week": (
            latest_completed.isoformat()
        ),
        "latest_reference_status": (
            latest["status"]
            if latest else "missing_report"
        ),
        "next_reporting_date": (
            current_monday + timedelta(days=7)
        ).isoformat(),
        "summary": {
            "weekly_reports": len(weeks),
            **counts,
            "missing_report_weeks": len(
                missing_report_weeks
            ),
            "orphaned_references": len(orphans)
        },
        "weeks": weeks,
        "missing_report_weeks": missing_report_weeks,
        "orphaned_references": orphans
    }


def main():

    parser = argparse.ArgumentParser(
        description="Audit FIRE Squad reference archive"
    )

    parser.add_argument(
        "--require-latest-complete",
        action="store_true"
    )

    args = parser.parse_args()

    inventory = audit_archive()

    print(json.dumps(inventory, indent=2))

    if (
        args.require_latest_complete
        and inventory["latest_reference_status"]
        != "valid_complete"
    ):
        raise SystemExit(
            "Latest completed week lacks complete reference data"
        )


if __name__ == "__main__":
    main()
