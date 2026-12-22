import argparse
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
ROSTER_PATH = ROOT / "data" / "roster.json"
REFERENCE_DIR = ROOT / "data" / "bot_reference"
EASTERN = ZoneInfo("America/New_York")


def parse_percentage(value):

    if isinstance(value, bool):
        raise ValueError("Boolean percentage")

    number = float(value)

    if not math.isfinite(number) or not 0 <= number <= 100:
        raise ValueError("Invalid bot percentage")

    return number


def parse_strikes(value):

    if isinstance(value, bool):
        raise ValueError("Boolean strike count")

    number = float(value)

    if (
        not math.isfinite(number)
        or number < 0
        or not number.is_integer()
    ):
        raise ValueError("Invalid strike count")

    return int(number)


def validate_period(week, observed):

    if week.weekday() != 0:
        raise ValueError("Week start must be Monday")

    if observed.utcoffset() is None:
        raise ValueError("Observation must include timezone")

    now = datetime.now(timezone.utc)

    if observed > now:
        raise ValueError("Future observation timestamp")

    close = datetime.combine(
        week + timedelta(days=7),
        datetime.min.time(),
        tzinfo=EASTERN
    )

    deadline = datetime.combine(
        week + timedelta(days=9),
        datetime.min.time(),
        tzinfo=EASTERN
    )

    if not close <= observed < deadline:
        raise ValueError(
            "Observation must occur Monday or Tuesday "
            "following the reporting week"
        )


def normalize_rows(payload):

    if isinstance(payload, dict) and "value" in payload:
        payload = payload["value"]

    if not isinstance(payload, list) or not payload:
        raise ValueError("Expected nonempty player array")

    return payload


def build_snapshot(payload, roster, week, observed):

    validate_period(week, observed)

    roster_ids = {
        member["account_id"]: member["name"]
        for member in roster["members"]
    }

    players = {}
    seen = set()
    ignored = 0
    invalid = []

    for row in normalize_rows(payload):

        if not isinstance(row, dict):
            raise ValueError("Invalid player record")

        account_id = row.get("player_id")

        if not isinstance(account_id, str):
            raise ValueError("Missing player account ID")

        if account_id not in roster_ids:
            ignored += 1
            continue

        if account_id in seen:
            raise ValueError(
                f"Duplicate account ID: {account_id}"
            )

        seen.add(account_id)

        try:

            if not re.fullmatch(
                r"account\.[0-9a-fA-F]{32}", account_id
            ):
                raise ValueError("Invalid account ID")

            if row.get("game_mode") != "squad":
                raise ValueError("Unexpected game mode")

            players[account_id] = {
                "bot_pct": parse_percentage(
                    row["bot_percent"]
                ),
                "strikes": parse_strikes(
                    row["botfarmer"]
                ),
                "ban_type": row.get("ban_type")
            }

        except (ValueError, TypeError, KeyError, OverflowError) as error:

            invalid.append(
                f"{roster_ids[account_id]}: {error}"
            )

    if not players:
        raise ValueError("No valid FIRE reference records")

    missing = sorted(
        roster_ids[account_id]
        for account_id in roster_ids.keys() - players.keys()
    )

    snapshot = {
        "source": "PUBGClans.net",
        "period_start": week.isoformat(),
        "period_end": (
            week + timedelta(days=6)
        ).isoformat(),
        "game_mode": "squad",
        "mode": "unranked",
        "observed_at": observed.astimezone(
            timezone.utc
        ).isoformat(),
        "timestamp_basis": "operator_supplied",
        "status": "provisional",
        "players": players
    }

    print(f"Roster members: {len(roster_ids)}")
    print(f"Valid references: {len(players)}")
    print(f"Non-roster records ignored: {ignored}")
    print(f"Invalid records: {len(invalid)}")
    print(f"Missing references: {len(missing)}")

    for warning in invalid:
        print(f"WARNING: {warning}")

    for name in missing:
        print(f"MISSING: {name}")

    return snapshot


def main():

    parser = argparse.ArgumentParser(
        description="Import FIRE Squad bot reference data"
    )

    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--week-start", required=True)
    parser.add_argument("--observed-at", required=True)
    parser.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()

    week = date.fromisoformat(args.week_start)

    observed = datetime.fromisoformat(
        args.observed_at.replace("Z", "+00:00")
    )

    roster = json.loads(
        ROSTER_PATH.read_text(encoding="utf-8-sig")
    )

    payload = json.loads(
        args.input.read_text(encoding="utf-8-sig")
    )

    snapshot = build_snapshot(
        payload, roster, week, observed
    )

    destination = REFERENCE_DIR / f"{week}.json"

    print(f"Reporting week: {week}")
    print(f"Observed at: {snapshot['observed_at']}")
    print(f"Destination: {destination}")

    if destination.exists():

        print("Existing snapshot protected")

        if not args.dry_run:
            raise FileExistsError(
                "Historical snapshot cannot be overwritten"
            )

    if args.dry_run:

        print("DRY RUN PASSED")
        print("Files modified: 0")
        return

    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)

    with destination.open("x", encoding="utf-8") as output:

        json.dump(snapshot, output, indent=2)
        output.write("\n")

    print("REFERENCE IMPORT COMPLETE")


if __name__ == "__main__":

    try:
        main()

    except (OSError, ValueError, TypeError, KeyError) as error:

        raise SystemExit(f"IMPORT FAILED: {error}")
