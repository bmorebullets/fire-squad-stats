import argparse
import csv
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from weekly_bot_stats import add_bot_statistics
from advanced_stats import calculate_advanced_stats
from historical_stats import calculate_historical_stats

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "fire_squad.db"
ROSTER_PATH = ROOT / "data" / "roster.json"
STATUS_PATH = ROOT / "data" / "roster_status.json"
REPORT_DIR = ROOT / "reports"

MIN_MATCHES = 20
EASTERN = ZoneInfo("America/New_York")

now = datetime.now(EASTERN)

current_monday = (
    now - timedelta(days=now.weekday())
).replace(hour=0, minute=0, second=0, microsecond=0)

parser = argparse.ArgumentParser()
parser.add_argument(
    "--week-start",
    help="Reporting week Monday in YYYY-MM-DD format"
)
parser.add_argument(
    "--allow-reference-unavailable",
    action="store_true",
    help="Continue official reporting if reference loading fails"
)

args = parser.parse_args()

if args.week_start:
    try:
        week_start = datetime.strptime(
            args.week_start, "%Y-%m-%d"
        ).replace(tzinfo=EASTERN)
    except ValueError:
        parser.error("Use YYYY-MM-DD format")

    if week_start.weekday() != 0:
        parser.error("Week start must be a Monday")

    if week_start >= current_monday:
        parser.error("Reporting week must be completed")
else:
    week_start = current_monday - timedelta(days=7)
week_end = week_start + timedelta(days=7)

start_utc = week_start.astimezone(timezone.utc)
end_utc = week_end.astimezone(timezone.utc)

start_sql = start_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
end_sql = end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

period_start = week_start.strftime("%Y-%m-%d")
period_end = (
    week_end - timedelta(days=1)
).strftime("%Y-%m-%d")

roster = json.loads(
    ROSTER_PATH.read_text(encoding="utf-8")
)

status = json.loads(
    STATUS_PATH.read_text(encoding="utf-8")
)

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row

def divide(numerator, denominator):
    return numerator / denominator if denominator else 0

players = []

for member in roster["members"]:

    row = conn.execute("""
        SELECT
            COUNT(*) AS rounds,
            COALESCE(SUM(CASE WHEN pm.placement = 1
                THEN 1 ELSE 0 END), 0) AS wins,
            COALESCE(SUM(CASE WHEN pm.placement BETWEEN 1 AND 10
                THEN 1 ELSE 0 END), 0) AS top10,
            COALESCE(SUM(pm.kills), 0) AS kills,
            COALESCE(SUM(pm.assists), 0) AS assists,
            COALESCE(SUM(pm.damage), 0) AS damage,
            COALESCE(SUM(pm.knocks), 0) AS knocks,
            COALESCE(SUM(pm.revives), 0) AS revives,
            COALESCE(SUM(pm.headshot_kills), 0) AS headshots,
            COALESCE(MAX(pm.longest_kill), 0) AS longest_kill,
            COALESCE(SUM(pm.survival_time), 0) AS survival
        FROM player_matches pm
        JOIN matches m ON m.match_id = pm.match_id
        WHERE pm.account_id = ?
          AND m.created_at >= ?
          AND m.created_at < ?
          AND m.match_type = 'official'
          AND m.game_mode IN (
              'solo', 'duo', 'squad',
              'solo-fpp', 'duo-fpp', 'squad-fpp'
          )
    """, (
        member["account_id"],
        start_sql,
        end_sql
    )).fetchone()

    rounds = row["rounds"]
    kills = row["kills"]
    assists = row["assists"]
    damage = row["damage"]

    kad = divide(
        kills + assists + damage / 100,
        rounds
    )

    player = {
        "rank": None,
        "name": member["name"],
        "account_id": member["account_id"],
        "platform": member["platform"],
        "eligible": rounds >= MIN_MATCHES,
        "rounds": rounds,
        "wins": row["wins"],
        "win_pct": round(
            divide(row["wins"], rounds) * 100, 2
        ),
        "top10": row["top10"],
        "kills": kills,
        "assists": assists,
        "damage": round(damage, 2),
        "adr": round(divide(damage, rounds), 2),
        "kpr": round(divide(kills, rounds), 2),
        "apr": round(divide(assists, rounds), 2),
        "kad": round(kad, 2),
        "knocks": row["knocks"],
        "revives": row["revives"],
        "headshots": row["headshots"],
        "headshot_pct": round(
            divide(row["headshots"], kills) * 100, 2
        ),
        "longest_kill_m": round(row["longest_kill"], 2),
        "avg_survival_min": round(
            divide(row["survival"], rounds) / 60, 2
        ),
        "_raw_kad": kad
    }

    player.update(calculate_advanced_stats(
        conn,
        member["account_id"],
        start_sql,
        end_sql
    ))

    player.update(calculate_historical_stats(
        conn,
        member["account_id"],
        datetime.fromisoformat(
            start_sql.replace("Z", "+00:00")
        ).astimezone(
            ZoneInfo("America/New_York")
        ).date()
    ))

    players.append(player)

