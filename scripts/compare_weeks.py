import argparse
import csv
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports"
EASTERN = ZoneInfo("America/New_York")

parser = argparse.ArgumentParser()

parser.add_argument(
    "--week-start",
    help="Current reporting week Monday (YYYY-MM-DD)"
)

args = parser.parse_args()

now = datetime.now(EASTERN)

current_monday = (
    now - timedelta(days=now.weekday())
).replace(hour=0, minute=0, second=0, microsecond=0)

if args.week_start:
    try:
        week_start = datetime.strptime(
            args.week_start, "%Y-%m-%d"
        ).replace(tzinfo=EASTERN)
    except ValueError:
        parser.error("Use YYYY-MM-DD format")
else:
    week_start = current_monday - timedelta(days=7)

if week_start.weekday() != 0:
    parser.error("Week start must be a Monday")

if week_start >= current_monday:
    parser.error("Reporting week must be completed")

previous_start = week_start - timedelta(days=7)

current_date = week_start.strftime("%Y-%m-%d")
previous_date = previous_start.strftime("%Y-%m-%d")

def load_report(date):
    path = REPORT_DIR / f"weekly_{date}.json"

    if not path.exists():
        raise SystemExit(f"Missing report: {path}")

    return json.loads(
        path.read_text(encoding="utf-8")
    )

current = load_report(current_date)
previous = load_report(previous_date)

def delta(current_value, previous_value):
    return round(current_value - previous_value, 2)

def percent_change(current_value, previous_value):
    if previous_value == 0:
        return None

    return round(
        (current_value - previous_value)
        / previous_value * 100,
        2
    )

previous_players = {
    p["account_id"]: p
    for p in previous["players"]
}

current_players = {
    p["account_id"]: p
    for p in current["players"]
}

comparisons = []

for player in current["players"]:

    old = previous_players.get(player["account_id"])

    result = {
        "name": player["name"],
        "account_id": player["account_id"],
        "current_rank": player["rank"],
        "previous_rank": old["rank"] if old else None,
        "rank_change": None,
        "eligibility_status": None,
        "current_rounds": player["rounds"],
        "previous_rounds": old["rounds"] if old else None,
        "current_kad": player["kad"],
        "previous_kad": old["kad"] if old else None,
        "current_adr": player["adr"],
        "previous_adr": old["adr"] if old else None,
        "rounds_change": None,
        "rounds_pct_change": None,
        "kad_change": None,
        "kad_pct_change": None,
        "adr_change": None,
        "adr_pct_change": None,
        "kills_change": None,
        "assists_change": None,
        "wins_change": None,
        "win_pct_point_change": None,
        "kpr_change": None
    }

    if old is None:
        result["eligibility_status"] = "new_roster_member"

    elif player["eligible"] and old["eligible"]:

        result["eligibility_status"] = "qualified"

        result["rank_change"] = (
            old["rank"] - player["rank"]
        )

    elif player["eligible"]:
        result["eligibility_status"] = "newly_qualified"

    elif old["eligible"]:
        result["eligibility_status"] = "no_longer_qualified"

    else:
        result["eligibility_status"] = "unqualified"

    if old is not None:

        for metric in ("rounds", "kills", "assists", "wins"):
            result[f"{metric}_change"] = delta(
                player[metric], old[metric]
            )

        result["rounds_pct_change"] = percent_change(
            player["rounds"], old["rounds"]
        )

        if player["rounds"] > 0 and old["rounds"] > 0:

            for metric in ("kad", "adr", "kpr"):
                result[f"{metric}_change"] = delta(
                    player[metric], old[metric]
                )

            for metric in ("kad", "adr"):
                result[f"{metric}_pct_change"] = (
                    percent_change(
                        player[metric], old[metric]
                    )
                )

            result["win_pct_point_change"] = delta(
                player["win_pct"], old["win_pct"]
            )

    comparisons.append(result)

warnings = sorted(set(
    current.get("roster_warnings", []) +
    previous.get("roster_warnings", [])
))

if previous_date <= "2026-12-07":
    warnings.append(
        "Previous reporting period has potentially "
        "incomplete historical match coverage."
    )

if previous_date < "2026-12-21":
    warnings.append(
        "Historical membership at match time "
        "has not been established."
    )

summary = {}

for metric in (
    "player_rounds",
    "player_wins",
    "kills",
    "assists",
    "damage",
    "adr",
    "kad",
    "win_pct"
):
    new_value = current["summary"][metric]
    old_value = previous["summary"][metric]

    summary[metric] = {
        "current": new_value,
        "previous": old_value,
        "change": delta(new_value, old_value),
        "pct_change": percent_change(
            new_value, old_value
        )
    }

for metric in ("active_players", "eligible_players"):
    summary[metric] = {
        "current": current[metric],
        "previous": previous[metric],
        "change": delta(
            current[metric], previous[metric]
        )
    }

report = {
    "clan_name": current["clan_name"],
    "current_period": {
        "start": current["period_start"],
        "end": current["period_end"]
    },
    "previous_period": {
        "start": previous["period_start"],
        "end": previous["period_end"]
    },
    "minimum_matches": current["minimum_matches"],
    "comparison_status": (
        "provisional" if warnings
        else "no_known_coverage_warnings"
    ),
    "warnings": warnings,
    "summary": summary,
    "players": comparisons,
    "departed_or_absent_players": [
        p["name"]
        for pid, p in previous_players.items()
        if pid not in current_players
    ]
}

json_path = (
    REPORT_DIR / f"comparison_{current_date}.json"
)

csv_path = (
    REPORT_DIR / f"comparison_{current_date}.csv"
)

json_path.write_text(
    json.dumps(report, indent=2) + "\n",
    encoding="utf-8"
)

with csv_path.open(
    "w", newline="", encoding="utf-8"
) as file:

    writer = csv.DictWriter(
        file,
        fieldnames=list(comparisons[0].keys()),
        lineterminator="\n"
    )

    writer.writeheader()
    writer.writerows(comparisons)

print("FIRE SQUAD WEEK-OVER-WEEK COMPARISON")
print("=" * 95)

print(f"Current week: {current_date}")
print(f"Previous week: {previous_date}")
print(f"Players compared: {len(comparisons)}")
print(f"Status: {report['comparison_status']}")

print()

print(
    f"{'Player':20} {'Old':>4} {'New':>4} "
    f"{'Rank +/-':>8} {'KAD +/-':>8} "
    f"{'ADR +/-':>8} {'Rounds +/-':>10}"
)

print("-" * 95)

def display(value):
    return "-" if value is None else str(value)

def signed(value):
    if value is None:
        return "-"

    return f"{value:+g}"

for p in comparisons:

    print(
        f"{p['name']:20} "
        f"{display(p['previous_rank']):>4} "
        f"{display(p['current_rank']):>4} "
        f"{signed(p['rank_change']):>8} "
        f"{signed(p['kad_change']):>8} "
        f"{signed(p['adr_change']):>8} "
        f"{signed(p['rounds_change']):>10}"
    )

print("\nDATA QUALITY WARNINGS")

for warning in warnings:
    print(warning)

print("\nREPORT FILES")
print(json_path)
print(csv_path)
