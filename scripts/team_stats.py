from datetime import datetime, timezone

from member_discovery import valid_account_id


TEAM_LIMITS = {
    "solo": 1,
    "solo-fpp": 1,
    "duo": 2,
    "duo-fpp": 2,
    "squad": 4,
    "squad-fpp": 4
}


def initialize_team_database(conn):

    conn.execute("""
        CREATE TABLE IF NOT EXISTS match_team_assignments (
            match_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            roster_id TEXT NOT NULL,
            team_size INTEGER NOT NULL,
            source TEXT NOT NULL,
            verified_at TEXT NOT NULL,

            PRIMARY KEY (match_id, account_id),

            FOREIGN KEY (match_id, account_id)
                REFERENCES player_matches(match_id, account_id),

            CHECK (team_size BETWEEN 1 AND 4),
            CHECK (length(roster_id) > 0),
            CHECK (source = 'pubg_match_roster')
        )
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_team_assignments_roster
        ON match_team_assignments(match_id, roster_id)
    """)


def extract_team_assignment(
    payload, account_id, expected_match_id
):

    if not valid_account_id(account_id):
        raise ValueError("Invalid tracked account ID")

    match = payload["data"]

    if match["id"] != expected_match_id:
        raise ValueError("Match ID mismatch")

    details = match["attributes"]
    mode = details.get("gameMode")

    if (
        details.get("matchType") != "official"
        or details.get("isCustomMatch", False)
        or mode not in TEAM_LIMITS
    ):
        raise ValueError("Unsupported match type or mode")

    participants = {}
    rosters = {}

    for item in payload.get("included", []):

        kind = item.get("type")

        if kind == "participant":

            pid = item["id"]

            if pid in participants:
                raise ValueError("Duplicate participant ID")

            participants[pid] = (
                item["attributes"]["stats"]
            )

        elif kind == "roster":

            rid = item["id"]

            if not isinstance(rid, str) or not rid.strip():
                raise ValueError("Invalid roster ID")

            if rid in rosters:
                raise ValueError("Duplicate roster ID")

            links = item["relationships"]["participants"]["data"]

            ids = []

            for link in links:

                if link.get("type") != "participant":
                    raise ValueError(
                        "Invalid participant relationship"
                    )

                ids.append(link["id"])

            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate team participant")

            rosters[rid] = ids

    tracked = [
        pid for pid, stats in participants.items()
        if stats.get("playerId") == account_id
    ]

    if len(tracked) != 1:
        raise ValueError(
            "Tracked participant is not uniquely identifiable"
        )

    tracked_id = tracked[0]

    matching = [
        rid for rid, ids in rosters.items()
        if tracked_id in ids
    ]

    if len(matching) != 1:
        raise ValueError(
            "Tracked team is not uniquely identifiable"
        )

    roster_id = matching[0]
    team_ids = rosters[roster_id]

    if not 1 <= len(team_ids) <= TEAM_LIMITS[mode]:
        raise ValueError("Invalid team size for match mode")

    human_accounts = set()

    for pid in team_ids:

        if pid not in participants:
            raise ValueError("Unresolved team participant")

        memberships = sum(
            pid in ids for ids in rosters.values()
        )

        if memberships != 1:
            raise ValueError(
                "Participant assigned to multiple teams"
            )

        player_id = participants[pid].get("playerId")

        if valid_account_id(player_id):

            if player_id in human_accounts:
                raise ValueError("Duplicate human account")

            human_accounts.add(player_id)

            occurrences = sum(
                stats.get("playerId") == player_id
                for stats in participants.values()
            )

            if occurrences != 1:
                raise ValueError(
                    "Human account appears multiple times"
                )

    return {
        "match_id": expected_match_id,
        "account_id": account_id,
        "roster_id": roster_id,
        "team_size": len(team_ids),
        "source": "pubg_match_roster"
    }


def store_team_assignment(
    conn, match_id, account_id, payload
):

    assignment = extract_team_assignment(
        payload, account_id, match_id
    )

    existing = conn.execute("""
        SELECT roster_id, team_size, source
        FROM match_team_assignments
        WHERE match_id = ? AND account_id = ?
    """, (match_id, account_id)).fetchone()

    values = (
        assignment["roster_id"],
        assignment["team_size"],
        assignment["source"]
    )

    if existing is not None:

        if tuple(existing) != values:
            raise ValueError(
                "Conflicting verified team assignment"
            )

        return False

    conn.execute("""
        INSERT INTO match_team_assignments (
            match_id,
            account_id,
            roster_id,
            team_size,
            source,
            verified_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        match_id,
        account_id,
        *values,
        datetime.now(timezone.utc).isoformat()
    ))

    return True
