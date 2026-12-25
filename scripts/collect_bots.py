"""Collect one dated bot observation without plaintext persistence."""
import argparse
import json
from pathlib import Path
from datetime import datetime, timezone
from bot_history import day, observation, append
from bot_archive_transport import baseline, read_state, publish
from ban_history import validate_expected_members
from ban_history_encryption import load_key
from pubgclans_api import PUBGClansClient, PUBGClansAPIError


def collect(repo, roster_path, key, *, authorize_initialize=False, client_factory=PUBGClansClient, observed_at=None):
    roster = json.loads(Path(roster_path).read_text(encoding="utf-8"))
    if roster["clan_id"] != "clan.5b3757a892874ac9aa2a4183a2fbce7a":
        raise ValueError("Wrong clan.")
    members = validate_expected_members({m["account_id"]: m for m in roster["members"]})
    if len(members) != len(roster["members"]) or len(members)>100:
        raise ValueError("Invalid roster size.")
    head = baseline(repo)
    _, history = read_state(repo, key, allow_missing=authorize_initialize)
    now = observed_at or datetime.now(timezone.utc).isoformat()
    if day(now) in history["days"]:
        return "duplicate"
    if history["days"] and day(now) < max(history["days"]):
        raise ValueError("Out of order collection.")
    try:
        result = client_factory().get_bot_stats(list(members))
    except PUBGClansAPIError:
        result = None
    end = observed_at or datetime.now(timezone.utc).isoformat()
    if day(end) != day(now):
        raise ValueError("Collection crossed date boundary.")
    entry = observation(members, result, end)
    publish(repo, append(history, entry), key, head, authorize_initialize=authorize_initialize)
    return entry["status"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--private-checkout", required=True)
    p.add_argument("--roster", default="data/roster.json")
    p.add_argument("--authorize-initialize", action="store_true")
    a = p.parse_args()
    try:
        status = collect(a.private_checkout, a.roster, load_key(), authorize_initialize=a.authorize_initialize)
    except Exception:
        raise SystemExit("Bot collection aborted; inspect private archive state.") from None
    print("Bot collection status:", status)
    return int(status in ("failed", "partial"))

if __name__ == "__main__":
    raise SystemExit(main())