adjusted_summary = add_bot_statistics(
    conn,
    players,
    period_start,
    period_end,
    start_sql,
    end_sql,
    allow_reference_unavailable=args.allow_reference_unavailable
)

players.sort(
    key=lambda p: (
        not p["eligible"],
        -p["_raw_kad"],
        -p["rounds"],
        p["name"].lower()
    )
)

rank = 0

for player in players:
    if player["eligible"]:
        rank += 1
        player["rank"] = rank


raw_eligible = [p for p in players if p["eligible"]]

def raw_award(player):
    return {
        "name": player["name"],
        "account_id": player["account_id"],
        "rounds": player["rounds"],
        "raw_kad": round(player["_raw_kad"], 8),
        "raw_rank": player["rank"],
        "status": "calculated"
    }

raw_summary = {
    "source": "PUBG API",
    "status": "available" if raw_eligible else "insufficient_matches",
    "minimum_matches": MIN_MATCHES,
    "eligible_players": len(raw_eligible),
    "highest_raw_kad": (
        raw_award(raw_eligible[0]) if raw_eligible else None
    ),
    "extinguisher": (
        raw_award(raw_eligible[-1])
        if len(raw_eligible) >= 2 else None
    )
}

for player in players:
    del player["_raw_kad"]

total_rounds = sum(p["rounds"] for p in players)
total_kills = sum(p["kills"] for p in players)
total_assists = sum(p["assists"] for p in players)
total_damage = sum(p["damage"] for p in players)
total_wins = sum(p["wins"] for p in players)

report = {
    "clan_name": roster["clan_name"],
    "clan_tag": roster["clan_tag"],
    "period_start": period_start,
    "period_end": period_end,
    "timezone": "America/New_York",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "minimum_matches": MIN_MATCHES,
    "roster_members": len(players),
    "official_member_count": status["official_member_count"],
    "roster_warnings": status["warnings"],
    "membership_basis": "Current verified roster",
    "active_players": sum(
        p["rounds"] > 0 for p in players
    ),
    "eligible_players": sum(
        p["eligible"] for p in players
    ),
    "summary": {
        "player_rounds": total_rounds,
        "player_wins": total_wins,
        "kills": total_kills,
        "assists": total_assists,
        "damage": round(total_damage, 2),
        "adr": round(
            divide(total_damage, total_rounds), 2
        ),
        "kad": round(
            divide(
                total_kills + total_assists +
                total_damage / 100,
                total_rounds
            ), 2
        ),
        "win_pct": round(
            divide(total_wins, total_rounds) * 100, 2
        )
    },
    "raw_rankings": raw_summary,
    "adjusted_rankings": adjusted_summary,
    "players": players
}

# Team chemistry uses the same completed reporting week.
from team_chemistry import calculate as calculate_team_chemistry
from validate_publication import check_json as check_public_json
from datetime import date as chemistry_date

try:
    chemistry = calculate_team_chemistry(
        DB_PATH,
        chemistry_date.fromisoformat(str(period_start)),
        roster_account_ids={m["account_id"] for m in roster["members"]}
    )
except ValueError:
    chemistry = {"status": "unavailable", "reason": "team_data_validation_failed"}
else:
    if (chemistry["player_rounds"] != report["summary"]["player_rounds"]
            or chemistry["active_members"] != report["active_players"]):
        chemistry = {"status": "unavailable", "reason": "weekly_scope_mismatch"}
    else:
        chemistry["status"] = "available"
check_public_json(chemistry)
report["team_chemistry"] = chemistry

REPORT_DIR.mkdir(parents=True, exist_ok=True)

json_path = REPORT_DIR / f"weekly_{period_start}.json"
csv_path = REPORT_DIR / f"weekly_{period_start}.csv"

json_path.write_text(
    json.dumps(report, indent=2) + "\n",
    encoding="utf-8"
)

with csv_path.open(
    "w", newline="", encoding="utf-8"
) as file:
    writer = csv.DictWriter(
        file,
        fieldnames=list(players[0].keys()),
        lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(players)

print("FIRE SQUAD WEEKLY PERFORMANCE")
print("=" * 85)
print(f"Period: {period_start} through {period_end}")
print(f"Roster members: {len(players)}")
print(f"Active players: {report['active_players']}")
print(f"Eligible players: {report['eligible_players']}")
print(f"Minimum matches: {MIN_MATCHES}")
print(f"Total player rounds: {total_rounds}")
print()

print(
    f"{'Rank':>4} {'Player':20} {'Rounds':>6} "
    f"{'Wins':>5} {'Kills':>5} {'ADR':>8} {'KAD':>6}"
)

print("-" * 85)

for p in players:
    position = str(p["rank"]) if p["eligible"] else "-"

    print(
        f"{position:>4} {p['name']:20} "
        f"{p['rounds']:6} {p['wins']:5} "
        f"{p['kills']:5} {p['adr']:8.2f} "
        f"{p['kad']:6.2f}"
    )

print("\nROSTER WARNINGS")
for warning in report["roster_warnings"]:
    print(warning)

print("\nREPORT FILES")
print(json_path)
print(csv_path)

conn.close()

