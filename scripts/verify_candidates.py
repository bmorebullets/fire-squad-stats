
import time
import urllib.parse

from member_discovery import valid_account_id
from discovery_cache import BATCH_SIZE, MAX_DAILY_CANDIDATES


def verify_candidates(account_ids, clan_id, api_get,
                      sleep=time.sleep):

    ids = sorted(set(account_ids))

    if len(ids) > MAX_DAILY_CANDIDATES:
        raise ValueError("Candidate verification limit exceeded")

    if any(not valid_account_id(pid) for pid in ids):
        raise ValueError("Invalid candidate account ID")

    if not isinstance(clan_id, str) or not clan_id.startswith("clan."):
        raise ValueError("Invalid clan ID")

    evidence = {pid: [] for pid in ids}
    uncertain = set()
    confirmed = {}
    nonmembers = []
    unresolved = []
    warnings = []
    requests = 0

    for platform in ("xbox", "psn"):

        for start in range(0, len(ids), BATCH_SIZE):

            batch = ids[start:start + BATCH_SIZE]

            query = urllib.parse.urlencode({
                "filter[playerIds]": ",".join(batch)
            })

            try:
                requests += 1

                response = api_get(
                    f"/shards/{platform}/players?{query}"
                )

                records = response["data"]

                if not isinstance(records, list):
                    raise ValueError("Invalid player response")

                grouped = {pid: [] for pid in batch}

                for player in records:

                    if not isinstance(player, dict):
                        raise ValueError("Invalid player record")

                    pid = player.get("id")

                    if pid in grouped:
                        grouped[pid].append(player)

                for pid, matches in grouped.items():

                    if not matches:
                        continue

                    if len(matches) != 1:
                        uncertain.add(pid)
                        warnings.append(
                            f"Duplicate account response on {platform}"
                        )
                        continue

                    attrs = matches[0].get("attributes")

                    if not isinstance(attrs, dict):
                        uncertain.add(pid)
                        continue

                    if "clanId" not in attrs:
                        uncertain.add(pid)
                        continue

                    observed_clan = attrs["clanId"]
                    name = attrs.get("name")

                    if observed_clan is not None and not isinstance(
                        observed_clan, str
                    ):
                        uncertain.add(pid)
                        continue

                    if observed_clan == clan_id:

                        if not isinstance(name, str) or not name.strip():
                            uncertain.add(pid)
                            continue

                    evidence[pid].append({
                        "account_id": pid,
                        "name": name,
                        "platform": platform,
                        "clan_id": observed_clan
                    })

            except Exception as error:

                uncertain.update(batch)

                warnings.append(
                    f"{platform} candidate lookup failed: "
                    f"{type(error).__name__}"
                )

            finally:
                sleep(7)

    for pid in ids:

        records = evidence[pid]

        if pid in uncertain or not records:
            unresolved.append(pid)
            continue

        clan_values = {
            record["clan_id"]
            for record in records
        }

        if len(clan_values) != 1:

            unresolved.append(pid)

            warnings.append(
                "Conflicting cross-platform membership evidence"
            )

            continue

        if clan_id in clan_values:

            if len(records) != 1:
                unresolved.append(pid)
                warnings.append(
                    "Ambiguous account platform"
                )
                continue

            record = records[0]

            confirmed[pid] = {
                "account_id": pid,
                "name": record["name"],
                "platform": record["platform"]
            }

        else:
            nonmembers.append(pid)

    return {
        "confirmed": confirmed,
        "nonmembers": sorted(nonmembers),
        "unresolved": sorted(unresolved),
        "warnings": warnings,
        "requests": requests
    }
