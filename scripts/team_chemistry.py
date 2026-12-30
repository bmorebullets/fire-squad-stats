import sqlite3
import hashlib
import subprocess
import math
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from collections import defaultdict
from itertools import combinations
from contextlib import closing

import json
from datetime import date

MINIMUM = {2:2,3:2,4:2}

def rank_team_combinations(combinations):
    """Activity and win-rate ranks; legacy KAD rank is retained for compatibility."""
    import math
    def known_rate(row):
        value=row.get("win_rate")
        return isinstance(value,(float,int)) and not isinstance(value,bool) and math.isfinite(value) and 0 <= value <= 100
    def member_key(row):
        return tuple(m["account_id"] for m in row["members"])
    for row in combinations:
        row["activity_rank"]=None
        row["win_rate_rank"]=None
    eligible=[row for row in combinations if row.get("eligible") and row["rounds"]>=2]
    activity=sorted(eligible,key=lambda row:(-row["rounds"],-row["win_rate"] if known_rate(row) else float("inf"),member_key(row)))
    wins=sorted((row for row in eligible if known_rate(row)),key=lambda row:(-row["win_rate"],-row["rounds"],member_key(row)))
    for rank,row in enumerate(activity,1):
        row["activity_rank"]=rank
    for rank,row in enumerate(wins,1):
        row["win_rate_rank"]=rank


def require(condition,message):
    if not condition: raise ValueError(message)

