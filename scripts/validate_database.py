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

conn.close()


