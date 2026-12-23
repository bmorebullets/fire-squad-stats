import os
import json
import sqlite3
from contextlib import closing
import time
import urllib.request
import urllib.parse
import urllib.error

from team_stats import (
    initialize_team_database,
    store_team_assignment
)

from pathlib import Path
from datetime import datetime, timezone

from bot_stats import (
    initialize_bot_database,
    store_bot_stats
)

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "fire_squad.db"
ROSTER_PATH = ROOT / "data" / "roster.json"

API_KEY = os.environ.get("PUBG_API_KEY")
BASE_URL = "https://api.pubg.com"

VALID_MODES = {
    "solo", "solo-fpp",
    "duo", "duo-fpp",
    "squad", "squad-fpp"
}

if not API_KEY:
    raise SystemExit("PUBG_API_KEY environment variable is missing.")

HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Accept": "application/vnd.api+json"
}


def api_get(path, authenticated=True):
    headers = HEADERS if authenticated else {
        "Accept": "application/vnd.api+json"
    }

    request = urllib.request.Request(
        BASE_URL + path,
        headers=headers
    )

    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)

        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504):
                raise

            if attempt == 3:
                raise

            delay = error.headers.get("Retry-After", "")
            time.sleep(int(delay) if delay.isdigit() else 60)

        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise

            time.sleep(10 * (attempt + 1))


