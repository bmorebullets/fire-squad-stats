import argparse
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DELIVERY_DIR = ROOT / "data" / "email_delivery"


def delivery_path(week):

    week = date.fromisoformat(str(week))

    if week.weekday() != 0:
        raise ValueError("Reporting week must start on Monday")

    return DELIVERY_DIR / f"{week}.json"


def read_state(week):

    path = delivery_path(week)

    if not path.exists():
        return None

    record = json.loads(
        path.read_text(encoding="utf-8")
    )

    if record["report_week"] != str(week):
        raise ValueError("Delivery record week mismatch")

    if record["status"] not in {
        "sending",
        "smtp_accepted"
    }:
        raise ValueError("Unknown delivery state")

    return record


def begin_delivery(week, run_id):

    if not run_id:
        raise ValueError("Workflow run ID required")

    if read_state(week) is not None:
        raise ValueError(
            "Delivery already attempted or accepted"
        )

    path = delivery_path(week)

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    record = {
        "schema_version": 1,
        "report_week": str(week),
        "status": "sending",
        "attempt_started_at": (
            datetime.now(timezone.utc).isoformat()
        ),
        "workflow_run_id": str(run_id),
        "attachments": 10
    }

    with path.open("x", encoding="utf-8") as handle:

        json.dump(record, handle, indent=2)
        handle.write("\n")

    return record


def complete_delivery(week, run_id):

    record = read_state(week)

    if record is None:
        raise ValueError("Delivery attempt not recorded")

    if record["status"] != "sending":
        raise ValueError("Delivery already completed")

    if record["workflow_run_id"] != str(run_id):
        raise ValueError("Delivery workflow ID mismatch")

    record["status"] = "smtp_accepted"

    record["smtp_accepted_at"] = (
        datetime.now(timezone.utc).isoformat()
    )

    path = delivery_path(week)
    temporary = path.with_suffix(".json.tmp")

    temporary.write_text(
        json.dumps(record, indent=2) + "\n",
        encoding="utf-8"
    )

    temporary.replace(path)

    return record


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "action",
        choices=["check", "begin", "complete"]
    )

    parser.add_argument(
        "--week-start",
        required=True
    )

    args = parser.parse_args()

    try:

        if args.action == "check":

            record = read_state(args.week_start)

            print(json.dumps(
                record or {"status": "not_sent"},
                indent=2
            ))

            return

        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise ValueError(
                "Production state changes require GitHub Actions"
            )

        run_id = os.environ.get("GITHUB_RUN_ID")

        if not run_id:
            raise ValueError("Missing workflow run ID")

        if args.action == "begin":

            record = begin_delivery(
                args.week_start,
                run_id
            )

        else:

            record = complete_delivery(
                args.week_start,
                run_id
            )

        print(json.dumps(record, indent=2))

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError
    ) as error:

        raise SystemExit(
            f"DELIVERY STATE ERROR: {error}"
        )


if __name__ == "__main__":
    main()
