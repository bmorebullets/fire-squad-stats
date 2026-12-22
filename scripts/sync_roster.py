import json
import time
import os
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from collect import api_get

ROOT = Path(__file__).resolve().parents[1]
ROSTER_PATH = ROOT / "data" / "roster.json"
STATUS_PATH = ROOT / "data" / "roster_status.json"
HISTORY_PATH = ROOT / "data" / "membership_history.json"

CLAN_ID = "clan.5b3757a892874ac9aa2a4183a2fbce7a"

SOURCE = (
    "https://www.pubgclans.net/includes/"
    "getClanMemberDataAjax.php?"
    f"clanId={CLAN_ID}&mode=unranked&gameMode=squad"
)

NOW = datetime.now(timezone.utc).isoformat()

def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default

def save_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(data, indent=2) + "\n",
        encoding="utf-8"
    )
    temp.replace(path)

roster = load_json(ROSTER_PATH, {})
history = load_json(HISTORY_PATH, [])

existing = {
    m["account_id"]: m
    for m in roster["members"]
}

candidates = set(existing)
active = dict(existing)
verified = {}
departed = {}
warnings = []

official_count = None
discovery_count = None

print("FIRE SQUAD ROSTER SYNCHRONIZATION")
print("=" * 60)

clan_level = None

try:
    clan = api_get(f"/shards/xbox/clans/{CLAN_ID}")
    official_count = clan["data"]["attributes"]["clanMemberCount"]
    clan_level = clan["data"]["attributes"].get("clanLevel")
    print("Official clan level:", clan_level)
    print("Official clan count:", official_count)
except Exception as error:
    warnings.append(f"Clan lookup failed: {error}")

time.sleep(7)

if os.environ.get("ENABLE_ROSTER_DISCOVERY") == "1":
    try:
        with urllib.request.urlopen(SOURCE, timeout=60) as response:
            records = json.load(response)

        discovered = {
            row["player_id"]
            for row in records
            if isinstance(row.get("player_id"), str)
            and row["player_id"].startswith("account.")
        }

        discovery_count = len(discovered)
        candidates.update(discovered)

        print("Discovered members:", discovery_count)

    except Exception as error:
        warnings.append(f"Discovery failed: {error}")
else:
    print("External discovery disabled")

unresolved = set(candidates)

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

                if pid not in batch:
                    continue

                attrs = player["attributes"]
                name = attrs["name"]

                if "clanId" not in attrs:
                    continue

                unresolved.discard(pid)

                if attrs["clanId"] == CLAN_ID:

                    member = {
                        "name": name,
                        "account_id": pid,
                        "platform": platform
                    }

                    verified[pid] = member
                    active[pid] = member

                    print(f"VERIFIED: {name} | {platform}")

                elif pid in existing:

                    departed[pid] = existing[pid]
                    active.pop(pid, None)

                    print(f"DEPARTED: {name}")

        except Exception as error:
            warnings.append(
                f"{platform} lookup failed: {error}"
            )

        finally:
            time.sleep(7)

for pid, member in verified.items():

    if pid not in existing:

        history.append({
            "event": "first_seen",
            "observed_at": NOW,
            **member
        })

    elif existing[pid]["name"] != member["name"]:

        history.append({
            "event": "name_changed",
            "observed_at": NOW,
            "account_id": pid,
            "old_name": existing[pid]["name"],
            "new_name": member["name"]
        })

for pid, member in departed.items():

    history.append({
        "event": "departure_observed",
        "observed_at": NOW,
        **member
    })

if unresolved:
    warnings.append(
        f"Unresolved candidate accounts: {len(unresolved)}"
    )

if official_count is not None and official_count != len(active):

    warnings.append(
        f"Official count {official_count} differs "
        f"from active roster count {len(active)}"
    )

roster["members"] = sorted(
    active.values(),
    key=lambda m: m["name"].lower()
)

status = {
    "checked_at": NOW,
    "official_member_count": official_count,
    "clan_level": clan_level,
    "discovery_member_count": discovery_count,
    "active_members": len(active),
    "verified_members": len(verified),
    "new_members": len(set(verified) - set(existing)),
    "departed_members": len(departed),
    "unresolved_accounts": sorted(unresolved),
    "warnings": warnings
}

save_json(HISTORY_PATH, history)
save_json(ROSTER_PATH, roster)
save_json(STATUS_PATH, status)

print("\nSYNCHRONIZATION SUMMARY")
print("=" * 60)

for key, value in status.items():
    print(f"{key}: {value}")

print("\nRoster synchronization completed.")
