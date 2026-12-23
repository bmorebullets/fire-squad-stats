import os
import json
import sqlite3
from contextlib import closing
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def read_json(name):
    return json.loads(
        (DATA / name).read_text(encoding="utf-8")
    )


def write_json(name, value):
    from cache_encryption import atomic_write

    atomic_write(
        DATA / name,
        (json.dumps(value, indent=2) + "\n").encode("utf-8")
    )


def main():

    if os.environ.get("ENABLE_MATCH_DISCOVERY") != "1":
        print("Automatic member enrollment disabled")
        return

    from collect import (
        api_get,
        collect_player,
        initialize_database,
        DB_PATH
    )

    from cache_encryption import (
        load_key,
        ENCRYPTED_CACHE_PATH
    )

    from cache_persistence import open_cache, persist_cache
    from discovery_git import persist_remote_reservation
    from discovery_orchestration import process_discovery

    roster = read_json("roster.json")
    history = read_json("membership_history.json")
    status = read_json("roster_status.json")

    key = load_key()

    cache = open_cache(ENCRYPTED_CACHE_PATH, key)

    try:

        result = process_discovery(
            cache,
            roster,
            history,
            roster["clan_id"],
            api_get,
            lambda connection: persist_remote_reservation(
                connection, key
            )
        )

        enrolled = set(result["enrolled"])
        updated_roster = result["roster"]

        if enrolled:

            with closing(sqlite3.connect(DB_PATH)) as connection, connection:

                connection.execute("PRAGMA foreign_keys = ON")
                initialize_database(connection)

                for member in updated_roster["members"]:

                    if member["account_id"] not in enrolled:
                        continue

                    failures = collect_player(
                        connection,
                        member,
                        roster["clan_id"],
                        require_membership=True
                    )

                    if failures:
                        raise RuntimeError(
                            "New member collection failed"
                        )

                    stored = connection.execute(
                        "SELECT 1 FROM players "
                        "WHERE account_id = ?",
                        (member["account_id"],)
                    ).fetchone()

                    if not stored:
                        raise RuntimeError(
                            "New member missing from database"
                        )

                    time.sleep(7)

            status["active_members"] = len(
                updated_roster["members"]
            )

            status["verified_members"] += len(enrolled)
            status["new_members"] += len(enrolled)

            official_count = status.get(
                "official_member_count"
            )

            status["warnings"] = [
                warning for warning in status["warnings"]
                if not warning.startswith("Official count ")
            ]

            if (
                official_count is not None
                and official_count != status["active_members"]
            ):
                status["warnings"].append(
                    f"Official count {official_count} differs "
                    f"from active roster count "
                    f"{status['active_members']}"
                )

            write_json("roster.json", updated_roster)
            write_json(
                "membership_history.json",
                result["history"]
            )
            write_json("roster_status.json", status)

        persist_cache(
            cache,
            ENCRYPTED_CACHE_PATH,
            key
        )

        print("\n=== DISCOVERY SUMMARY ===")

        for field, value in result["summary"].items():
            print(f"{field}: {value}")

    finally:
        cache.close()


if __name__ == "__main__":
    main()
