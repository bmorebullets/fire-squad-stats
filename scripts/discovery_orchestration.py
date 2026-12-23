from datetime import datetime, timezone

from discovery_cache import (
    reserve_candidates,
    record_verification,
    prune_candidates,
    remaining_budget
)

from verify_candidates import verify_candidates
from roster_enrollment import enroll_confirmed_members


def process_discovery(
    connection,
    roster,
    history,
    clan_id,
    api_get,
    persist_reservation,
    now=None,
    sleep=None
):
    now = now or datetime.now(timezone.utc)

    known = {
        member["account_id"]
        for member in roster["members"]
    }

    if len(known) != len(roster["members"]):
        raise ValueError("Duplicate roster accounts")

    if roster.get("clan_id") != clan_id:
        raise ValueError("Roster clan ID mismatch")

    pruned = prune_candidates(connection, known, now)
    connection.commit()

    selected = reserve_candidates(
        connection, known, now
    )

    if selected:
        # Must succeed before any candidate API request.
        persist_reservation(connection)

        options = {}

        if sleep is not None:
            options["sleep"] = sleep

        result = verify_candidates(
            selected,
            clan_id,
            api_get,
            **options
        )
    else:
        result = {
            "confirmed": {},
            "nonmembers": [],
            "unresolved": [],
            "warnings": [],
            "requests": 0
        }

    confirmed = set(result["confirmed"])
    nonmembers = set(result["nonmembers"])
    unresolved = set(result["unresolved"])

    if (
        confirmed & nonmembers
        or confirmed & unresolved
        or nonmembers & unresolved
        or confirmed | nonmembers | unresolved != set(selected)
    ):
        raise ValueError("Invalid verification result partition")

    enrollment = enroll_confirmed_members(
        roster,
        history,
        result["confirmed"],
        now
    )

    try:
        for status, accounts in (
            ("confirmed", confirmed),
            ("nonmember", nonmembers),
            ("unresolved", unresolved)
        ):
            for account_id in accounts:
                record_verification(
                    connection,
                    account_id,
                    status,
                    now
                )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    return {
        "roster": enrollment["roster"],
        "history": enrollment["history"],
        "enrolled": enrollment["enrolled"],
        "summary": {
            "reserved": len(selected),
            "confirmed": len(confirmed),
            "nonmembers": len(nonmembers),
            "unresolved": len(unresolved),
            "enrolled": len(enrollment["enrolled"]),
            "requests": result["requests"],
            "remaining_budget": remaining_budget(
                connection, now
            ),
            "pruned": pruned,
            "warnings": result["warnings"]
        }
    }