def calculate(database, start, roster_account_ids=None):
    database=Path(database)
    require(type(start) is date and start.weekday()==0, "Expected Monday date.")
    eastern = ZoneInfo("America/New_York")
    end = start + timedelta(days=7)

    start_utc = datetime.combine(
        start, datetime.min.time(), eastern
    ).astimezone(timezone.utc)

    end_utc = datetime.combine(
        end, datetime.min.time(), eastern
    ).astimezone(timezone.utc)

    clan_id = "clan.5b3757a892874ac9aa2a4183a2fbce7a"

    if roster_account_ids is None:
        scope_sql = "AND p.clan_id = ? AND p.platform IN ('xbox', 'psn')"
        scope_params = (clan_id,)
    else:
        ids = sorted(set(roster_account_ids))
        if ids:
            placeholders = ",".join("?" for _ in ids)
            scope_sql = f"AND pm.account_id IN ({placeholders})"
            scope_params = tuple(ids)
        else:
            scope_sql = "AND 1 = 0"
            scope_params = ()

    with closing(sqlite3.connect(
        database.resolve().as_uri() + "?mode=ro",
        uri=True
    )) as conn:

        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")

        rows = conn.execute(f"""
            SELECT
                pm.match_id,
                pm.account_id,
                p.name,
                pm.kills,
                pm.assists,
                pm.damage,
                pm.placement,
                t.roster_id,
                t.team_size,
                b.bot_percentage
            FROM player_matches pm
            JOIN players p
                ON p.account_id = pm.account_id
            JOIN matches m
                ON m.match_id = pm.match_id
            LEFT JOIN match_team_assignments t
                ON t.match_id = pm.match_id
                AND t.account_id = pm.account_id
            LEFT JOIN match_bot_stats b
                ON b.match_id = pm.match_id
            WHERE julianday(m.created_at) >= julianday(?)
              AND julianday(m.created_at) < julianday(?)
              {scope_sql}
              AND m.match_type = 'official'
              AND m.game_mode IN (
                  'solo', 'solo-fpp',
                  'duo', 'duo-fpp',
                  'squad', 'squad-fpp'
              )
            ORDER BY pm.match_id, pm.account_id
        """, (
            start_utc.isoformat(),
            end_utc.isoformat(),
            *scope_params
        )).fetchall()



    teams = defaultdict(list)
    individuals = defaultdict(list)
    names = {}

    for row in rows:

        require(
            bool(row["roster_id"]),
            "Missing verified team assignment."
        )

        require(
            row["bot_percentage"] is not None
            and 0 <= row["bot_percentage"] <= 100,
            "Missing or invalid bot statistics."
        )

        require(
            type(row["placement"]) is int
            and row["placement"] >= 1,
            "Invalid placement."
        )

        for field in ("kills", "assists", "damage"):
            value = row[field]
            require(
                type(value) in (int, float)
                and math.isfinite(value)
                and value >= 0,
                "Invalid combat statistic."
            )

        names[row["account_id"]] = row["name"]

        teams[
            (row["match_id"], row["roster_id"])
        ].append(row)

        individuals[row["account_id"]].append(row)

    def win_status(placements):

        if not placements:
            return None

        if any(
            type(p) is not int or p < 1
            for p in placements
        ):
            return None

        states = {p == 1 for p in placements}

        if len(states) != 1:
            return None

        return states.pop()

    groups = defaultdict(list)
    exact_sizes = defaultdict(list)
    teammates = {}
    clan_wins = set()
    unresolved_matches = set()
    placement_conflicts = 0
    win_conflicts = 0

    def combat(row):
        return (
            row["kills"]
            + row["assists"]
            + row["damage"] / 100
        )

    def summarize(events):

        rounds = len(events)

        player_rounds = sum(
            len(members) for members, won in events
        )

        unresolved = sum(
            won is None for members, won in events
        )

        known_wins = sum(
            won is True for members, won in events
        )

        return {
            "rounds": rounds,
            "player_rounds": player_rounds,
            "wins": known_wins if not unresolved else None,
            "unresolved": unresolved,
            "win_rate": (
                100 * known_wins / rounds
                if not unresolved else None
            ),
            "kills": sum(
                r["kills"]
                for members, won in events
                for r in members
            ),
            "assists": sum(
                r["assists"]
                for members, won in events
                for r in members
            ),
            "damage": sum(
                r["damage"]
                for members, won in events
                for r in members
            ),
            "kad": sum(
                combat(r)
                for members, won in events
                for r in members
            ) / player_rounds,
            "official_bot_exposure_pct": sum(
                members[0]["bot_percentage"]
                for members, won in events
            ) / rounds
        }

    for (match_id, roster_id), members in teams.items():

        sizes = {r["team_size"] for r in members}

        require(
            len(sizes) == 1,
            "Inconsistent team size."
        )

        require(
            len(members) <= members[0]["team_size"] <= 4,
            "Invalid clan team size."
        )

        placements = [r["placement"] for r in members]

        if len(set(placements)) > 1:
            placement_conflicts += 1

        won = win_status(placements)

        if won is None:
            win_conflicts += 1
            unresolved_matches.add(match_id)

        if won is True:
            clan_wins.add(match_id)

        exact_sizes[len(members)].append(
            (members, won)
        )

        accounts = {
            r["account_id"] for r in members
        }

        for row in members:
            teammates[
                (match_id, row["account_id"])
            ] = accounts - {row["account_id"]}

        for size in range(2, len(members) + 1):

            for group in combinations(members, size):

                key = tuple(sorted(
                    r["account_id"] for r in group
                ))

                groups[key].append((group, won))


    result = {"schema_version": 1, "period_start": start.isoformat(), "period_end": (end-timedelta(days=1)).isoformat(), "membership_basis": "Current verified roster", "active_members": len(individuals), "unique_matches": len({r["match_id"] for r in rows}), "player_rounds": len(rows), "verified_clan_teams": len(teams), "confirmed_unique_clan_wins": len(clan_wins), "unresolved_matches": len(unresolved_matches), "placement_discrepancies": placement_conflicts, "win_status_conflicts": win_conflicts, "composition": [], "rankings": {}, "comparisons": [], "comparison_coverage": []}
    require(sum(len(m) for events in exact_sizes.values() for m,w in events)==len(rows), "Player-round reconciliation failed.")
    for size, events in sorted(exact_sizes.items()):
        result["composition"].append({"clan_members": size, **summarize(events)})
    for size in (2,3,4):
        records = [(key,summarize(events)) for key,events in groups.items() if len(key)==size]
        records.sort(key=lambda item:(-item[1]["kad"],-item[1]["rounds"],item[0]))
        rank=0
        output=[]
        for key,stats in records:
            eligible=stats["rounds"]>=MINIMUM[size]
            rank+=int(eligible)
            output.append({"members":[{"account_id":a,"name":names[a]} for a in key],"eligible":eligible,"rank":rank if eligible else None,**stats})
        rank_team_combinations(output)
        result["rankings"][str(size)]={"minimum_rounds":MINIMUM[size],"eligible_count":rank,"combinations":output}
    for account in sorted(individuals):
        for partner in sorted(names):
            if partner==account: continue
            together=[]; apart=[]
            for row in individuals[account]:
                event=([row],win_status([row["placement"]]))
                (together if partner in teammates[(row["match_id"],account)] else apart).append(event)
            if not together or not apart: continue
            a,b=summarize(together),summarize(apart)
            result["comparisons"].append({"account_id":account,"name":names[account],"partner_id":partner,"partner_name":names[partner],"with":a,"without":b,"kad_delta":a["kad"]-b["kad"],"win_rate_delta_pp":a["win_rate"]-b["win_rate"]})
    for account in sorted(individuals):
        count = sum(c["account_id"] == account for c in result["comparisons"])
        result["comparison_coverage"].append({"account_id": account, "name": names[account], "rounds": len(individuals[account]), "comparable_partners": count, "status": "available" if count else "insufficient_with_without_data"})
    return result
