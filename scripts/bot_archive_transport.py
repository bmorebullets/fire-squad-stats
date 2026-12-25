"""Publish only encrypted bot observations to a private Git checkout."""
import json
from pathlib import Path
from ban_archive_transport import git, digest, read_bounded, MAX_VERSIONED_ARCHIVE_BYTES
from bot_history import encode, decode, validate_extension
ARCHIVE = "archives/bot_history.enc"
STATE = "metadata/bot_history_state.json"


def baseline(repo):
    if git(repo, "status", "--porcelain", "-uall"):
        raise ValueError("Dirty private checkout.")
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "fetch", "origin", "main")
    if git(repo, "rev-parse", "FETCH_HEAD") != head:
        raise ValueError("Stale private checkout.")
    return head


def read_state(repo, key, *, allow_missing=False):
    repo = Path(repo).resolve()
    a, s = repo / ARCHIVE, repo / STATE
    for p in (a, s):
        if p.resolve() != p or p.is_symlink():
            raise ValueError("Archive alias rejected.")
    if not a.exists() and not s.exists():
        if allow_missing is True and not git(repo, "log", "--all", "--format=%H", "--", ARCHIVE, STATE):
            return None, {"schema": 1, "days": {}}
        raise ValueError("Missing bot archive.")
    payload = read_bounded(a, MAX_VERSIONED_ARCHIVE_BYTES)
    history = decode(payload, key)
    meta = json.loads(read_bounded(s, 4096))
    expected = {"schema": 1, "generation": len(history["days"]), "key_version": 1, "archive_sha256": digest(payload)}
    if meta != expected or not history["days"]:
        raise ValueError("Bot metadata mismatch.")
    return meta, history


def publish(repo, history, key, expected_commit, *, authorize_initialize=False):
    repo = Path(repo).resolve()
    if baseline(repo) != expected_commit:
        raise ValueError("Baseline changed.")
    meta, previous = read_state(repo, key, allow_missing=authorize_initialize)
    validate_extension(previous, history)
    if len(history["days"]) != len(previous["days"]) + 1:
        raise ValueError("Exactly one new observation required.")
    payload = encode(history, key)
    metadata = {"schema": 1, "generation": len(history["days"]), "key_version": 1, "archive_sha256": digest(payload)}
    for relative, data in ((ARCHIVE, payload), (STATE, (json.dumps(metadata, sort_keys=True)+"\n").encode())):
        p = repo / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    if read_state(repo, key) != (metadata, history):
        raise ValueError("Readback mismatch.")
    git(repo, "add", "--", ARCHIVE, STATE)
    if set(git(repo, "diff", "--cached", "--name-only").splitlines()) != {ARCHIVE, STATE}:
        raise ValueError("Unexpected staged files.")
    git(repo, "commit", "-m", "Update encrypted bot history")
    git(repo, "push", "origin", "HEAD:refs/heads/main")
    return metadata
