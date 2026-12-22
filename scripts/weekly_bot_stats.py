
import json
import math
from datetime import datetime
from pathlib import Path

from adjusted_rankings import (
    calculate_adjusted_kad,
    rank_players,
    SCORING_VERSION
)

ROOT = Path(__file__).resolve().parents[1]
REFERENCE_DIR = ROOT / "data" / "bot_reference"


def load_reference(period_start, period_end):

    path = REFERENCE_DIR / f"{period_start}.json"

    if not path.exists():
        return None

    try:
        snapshot = json.loads(
            path.read_text(encoding="utf-8")
        )

        if (
            snapshot["period_start"] != period_start
            or snapshot["period_end"] != period_end
        ):
            raise ValueError("Reference period mismatch")

        if snapshot["source"] != "PUBGClans.net":
            raise ValueError("Unexpected reference source")

        if snapshot["game_mode"] != "squad":
            raise ValueError("Unexpected reference game mode")

        if snapshot["mode"] != "unranked":
            raise ValueError("Unexpected reference mode")

        if snapshot["status"] != "provisional":
            raise ValueError("Unexpected reference status")

        observed = datetime.fromisoformat(
            snapshot["observed_at"]
        )

        if observed.tzinfo is None:
            raise ValueError("Missing reference timezone")

        if observed.date().isoformat() < period_end:
            raise ValueError("Stale reference timestamp")

        if not isinstance(snapshot["players"], dict):
            raise ValueError("Invalid reference player data")

        valid_players = {}

        for account_id, ref in snapshot["players"].items():

            try:
                pct = ref["bot_pct"]
                strikes = ref["strikes"]

                if (
                    isinstance(pct, bool)
                    or not isinstance(pct, (int, float))
                    or not math.isfinite(pct)
                    or not 0 <= pct <= 100
                ):
                    raise ValueError("Invalid bot percentage")

                if (
                    isinstance(strikes, bool)
                    or not isinstance(strikes, int)
                    or strikes < 0
                ):
                    raise ValueError("Invalid strike count")

                valid_players[account_id] = ref

            except (ValueError, TypeError, KeyError) as error:
                print(
                    f"WARNING: Invalid reference for "
                    f"{account_id}: {error}"
                )

        snapshot["players"] = valid_players

        return snapshot

    except (
        OSError, ValueError, TypeError,
        KeyError, AttributeError
    ) as error:

        print(
            f"WARNING: Reference snapshot rejected: {error}"
        )

        return None


def add_bot_statistics(
    connection,
    players,
    period_start,
    period_end,
    start_sql,
    end_sql
):

    snapshot = load_reference(
        period_start,
        period_end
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
            "reference_observed_at": (
                snapshot["observed_at"] if snapshot else None
            ),
            "reference_game_mode": (
                snapshot["game_mode"] if snapshot else None
            ),
            "reference_ban_type": ref.get("ban_type"),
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
            "reference_bot_pct": player["reference_bot_pct"],
            "reference_strikes": player["reference_strikes"],
            "penalty_pct": player["penalty_pct"],
            "status": "provisional"
        }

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
            "Reference snapshot is not a verified "
            "end-of-week measurement.",
            "Reference scope is unranked squad; weekly "
            "performance includes all supported unranked modes."
        ] if snapshot else [
            "No reference snapshot for this reporting week. "
            "Adjusted awards are unavailable."
        ]
    }
