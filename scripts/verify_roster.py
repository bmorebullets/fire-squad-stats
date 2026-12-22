import json
import time
import urllib.parse
import urllib.error

from collect import api_get, ROSTER_PATH

CLAN_ID = "clan.5b3757a892874ac9aa2a4183a2fbce7a"

SOURCE = (
    "https://www.pubgclans.net/includes/"
    "getClanMemberDataAjax.php"
    "?clanId=" + CLAN_ID +
    "&mode=unranked&gameMode=squad"
)

import urllib.request

with urllib.request.urlopen(SOURCE, timeout=60) as response:
    records = json.load(response)

candidates = {
    row["player_id"]: row["player_name"]
    for row in records
    if isinstance(row.get("player_id"), str)
    and row["player_id"].startswith("account.")
}

verified = {}
nonmembers = {}
unresolved = set(candidates)

print(f"Discovered candidates: {len(candidates)}")

for platform in ("xbox", "psn"):
    ids = sorted(unresolved)

    for start in range(0, len(ids), 10):
        batch = ids[start:start + 10]

        query = urllib.parse.urlencode({
            "filter[playerIds]": ",".join(batch)
        })

        try:
            result = api_get(
                f"/shards/{platform}/players?{query}"
            )

            for player in result.get("data", []):
                pid = player["id"]
                attrs = player["attributes"]
                name = attrs["name"]

                unresolved.discard(pid)

                if attrs.get("clanId") == CLAN_ID:
                    verified[pid] = {
                        "name": name,
                        "account_id": pid,
                        "platform": platform
                    }

                    print(f"VERIFIED: {name} | {platform}")

                else:
                    nonmembers[pid] = name
                    print(f"NOT FIRE: {name}")

        except Exception as error:
            print(f"Lookup error ({platform}): {error}")

        finally:
            time.sleep(7)

print("\nVERIFICATION SUMMARY")
print(f"Discovered candidates: {len(candidates)}")
print(f"Verified FIRE members: {len(verified)}")
print(f"Nonmembers: {len(nonmembers)}")
print(f"Unresolved: {len(unresolved)}")

for pid in sorted(unresolved):
    print(f"UNRESOLVED: {candidates[pid]}")

print("\nVERIFIED ROSTER")

for member in sorted(
    verified.values(),
    key=lambda x: x["name"].lower()
):
    print(
        f"{member['name']} | "
        f"{member['platform']} | "
        f"{member['account_id']}"
    )