def initialize_database(connection):
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS players (
            account_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            platform TEXT,
            clan_id TEXT,
            last_verified TEXT
        );

        CREATE TABLE IF NOT EXISTS matches (
            match_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            game_mode TEXT,
            map_name TEXT,
            match_type TEXT,
            duration INTEGER
        );

        CREATE TABLE IF NOT EXISTS player_matches (
            match_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            kills INTEGER DEFAULT 0,
            assists INTEGER DEFAULT 0,
            damage REAL DEFAULT 0,
            knocks INTEGER DEFAULT 0,
            revives INTEGER DEFAULT 0,
            headshot_kills INTEGER DEFAULT 0,
            longest_kill REAL DEFAULT 0,
            survival_time REAL DEFAULT 0,
            placement INTEGER,
            PRIMARY KEY (match_id, account_id),
            FOREIGN KEY (match_id) REFERENCES matches(match_id),
            FOREIGN KEY (account_id) REFERENCES players(account_id)
        );

        CREATE INDEX IF NOT EXISTS idx_match_date
        ON matches(created_at);

        CREATE INDEX IF NOT EXISTS idx_player_matches
        ON player_matches(account_id);
    """)

    initialize_bot_database(connection)
    initialize_team_database(connection)
    connection.commit()


def collect_player(connection, member, clan_id,
                   discovery_callback=None,
                   require_membership=False):
    name = member["name"]
    platform = member["platform"]
    account_id = member["account_id"]

    print(f"\nCollecting player: {name}")

    player = api_get(
        f"/shards/{platform}/players/{account_id}"
    )["data"]

    attributes = player["attributes"]

    if attributes.get("clanId") != clan_id:
        if require_membership:
            raise RuntimeError(
                "Required clan membership verification failed"
            )
        print("Skipped: Clan membership could not be verified.")
        return 0

    connection.execute("""
        INSERT INTO players
        (account_id, name, platform, clan_id, last_verified)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(account_id) DO UPDATE SET
            name = excluded.name,
            platform = excluded.platform,
            clan_id = excluded.clan_id,
            last_verified = excluded.last_verified
    """, (
        account_id,
        attributes["name"],
        platform,
        clan_id,
        datetime.now(timezone.utc).isoformat()
    ))

    connection.commit()

    matches = player["relationships"]["matches"]["data"]

    print(f"Available matches: {len(matches)}")

    added = 0
    skipped = 0
    failed = 0
    discovery_failures = 0

    for match in matches:
        match_id = match["id"]

        exists = connection.execute("""
            SELECT 1 FROM player_matches
            WHERE match_id = ? AND account_id = ?
        """, (match_id, account_id)).fetchone()

        if exists:
            skipped += 1
            continue

        try:
            payload = api_get(
                f"/shards/console/matches/{match_id}",
                authenticated=False
            )

            details = payload["data"]["attributes"]

            if (
                details.get("matchType") != "official"
                or details.get("isCustomMatch", False)
                or details.get("gameMode") not in VALID_MODES
            ):
                skipped += 1
                continue

            participant = next(
                (
                    item["attributes"]["stats"]
                    for item in payload.get("included", [])
                    if item["type"] == "participant"
                    and item["attributes"]["stats"].get("playerId")
                    == account_id
                ),
                None
            )

            if participant is None:
                failed += 1
                continue

            connection.execute("""
                INSERT OR IGNORE INTO matches
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                match_id,
                details["createdAt"],
                details["gameMode"],
                details.get("mapName"),
                details.get("matchType"),
                details.get("duration")
            ))

            connection.execute("""
                INSERT OR IGNORE INTO player_matches
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                match_id,
                account_id,
                participant.get("kills", 0),
                participant.get("assists", 0),
                participant.get("damageDealt", 0),
                participant.get("DBNOs", 0),
                participant.get("revives", 0),
                participant.get("headshotKills", 0),
                participant.get("longestKill", 0),
                participant.get("timeSurvived", 0),
                participant.get("winPlace")
            ))

            try:
                store_bot_stats(
                    connection,
                    match_id,
                    payload
                )
            except (ValueError, TypeError, AttributeError, KeyError) as error:
                print(
                    f"WARNING: Bot classification unavailable "
                    f"for {match_id}: {error}"
                )

            try:
                store_team_assignment(
                    connection,
                    match_id,
                    account_id,
                    payload
                )
            except (
                ValueError,
                TypeError,
                AttributeError,
                KeyError
            ) as error:
                print(
                    f"WARNING: Team assignment unavailable "
                    f"for {match_id}: {error}"
                )

            if discovery_callback is not None:
                try:
                    discovery_callback(
                        payload,
                        account_id
                    )
                except Exception:
                    discovery_failures += 1
                    raise RuntimeError(
                        "Candidate discovery persistence failed"
                    ) from None

            connection.commit()
            added += 1

            print(
                f"Saved: {details['createdAt']} | "
                f"Kills: {participant.get('kills', 0)} | "
                f"Damage: {participant.get('damageDealt', 0):.2f}"
            )

        except Exception as error:
            connection.rollback()
            failed += 1
            print(f"Match failed: {match_id}: {error}")

    print(f"\nNew matches: {added}")
    print(f"Skipped matches: {skipped}")
    print(f"Failed matches: {failed}")

    if discovery_failures:
        print(
            f"Candidate discovery failures: "
            f"{discovery_failures}"
        )
        raise RuntimeError(
            "Candidate discovery did not complete successfully"
        )

    return failed


def create_discovery_callback(roster):

    from cache_encryption import (
        load_key,
        ENCRYPTED_CACHE_PATH
    )

    from cache_persistence import (
        open_cache,
        persist_cache
    )

    from member_discovery import discover_candidates

    from discovery_cache import observe_candidates

    key = load_key()

    known_accounts = {
        member["account_id"]
        for member in roster["members"]
    }

    cache = open_cache(
        ENCRYPTED_CACHE_PATH,
        key
    )

    def callback(payload, account_id):

        candidates = discover_candidates(
            payload,
            account_id,
            known_accounts
        )

        if not candidates:
            return

        try:

            observe_candidates(cache, candidates)
            cache.commit()

            persist_cache(
                cache,
                ENCRYPTED_CACHE_PATH,
                key
            )

        except Exception:

            cache.rollback()
            raise

    return cache, callback


def main():

    with ROSTER_PATH.open(encoding="utf-8") as file:
        roster = json.load(file)

    discovery_enabled = (
        os.environ.get("ENABLE_MATCH_DISCOVERY") == "1"
    )

    cache = None
    callback = None

    try:

        if discovery_enabled:

            cache, callback = create_discovery_callback(
                roster
            )

        print(
            "Match-based member discovery: "
            + ("enabled" if discovery_enabled else "disabled")
        )

        with closing(sqlite3.connect(DB_PATH)) as connection, connection:

            connection.execute("PRAGMA foreign_keys = ON")
            initialize_database(connection)

            failures = 0

            for member in roster["members"]:

                failures += collect_player(
                    connection,
                    member,
                    roster["clan_id"],
                    discovery_callback=callback
                )

            total = connection.execute(
                "SELECT COUNT(*) FROM player_matches"
            ).fetchone()[0]

            print(f"\nTotal stored player matches: {total}")
            print(f"Database: {DB_PATH}")

            if failures:
                raise SystemExit(1)

    finally:

        if cache is not None:
            cache.close()


if __name__ == "__main__":
    main()
