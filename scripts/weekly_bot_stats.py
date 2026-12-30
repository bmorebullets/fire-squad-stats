import os
from datetime import date, datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo
from bot_history import timestamp, scan_status
from bot_archive_transport import read_state
from ban_history_encryption import load_key
from pathlib import Path

from adjusted_rankings import (
    calculate_adjusted_kad,
    rank_players,
    SCORING_VERSION
)

ROOT = Path(__file__).resolve().parents[1]


def load_reference(period_start, period_end):
    start = date.fromisoformat(period_start)
    end = date.fromisoformat(period_end)
    if start.weekday() != 0 or end != start + timedelta(days=6):
        raise ValueError("Invalid reporting period")
    cutoff = datetime.combine(end + timedelta(days=1), time.min, ZoneInfo("America/New_York")).astimezone(timezone.utc)
    checkout = os.environ.get("FIRE_BOT_PRIVATE_CHECKOUT")
    if not checkout:
        return None
    _, history = read_state(Path(checkout), load_key())
    return select_reference(history, cutoff)


def select_reference(history, cutoff):
    if cutoff.tzinfo is None or cutoff > datetime.now(timezone.utc):
        raise ValueError("Invalid reporting cutoff")
    entries = [e for e in history["days"].values() if timestamp(e["observed_at"]) < cutoff]
    if not entries:
        return None
    entries.sort(
        key=lambda e: timestamp(e["observed_at"]),
        reverse=True
    )

    players = {}
    seen = set()

    for entry in entries:
        for account, record in entry["players"].items():

            if account in seen:
                continue

            seen.add(account)

            if scan_status(record, cutoff.isoformat()) != "fresh":
                continue

            players[account] = {
                "bot_pct": record["bot_percent"],
                "strikes": record["bot_strikes"],
                "platform": record["platform"],
                "observed_at": entry["observed_at"]
            }

    return {
        "players": players,
        "source": "PUBGClans.net",
        "observed_at": entries[0]["observed_at"],
        "game_mode": "squad",
        "status": "provisional"
    }


def add_bot_statistics(
    connection,
    players,
    period_start,
    period_end,
    start_sql,
    end_sql,
    *,
    allow_reference_unavailable=False
):

    reference_error = False

    try:
        snapshot = load_reference(period_start, period_end)
    except Exception:
        if not allow_reference_unavailable:
            raise

        snapshot = None
        reference_error = True
        print(
            "WARNING: Reference archive unavailable or invalid. "
            "Continuing official PUBG reporting."
        )

    reference = (
        snapshot["players"] if snapshot else {}
    )

    has_bot_table = connection.execute("""
        SELECT 1 FROM sqlite_master
        WHERE type = 'table'
          AND name = 'match_bot_stats'
    """).fetchone()

    for player in players:

        account_id = player["account_id"]

        covered = 0
        average = None
        heavy = None
        weighted = None

        if has_bot_table:

            row = connection.execute("""
                SELECT
                    COUNT(b.match_id),
                    AVG(b.bot_percentage),
                    SUM(b.bot_heavy),
                    SUM(b.bot_count),
                    SUM(b.participant_count)
                FROM player_matches pm
                JOIN matches m
                    ON pm.match_id = m.match_id
                LEFT JOIN match_bot_stats b
                    ON pm.match_id = b.match_id
                WHERE pm.account_id = ?
                  AND m.created_at >= ?
                  AND m.created_at < ?
                  AND m.match_type = 'official'
                  AND m.game_mode IN (
                      'solo', 'duo', 'squad',
                      'solo-fpp', 'duo-fpp', 'squad-fpp'
                  )
            """, (
                account_id,
                start_sql,
                end_sql
            )).fetchone()

            covered, average, heavy, bots, total = row

            if total:
                weighted = bots / total * 100

        rounds = player["rounds"]

        coverage = (
            covered / rounds * 100
            if rounds else None
        )

        ref = reference.get(account_id, {})

        if ref.get("platform") != player.get("platform"):
            ref = {}

        score = calculate_adjusted_kad(
            player["_raw_kad"],
            rounds,
            ref.get("bot_pct"),
            ref.get("strikes")
        )

        player.update(score)

        player.update({
            "official_bot_source": "PUBG API",
            "official_weekly_bot_pct": (
                round(average, 2)
                if average is not None else None
            ),
            "official_weekly_weighted_bot_pct": (
                round(weighted, 2)
                if weighted is not None else None
            ),
            "official_weekly_bot_heavy_matches": heavy,
            "official_weekly_bot_covered_matches": covered,
            "official_weekly_bot_coverage_pct": (
                round(coverage, 2)
                if coverage is not None else None
            ),
            "reference_source": (
                snapshot["source"] if snapshot else None
            ),
            "reference_observed_at": ref.get("observed_at"),
            "reference_game_mode": (
                snapshot["game_mode"] if snapshot else None
            ),
            "reference_status": (
                snapshot["status"] if ref else "missing"
            )
        })

    ranked = rank_players(players)

    raw_eligible = sum(
        p["eligible"] for p in players
    )

    complete_reference = (
        len(ranked) == raw_eligible
        and raw_eligible > 0
    )

    def award(player):

        return {
            "name": player["name"],
            "account_id": player["account_id"],
            "rounds": player["rounds"],
            "raw_kad": player["raw_kad"],
            "adjusted_kad": player["adjusted_kad"],
            "adjusted_rank": player["adjusted_rank"],
            "status": "provisional"
        }

    for player in players:
        for field in ("reference_bot_pct", "reference_strikes", "reference_ban_type", "bot_multiplier", "strike_multiplier", "combined_multiplier", "penalty_pct"):
            player.pop(field, None)

    return {
        "scoring_version": SCORING_VERSION,
        "status": (
            "provisional" if complete_reference
            else "incomplete_reference" if snapshot
            else "missing_reference"
        ),
        "reference_source": (
            snapshot["source"] if snapshot else None
        ),
        "reference_observed_at": (
            snapshot["observed_at"] if snapshot else None
        ),
        "reference_game_mode": (
            snapshot["game_mode"] if snapshot else None
        ),
        "eligible_players": len(ranked),
        "raw_eligible_players": raw_eligible,
        "highest_adjusted_kad": (
            award(ranked[0])
            if ranked and complete_reference else None
        ),
        "extinguisher": (
            award(ranked[-1])
            if len(ranked) >= 2 and complete_reference
            else None
        ),
        "warnings": [
            "Reference bot percentages and strikes are "
            "third-party classifications, not official PUBG bans.",
            "Reference is a rolling provider measurement, not a verified "
            "end-of-week measurement.",
            "Each player uses their latest eligible observation "
            "recorded before the reporting cutoff.",
            "Reference scope is unranked squad; weekly "
            "performance includes all supported unranked modes."
        ] if snapshot else [
            (
                "Reference archive unavailable or failed validation. "
                "Official PUBG statistics remain available."
                if reference_error else
                "No reference snapshot for this reporting week."
            ),
            "Adjusted awards are unavailable."
        ]
    }
