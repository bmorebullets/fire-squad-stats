import re

ACCOUNT_PATTERN = re.compile(r"account\.[0-9a-fA-F]{32}")

DISCOVERY_MODES = {
    "duo",
    "duo-fpp",
    "squad",
    "squad-fpp",
}


def valid_account_id(value):
    return (
        isinstance(value, str)
        and ACCOUNT_PATTERN.fullmatch(value) is not None
    )


def discover_candidates(payload, tracked_account_id, known_accounts):
    if not valid_account_id(tracked_account_id):
        raise ValueError("Invalid tracked account ID")

    known = set(known_accounts)

    if tracked_account_id not in known:
        raise ValueError("Tracked account is not in the known roster")

    details = payload["data"]["attributes"]

    if (
        details.get("matchType") != "official"
        or details.get("isCustomMatch", False)
        or details.get("gameMode") not in DISCOVERY_MODES
    ):
        return set()

    participants = {}
    teams = []

    for item in payload.get("included", []):
        item_type = item.get("type")

        if item_type == "participant":
            pid = item["id"]

            if pid in participants:
                raise ValueError("Duplicate participant relationship")

            participants[pid] = item["attributes"]["stats"]

        elif item_type == "roster":
            teams.append(item)

    tracked_ids = {
        pid
        for pid, stats in participants.items()
        if stats.get("playerId") == tracked_account_id
    }

    if len(tracked_ids) != 1:
        raise ValueError(
            "Tracked participant could not be uniquely identified"
        )

    matching_teams = []

    for team in teams:
        links = team["relationships"]["participants"]["data"]

        ids = {link["id"] for link in links}

        if tracked_ids.intersection(ids):
            if len(ids) != len(links):
                raise ValueError("Duplicate team participant")

            matching_teams.append(ids)

    if len(matching_teams) != 1:
        raise ValueError(
            "Tracked team could not be uniquely identified"
        )

    team_ids = matching_teams[0]

    maximum_size = (
        2 if details["gameMode"].startswith("duo") else 4
    )

    if not 1 <= len(team_ids) <= maximum_size:
        raise ValueError("Unexpected team size")

    candidates = set()

    for pid in team_ids:
        if pid not in participants:
            raise ValueError("Unresolved team participant")

        account_id = participants[pid].get("playerId")

        if valid_account_id(account_id) and account_id not in known:
            candidates.add(account_id)

    return candidates
