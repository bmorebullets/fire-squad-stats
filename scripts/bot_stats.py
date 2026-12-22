from datetime import datetime, timezone

HEAVY_THRESHOLD = 80


def initialize_bot_database(connection):

    connection.execute("""
        CREATE TABLE IF NOT EXISTS match_bot_stats (
            match_id TEXT PRIMARY KEY,
            bot_count INTEGER NOT NULL,
            human_count INTEGER NOT NULL,
            participant_count INTEGER NOT NULL,
            bot_percentage REAL NOT NULL,
            bot_heavy INTEGER NOT NULL,
            source TEXT NOT NULL,
            imported_at TEXT NOT NULL,

            FOREIGN KEY (match_id)
                REFERENCES matches(match_id),

            CHECK (bot_count >= 0),
            CHECK (human_count >= 0),
            CHECK (participant_count > 0),
            CHECK (
                participant_count =
                bot_count + human_count
            ),
            CHECK (
                bot_percentage >= 0
                AND bot_percentage <= 100
            ),
            CHECK (bot_heavy IN (0, 1))
        )
    """)

    connection.execute("""
        CREATE INDEX IF NOT EXISTS
            idx_match_bot_heavy
        ON match_bot_stats(bot_heavy)
    """)


def classify_participants(payload):

    participants = [
        item["attributes"]["stats"]
        for item in payload.get("included", [])
        if item["type"] == "participant"
    ]

    bots = sum(
        (p.get("playerId") or "").startswith("ai.")
        for p in participants
    )

    humans = sum(
        (p.get("playerId") or "").startswith("account.")
        for p in participants
    )

    total = len(participants)
    unknown = total - bots - humans

    if total == 0 or unknown:
        raise ValueError(
            f"Invalid participants: "
            f"total={total}, unknown={unknown}"
        )

    percentage = bots / total * 100

    return {
        "bots": bots,
        "humans": humans,
        "total": total,
        "percentage": percentage,
        "heavy": int(percentage > HEAVY_THRESHOLD)
    }


def store_bot_stats(connection, match_id, payload):

    exists = connection.execute("""
        SELECT 1 FROM match_bot_stats
        WHERE match_id = ?
    """, (match_id,)).fetchone()

    if exists:
        return False

    stats = classify_participants(payload)

    cursor = connection.execute("""
        INSERT INTO match_bot_stats (
            match_id,
            bot_count,
            human_count,
            participant_count,
            bot_percentage,
            bot_heavy,
            source,
            imported_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(match_id) DO NOTHING
    """, (
        match_id,
        stats["bots"],
        stats["humans"],
        stats["total"],
        stats["percentage"],
        stats["heavy"],
        "PUBG_API",
        datetime.now(timezone.utc).isoformat()
    ))

    return cursor.rowcount == 1
