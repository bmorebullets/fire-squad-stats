import math

SCORING_VERSION = "1.0"
MIN_MATCHES = 20

STRIKE_MULTIPLIERS = {
    0: 1.00,
    1: 0.90,
    2: 0.70,
    3: 0.10
}


def bot_multiplier(percentage):

    if percentage is None:
        return None

    percentage = float(percentage)

    if not math.isfinite(percentage):
        raise ValueError("Invalid bot percentage")

    if not 0 <= percentage <= 100:
        raise ValueError("Bot percentage outside valid range")

    if percentage <= 12:
        return 1.00

    if percentage <= 20:
        return 0.75

    if percentage <= 40:
        return 0.50

    if percentage <= 60:
        return 0.25

    return 0.10


def strike_multiplier(strikes):

    if strikes is None:
        return None

    strikes = float(strikes)

    if (
        not math.isfinite(strikes)
        or strikes < 0
        or not strikes.is_integer()
    ):
        raise ValueError("Invalid strike count")

    return STRIKE_MULTIPLIERS[
        min(int(strikes), 3)
    ]


def calculate_adjusted_kad(
    raw_kad,
    rounds,
    reference_bot_pct,
    reference_strikes
):

    result = {
        "scoring_version": SCORING_VERSION,
        "raw_kad": raw_kad,
        "rounds": rounds,
        "reference_bot_pct": reference_bot_pct,
        "reference_strikes": reference_strikes,
        "bot_multiplier": None,
        "strike_multiplier": None,
        "combined_multiplier": None,
        "penalty_pct": None,
        "adjusted_kad": None,
        "adjusted_eligible": False,
        "adjustment_status": None
    }

    if rounds < MIN_MATCHES:
        result["adjustment_status"] = "insufficient_matches"
        return result

    if (
        raw_kad is None
        or reference_bot_pct is None
        or reference_strikes is None
    ):
        result["adjustment_status"] = "missing_reference_data"
        return result

    raw_kad = float(raw_kad)

    if not math.isfinite(raw_kad) or raw_kad < 0:
        raise ValueError("Invalid raw KAD")

    b = bot_multiplier(reference_bot_pct)
    s = strike_multiplier(reference_strikes)

    combined = b * s

    result.update({
        "bot_multiplier": b,
        "strike_multiplier": s,
        "combined_multiplier": round(combined, 6),
        "penalty_pct": round((1 - combined) * 100, 2),
        "adjusted_kad": round(raw_kad * combined, 8),
        "adjusted_eligible": True,
        "adjustment_status": "calculated"
    })

    return result


def rank_players(players):

    eligible = [
        p for p in players
        if p["adjusted_eligible"]
    ]

    eligible.sort(
        key=lambda p: (
            -p["adjusted_kad"],
            -p["raw_kad"],
            -p["rounds"],
            p["name"].casefold(),
            p["account_id"]
        )
    )

    for player in players:
        player["adjusted_rank"] = None

    for rank, player in enumerate(eligible, 1):
        player["adjusted_rank"] = rank

    return eligible
