import argparse
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from record_collection_status import parse_timestamp

ROOT = Path(__file__).resolve().parents[1]
STATUS_PATH = ROOT / "data" / "collection_status.json"
DB_PATH = ROOT / "data" / "fire_squad.db"
EASTERN = ZoneInfo("America/New_York")
MAX_COLLECTION_AGE_HOURS = 12


def validate_readiness(
    status,
    report,
    database_hash,
    report_hash,
    now=None,
    require_production=True
):

    now = now or datetime.now(timezone.utc)

    today = now.astimezone(EASTERN).date()
    monday = today - timedelta(days=today.weekday())
    week = monday - timedelta(days=7)

    boundary = datetime.combine(
        monday,
        datetime.min.time(),
        tzinfo=EASTERN
    ).astimezone(timezone.utc)

    if status["schema_version"] != 1:
        raise ValueError("Unsupported collection status schema")

    if require_production:

        if status["execution_source"] != "github_actions":
            raise ValueError("Collection source is not production")

        if not status.get("workflow_run_id"):
            raise ValueError("Missing collection workflow run ID")

    if status["report_week"] != week.isoformat():
        raise ValueError("Collection reporting week mismatch")

    if report["period_start"] != week.isoformat():
        raise ValueError("Report start date mismatch")

    if report["period_end"] != (
        week + timedelta(days=6)
    ).isoformat():
        raise ValueError("Report end date mismatch")

    started = parse_timestamp(
        status["collection_started_at"]
    )

    generated = parse_timestamp(
        status["report_generated_at"]
    )

    recorded = parse_timestamp(
        status["recorded_at"]
    )

    actual_generated = parse_timestamp(
        report["generated_at"]
    )

    if generated != actual_generated:
        raise ValueError("Report generation timestamp mismatch")

    if not boundary <= started <= generated <= recorded <= now:
        raise ValueError("Invalid collection timestamp sequence")

    age_hours = (
        now - started
    ).total_seconds() / 3600

    if age_hours > MAX_COLLECTION_AGE_HOURS:
        raise ValueError("Collection data is stale")

    if status["database_integrity"] != "ok":
        raise ValueError("Database integrity not verified")

    if status["database_sha256"] != database_hash:
        raise ValueError("Database hash mismatch")

    if status["report_sha256"] != report_hash:
        raise ValueError("Report hash mismatch")

    reference_status = report.get(
        "adjusted_rankings", {}
    ).get("status", "missing_reference")

    if status["reference_status"] != reference_status:
        raise ValueError("Reference status mismatch")

    return {
        "ready": True,
        "report_week": week.isoformat(),
        "collection_age_hours": round(age_hours, 2),
        "database_integrity": "ok",
        "reference_status": reference_status,
        "adjusted_reference_available": (
            reference_status == "provisional"
        ),
        "workflow_run_id": status.get("workflow_run_id")
    }


def main():

    parser = argparse.ArgumentParser(
        description="Validate FIRE Squad email readiness"
    )

    parser.add_argument(
        "--week-start",
        required=True,
        type=date.fromisoformat
    )

    args = parser.parse_args()

    try:

        status = json.loads(
            STATUS_PATH.read_text(encoding="utf-8")
        )

        if status["report_week"] != args.week_start.isoformat():
            raise ValueError("Requested reporting week mismatch")

        report_path = (
            ROOT / "reports"
            / f"weekly_{args.week_start}.json"
        )

        report = json.loads(
            report_path.read_text(encoding="utf-8")
        )

        database_hash = hashlib.sha256(
            DB_PATH.read_bytes()
        ).hexdigest()

        report_hash = hashlib.sha256(
            report_path.read_bytes().replace(
                b"\r\n", b"\n"
            )
        ).hexdigest()

        result = validate_readiness(
            status,
            report,
            database_hash,
            report_hash
        )

        print(json.dumps(result, indent=2))
        print("EMAIL READINESS VALIDATION PASSED")

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError
    ) as error:

        raise SystemExit(
            f"EMAIL BLOCKED: {error}"
        )


if __name__ == "__main__":
    main()
