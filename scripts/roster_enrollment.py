from copy import deepcopy
from datetime import datetime, timezone

from member_discovery import valid_account_id


def enroll_confirmed_members(roster, history, confirmed,
                             now=None):

    now = now or datetime.now(timezone.utc)

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")

    observed_at = now.astimezone(timezone.utc).isoformat()

    updated_roster = deepcopy(roster)
    updated_history = deepcopy(history)

    active = {
        member["account_id"]: member
        for member in updated_roster["members"]
    }

    if len(active) != len(updated_roster["members"]):
        raise ValueError("Duplicate existing roster accounts")

    historical_accounts = {
        event.get("account_id")
        for event in updated_history
    }

    enrolled = []

    for account_id, member in sorted(confirmed.items()):

        if not valid_account_id(account_id):
            raise ValueError("Invalid confirmed account ID")

        if member.get("account_id") != account_id:
            raise ValueError("Confirmed account ID mismatch")

        name = member.get("name")
        platform = member.get("platform")

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Invalid confirmed member name")

        if platform not in ("xbox", "psn"):
            raise ValueError("Invalid confirmed member platform")

        if account_id in active:
            continue

        record = {
            "account_id": account_id,
            "name": name,
            "platform": platform
        }

        event = (
            "return_observed"
            if account_id in historical_accounts
            else "first_seen"
        )

        active[account_id] = record

        updated_history.append({
            "event": event,
            "observed_at": observed_at,
            "source": "official_pubg_api_match_discovery",
            "membership_join_date": None,
            **record
        })

        enrolled.append(account_id)

    updated_roster["members"] = sorted(
        active.values(),
        key=lambda member: (
            member["name"].casefold(),
            member["account_id"]
        )
    )

    return {
        "roster": updated_roster,
        "history": updated_history,
        "enrolled": enrolled
    }
