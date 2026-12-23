def calculate_advanced_stats(
    conn, account_id, start_sql, end_sql
):
    row = conn.execute("""
        SELECT
            COUNT(*) AS rounds,
            SUM(CASE WHEN pm.damage >= 200
                THEN 1 ELSE 0 END) AS damage_200,
            SUM(CASE WHEN pm.kills = 0
                THEN 1 ELSE 0 END) AS zero_kills,
            SUM(pm.kills) AS kills,
            SUM(pm.damage) AS damage,
            SUM(pm.assists + pm.revives) AS support,
            SUM(pm.knocks) AS knocks,
            AVG(pm.placement) AS avg_placement,
            SUM(CASE WHEN pm.placement BETWEEN 1 AND 10
                THEN 1 ELSE 0 END) AS top10,
            MAX(pm.kills + pm.assists + pm.damage / 100.0)
                AS peak_kad
        FROM player_matches pm
        JOIN matches m ON m.match_id = pm.match_id
        WHERE pm.account_id = ?
          AND m.created_at >= ?
          AND m.created_at < ?
          AND m.match_type = 'official'
          AND m.game_mode IN (
              'solo', 'duo', 'squad',
              'solo-fpp', 'duo-fpp', 'squad-fpp'
          )
    """, (
        account_id, start_sql, end_sql
    )).fetchone()

    (
        rounds, damage_200, zero_kills,
        kills, damage, support, knocks,
        avg_placement, top10, peak_kad
    ) = row

    def ratio(numerator, denominator, scale=1):
        if not denominator or numerator is None:
            return None
        return round(
            numerator / denominator * scale, 2
        )

    return {
        "combat_consistency_pct": ratio(
            damage_200, rounds, 100
        ),
        "zero_kill_pct": ratio(
            zero_kills, rounds, 100
        ),
        "kills_per_100_damage": ratio(
            kills, damage, 100
        ),
        "support_per_round": ratio(
            support, rounds
        ),
        "kills_to_knocks_ratio": ratio(
            kills, knocks
        ),
        "avg_placement": (
            round(avg_placement, 2)
            if avg_placement is not None else None
        ),
        "top10_pct": ratio(
            top10, rounds, 100
        ),
        "peak_match_kad": (
            round(peak_kad, 2)
            if peak_kad is not None else None
        )
    }
