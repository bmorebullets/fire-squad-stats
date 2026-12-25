"""Authenticated, append-only daily bot observations; no plaintext persistence."""
import json
import hmac
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from pubgclans_api import PUBGClansClient
from ban_history import validate_expected_members
from ban_history_encryption import encrypt_versioned_bytes, decrypt_versioned_bytes, validate_key


def archive_key(master):
    validate_key(master)
    return hmac.digest(master, b"FIRE-bot-history-key-v1", "sha256")


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Invalid observation timestamp.")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt > datetime.now(timezone.utc):
        raise ValueError("Invalid observation timestamp.")
    return dt.astimezone(timezone.utc)


def day(value):
    return timestamp(value).astimezone(ZoneInfo("America/New_York")).date().isoformat()


def scan_status(record, as_of):
    cutoff = timestamp(as_of)
    if record is None:
        return "missing"
    scan = record["last_bot_scan"]
    if scan is None:
        return "never_scanned"
    age = cutoff - timestamp(scan)
    if age < timedelta(0):
        return "future_scan"
    return "stale" if age > timedelta(days=7) else "fresh"


def observation(members, result, observed_at):
    validate_expected_members(members)
    observed_at = timestamp(observed_at).isoformat()
    roster = {k: {f: v[f] for f in ("account_id", "name", "platform")} for k,v in members.items()}
    records = {}
    if result is not None:
        players = result["players"]
        if not isinstance(players, dict):
            raise ValueError("Invalid bot records.")
        for account, raw in players.items():
            record = PUBGClansClient._validate_bot_record(raw)
            if account not in roster or record["player_id"] != account:
                raise ValueError("Unexpected account.")
            member = roster[account]
            if record["platform"] != member["platform"] or record["player_name"].casefold() != member["name"].casefold():
                raise ValueError("Roster identity mismatch.")
            if scan_status(record, observed_at) == "future_scan":
                raise ValueError("Scan after observation.")
            records[account] = record
    status = "failed" if result is None else ("complete" if len(records) == len(roster) else "partial")
    return {"observed_at": observed_at, "members": roster, "players": records, "status": status}


def validate(history):
    if not isinstance(history, dict) or set(history) != {"schema", "days"} or type(history["schema"]) is not int or history["schema"] != 1 or not isinstance(history["days"], dict):
        raise ValueError("Invalid bot archive schema.")
    for date, entry in history["days"].items():
        if date != day(entry["observed_at"]):
            raise ValueError("Observation date mismatch.")
        result = None if entry["status"] == "failed" else {"players": entry["players"]}
        if observation(entry["members"], result, entry["observed_at"]) != entry:
            raise ValueError("Invalid stored observation.")
    return history


def append(history, entry):
    validate(history)
    date = day(entry["observed_at"])
    if date in history["days"] or (history["days"] and date <= max(history["days"])):
        raise ValueError("Duplicate or out-of-order observation.")
    return validate({"schema": 1, "days": {**history["days"], date: entry}})


def validate_extension(previous, candidate):
    validate(previous)
    validate(candidate)
    old, new = previous["days"], candidate["days"]
    if any(new.get(k) != v for k,v in old.items()):
        raise ValueError("Historical observation changed.")
    if old and any(k <= max(old) for k in new.keys() - old.keys()):
        raise ValueError("Historical insertion rejected.")


def encode(history, master, version=1):
    validate(history)
    plain = json.dumps(history, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return encrypt_versioned_bytes(plain, archive_key(master), version)


def decode(payload, master, version=1):
    plain = decrypt_versioned_bytes(payload, archive_key(master), version)
    return validate(json.loads(plain))
