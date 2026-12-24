"""Collect one daily observation into an authenticated private checkout."""
import argparse
import json
import tempfile
from pathlib import Path
from ban_history import (daily_collection_id, normalize_observed_at,
    validate_expected_members, store_ban_collection, record_failed_collection)
from ban_history_encryption import load_key
from ban_history_persistence import open_archive, persist_archive
from ban_archive_transport import ARCHIVE, git, read_state, publish
from pubgclans_api import PUBGClansClient


def collect(repo, roster_path, key, *, authorize_initialize=False,
            client_factory=PUBGClansClient, observed_at=None):
    repo = Path(repo).resolve()
    roster = json.loads(Path(roster_path).read_text(encoding="utf-8"))
    if roster["clan_id"] != "clan.5b3757a892874ac9aa2a4183a2fbce7a":
        raise ValueError("Unexpected clan identity.")
    members = roster["members"]
    expected = validate_expected_members({m["account_id"]: m for m in members})
    if len(expected) != len(members):
        raise ValueError("Duplicate roster identity.")
    observed = normalize_observed_at(observed_at)
    collection_id = daily_collection_id(observed)
    if git(repo, "status", "--porcelain", "-uall"):
        raise ValueError("Private checkout must be clean.")
    baseline = git(repo, "rev-parse", "HEAD")
    git(repo, "fetch", "origin", "main")
    if git(repo, "rev-parse", "FETCH_HEAD") != baseline:
        raise ValueError("Private checkout is stale.")
    state = read_state(repo, key, 1, allow_missing=authorize_initialize is True)
    with tempfile.TemporaryDirectory(prefix="fire-ban-collection-") as tmp:
        candidate = Path(tmp) / "candidate.enc"
        if state is not None:
            candidate.write_bytes((repo / ARCHIVE).read_bytes())
        with open_archive(candidate, key, allow_create=state is None) as conn:
            if conn.execute("SELECT 1 FROM ban_collection_runs WHERE collection_id=?", (collection_id,)).fetchone():
                return "duplicate"
            conn.executemany("INSERT OR IGNORE INTO players(account_id) VALUES (?)", [(a,) for a in expected])
            conn.commit()
            try:
                result = client_factory().get_ban_history(list(expected))
            except Exception:
                record_failed_collection(conn, expected, observed_at=observed)
                status = "failed"
            else:
                store_ban_collection(conn, expected, result, observed_at=observed)
                status = "complete" if result["complete"] else "partial"
            conn.commit()
            persist_archive(conn, candidate, key, allow_create=state is None)
        publish(repo, candidate, key, 1, expected_commit=baseline,
                authorize_initialize=authorize_initialize)
    return status


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-checkout", required=True)
    parser.add_argument("--roster", default="data/roster.json")
    parser.add_argument("--authorize-initialize", action="store_true")
    args = parser.parse_args()
    try:
        status = collect(args.private_checkout, args.roster, load_key(),
                         authorize_initialize=args.authorize_initialize)
    except Exception:
        raise SystemExit("Ban collection aborted; inspect private archive state before retrying.") from None
    print("Ban collection status:", status)
    return 1 if status in ("failed", "partial") else 0

if __name__ == "__main__":
    raise SystemExit(main())
