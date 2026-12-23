from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")

MATCH_FILTER = """
    m.match_type = 'official'
    AND m.game_mode IN (
        'solo', 'duo', 'squad',
        'solo-fpp', 'duo-fpp', 'squad-fpp'
    )
"""


def utc_boundary(day):
    return datetime.combine(
        day, time.min, tzinfo=EASTERN
    ).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def calculate_historical_stats(
    conn, account_id, report_week, minimum_matches=20
):
    if report_week.weekday() != 0:
        raise ValueError("Report week must begin on Monday")

    if minimum_matches < 1:
        raise ValueError("Minimum matches must be positive")

    report_end = report_week + timedelta(days=7)
    rolling_start = report_end - timedelta(weeks=4)

    rows = conn.execute(f"""
        SELECT m.created_at,
               pm.kills,
               pm.assists,
               pm.damage,
               pm.placement
        FROM player_matches pm
        JOIN matches m
            ON m.match_id = pm.match_id
        WHERE {MATCH_FILTER}
          AND pm.account_id = ?
          AND m.created_at < ?
        ORDER BY m.created_at
    """, (
        account_id,
        utc_boundary(report_end)
    )).fetchall()

    weeks = {}
    rolling_rounds = 0
    rolling_points = 0.0
    rolling_weeks = set()
    peak_match_kad = None

    for created_at, kills, assists, damage, placement in rows:

        local_day = datetime.fromisoformat(
            created_at.replace("Z", "+00:00")
        ).astimezone(EASTERN).date()

        week = local_day - timedelta(
            days=local_day.weekday()
        )

        totals = weeks.setdefault(week, {
            "rounds": 0,
            "kills": 0,
            "assists": 0,
            "damage": 0.0,
            "wins": 0
        })

        totals["rounds"] += 1
        totals["kills"] += kills
        totals["assists"] += assists
        totals["damage"] += damage
        totals["wins"] += int(placement == 1)

        match_kad = kills + assists + damage / 100.0

        if peak_match_kad is None or match_kad > peak_match_kad:
            peak_match_kad = match_kad

        if rolling_start <= local_day < report_end:
            rolling_rounds += 1
            rolling_points += match_kad
            rolling_weeks.add(week)

    eligible = []

    for week, totals in sorted(weeks.items()):

        rounds = totals["rounds"]

        if rounds < minimum_matches:
            continue

        eligible.append({
            "week": week.isoformat(),
            "rounds": rounds,
            "kad": (
                totals["kills"] +
                totals["assists"] +
                totals["damage"] / 100.0
            ) / rounds,
            "adr": totals["damage"] / rounds,
            "kills": totals["kills"],
            "wins": totals["wins"],
            "win_pct": totals["wins"] / rounds * 100
        })

    result = {
        "rolling_4week_kad": (
            round(rolling_points / rolling_rounds, 2)
            if rolling_rounds else None
        ),
        "rolling_4week_rounds": rolling_rounds,
        "rolling_4week_recorded_weeks": len(rolling_weeks),
        "rolling_4week_start": rolling_start.isoformat(),
        "rolling_4week_end": (
            report_end - timedelta(days=1)
        ).isoformat(),
        "rolling_4week_coverage": (
            "provisional" if rolling_rounds else "no_data"
        ),
        "historical_recorded_weeks": len(weeks),
        "historical_eligible_weeks": len(eligible),
        "personal_best_match_kad": (
            round(peak_match_kad, 2)
            if peak_match_kad is not None else None
        ),
        "personal_record_scope": "recorded_history"
    }

    for metric in (
        "rounds", "kad", "adr",
        "kills", "wins", "win_pct"
    ):

        best = max(
            eligible,
            key=lambda row: row[metric],
            default=None
        )

        key = f"personal_best_weekly_{metric}"

        result[key] = (
            round(best[metric], 2)
            if best is not None else None
        )

        result[f"{key}_week"] = (
            best["week"] if best is not None else None
        )

    return result
