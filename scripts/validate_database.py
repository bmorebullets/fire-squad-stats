import sqlite3
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "fire_squad.db"
ROSTER = ROOT / "data" / "roster.json"

roster = json.loads(ROSTER.read_text())
conn = sqlite3.connect(DB)

def scalar(sql):
    return conn.execute(sql).fetchone()[0]

print("FIRE SQUAD DATABASE VALIDATION")
print("=" * 65)

print("Integrity:", scalar("PRAGMA integrity_check"))
print("Foreign key violations:",
      len(conn.execute("PRAGMA foreign_key_check").fetchall()))

print("Roster members:", len(roster["members"]))
print("Stored players:", scalar("SELECT COUNT(*) FROM players"))
print("Unique matches:", scalar("SELECT COUNT(*) FROM matches"))
print("Player matches:", scalar("SELECT COUNT(*) FROM player_matches"))

print("Duplicate player matches:", scalar("""
    SELECT COUNT(*) FROM (
        SELECT match_id, account_id
        FROM player_matches
        GROUP BY match_id, account_id
        HAVING COUNT(*) > 1
    )
"""))

print("Non-official matches:", scalar("""
    SELECT COUNT(*) FROM matches
    WHERE match_type <> 'official'
       OR match_type IS NULL
"""))

print("\nMATCH HISTORY")
print("Earliest:", scalar("SELECT MIN(created_at) FROM matches"))
print("Latest:", scalar("SELECT MAX(created_at) FROM matches"))

print("\nMATCHES BY GAME MODE")
for row in conn.execute("""
    SELECT game_mode, COUNT(*)
    FROM matches
    GROUP BY game_mode
    ORDER BY COUNT(*) DESC
"""):
    print(f"{row[0]:15} {row[1]:5}")

print("\nPLAYER COVERAGE")
print(f"{'Player':20} {'Matches':>8}")
print("-" * 30)

for row in conn.execute("""
    SELECT p.name, COUNT(pm.match_id)
    FROM players p
    LEFT JOIN player_matches pm
        ON p.account_id = pm.account_id
    GROUP BY p.account_id, p.name
    ORDER BY COUNT(pm.match_id) DESC
"""):
    print(f"{row[0]:20} {row[1]:8}")

roster_ids = {
    m["account_id"] for m in roster["members"]
}

stored_ids = {
    row[0] for row in
    conn.execute("SELECT account_id FROM players")
}

print("\nROSTER RECONCILIATION")
print("Missing roster members:", len(roster_ids - stored_ids))
print("Historical or inactive players:", len(stored_ids - roster_ids))


print("\nTEAM ASSIGNMENT VALIDATION")
print("=" * 65)

if conn.execute(
    "PRAGMA integrity_check"
).fetchall() != [("ok",)]:
    raise SystemExit("Database integrity check failed")

if conn.execute("PRAGMA foreign_key_check").fetchall():
    raise SystemExit("Foreign key violations detected")

invalid_assignments = scalar("""
    SELECT COUNT(*)
    FROM match_team_assignments t
    JOIN matches m
        ON m.match_id = t.match_id
    WHERE m.match_type IS NULL
       OR m.match_type <> 'official'
       OR t.source <> 'pubg_match_roster'
       OR LENGTH(TRIM(t.roster_id)) = 0
       OR t.team_size < 1
       OR t.team_size > CASE
           WHEN m.game_mode IN (
               'solo', 'solo-fpp'
           ) THEN 1
           WHEN m.game_mode IN (
               'duo', 'duo-fpp'
           ) THEN 2
           WHEN m.game_mode IN (
               'squad', 'squad-fpp'
           ) THEN 4
           ELSE 0
       END
""")

print("Invalid team assignments:", invalid_assignments)

if invalid_assignments:
    raise SystemExit("Invalid team assignments detected")

invalid_rosters = scalar("""
    SELECT COUNT(*)
    FROM (
        SELECT
            match_id,
            roster_id,
            COUNT(*) AS tracked_players,
            MIN(team_size) AS minimum_size,
            MAX(team_size) AS maximum_size
        FROM match_team_assignments
        GROUP BY match_id, roster_id
        HAVING tracked_players > minimum_size
            OR minimum_size <> maximum_size
    )
""")

print("Inconsistent team rosters:", invalid_rosters)

if invalid_rosters:
    raise SystemExit("Inconsistent team rosters detected")

total_records = scalar("""
    SELECT COUNT(*) FROM player_matches
""")

verified_records = scalar("""
    SELECT COUNT(*) FROM match_team_assignments
""")

missing_records = scalar("""
    SELECT COUNT(*)
    FROM player_matches pm
    LEFT JOIN match_team_assignments t
        ON t.match_id = pm.match_id
        AND t.account_id = pm.account_id
    WHERE t.account_id IS NULL
""")

total_matches = scalar("""
    SELECT COUNT(DISTINCT match_id)
    FROM player_matches
""")

incomplete_matches = scalar("""
    SELECT COUNT(DISTINCT pm.match_id)
    FROM player_matches pm
    LEFT JOIN match_team_assignments t
        ON t.match_id = pm.match_id
        AND t.account_id = pm.account_id
    WHERE t.account_id IS NULL
""")

if verified_records + missing_records != total_records:
    raise SystemExit("Team assignment accounting mismatch")

complete_matches = total_matches - incomplete_matches

assignment_pct = (
    verified_records / total_records * 100
    if total_records else 0
)

match_pct = (
    complete_matches / total_matches * 100
    if total_matches else 0
)

print("Total player records:", total_records)
print("Verified team assignments:", verified_records)
print("Missing team assignments:", missing_records)
print("Complete matches:", complete_matches)
print("Incomplete matches:", incomplete_matches)

print(
    f"Assignment coverage: {assignment_pct:.2f}%"
)

print(
    f"Complete match coverage: {match_pct:.2f}%"
)

if missing_records:
    print("WARNING: Team assignment coverage is incomplete")

print("\nTEAM DATABASE VALIDATION PASSED")

conn.close()


