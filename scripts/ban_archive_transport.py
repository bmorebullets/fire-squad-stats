"""Private archive transport for a dedicated authenticated Git checkout."""
import hashlib
import json
import subprocess
from pathlib import Path
from ban_history_persistence import open_archive, validate_history_extension
from ban_history_encryption import MAX_VERSIONED_ARCHIVE_BYTES, inspect_archive_header

ARCHIVE = "archives/ban_history.enc"
STATE = "metadata/ban_history_state.json"

def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("Private archive Git operation failed: " + args[0])
    return result.stdout.strip()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def read_bounded(path, limit):
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Private archive file exceeds limit.")
    return data

def read_state(repo, key, version, *, allow_missing=False):
    repo = Path(repo).resolve()
    archive, state = repo / ARCHIVE, repo / STATE
    for path in (archive, state):
        if path.resolve() != path or path.is_symlink():
            raise ValueError("Private archive path alias rejected.")
    if not archive.exists() and not state.exists():
        if allow_missing is True:
            return None
        raise ValueError("Private archive missing.")
    if not archive.is_file() or not state.is_file():
        raise ValueError("Incomplete private archive state.")
    payload = read_bounded(archive, MAX_VERSIONED_ARCHIVE_BYTES)
    metadata = json.loads(read_bounded(state, 4096))
    if not isinstance(metadata, dict) or set(metadata) != {"schema", "generation", "key_version", "archive_sha256"}:
        raise ValueError("Invalid private archive metadata.")
    if (type(metadata["schema"]) is not int or metadata["schema"] != 1
        or type(metadata["generation"]) is not int or metadata["generation"] < 1
        or type(metadata["key_version"]) is not int or metadata["key_version"] != version
        or metadata["archive_sha256"] != digest(payload)
        or inspect_archive_header(payload) != (2, version)):
        raise ValueError("Private archive metadata mismatch.")
    with open_archive(archive, key, key_version=version):
        pass
    return metadata

def publish(repo, candidate, key, version, *, expected_commit, authorize_initialize=False):
    repo = Path(repo).resolve()
    candidate = Path(candidate).resolve()
    if candidate.is_relative_to(repo):
        raise ValueError("Candidate must be outside private checkout.")
    if git(repo, "status", "--porcelain", "-uall"):
        raise ValueError("Private checkout must be clean.")
    if git(repo, "rev-parse", "HEAD") != expected_commit:
        raise ValueError("Private checkout baseline mismatch.")
    git(repo, "fetch", "origin", "main")
    if git(repo, "rev-parse", "FETCH_HEAD") != expected_commit:
        raise ValueError("Private remote baseline mismatch.")
    previous = read_state(repo, key, version, allow_missing=authorize_initialize is True)
    if previous is None:
        if authorize_initialize is not True:
            raise PermissionError("Initialization not authorized.")
        if git(repo, "log", "--all", "--format=%H", "--", ARCHIVE, STATE):
            raise ValueError("Prior archive history exists.")
    payload = read_bounded(candidate, MAX_VERSIONED_ARCHIVE_BYTES)
    if inspect_archive_header(payload) != (2, version):
        raise ValueError("Candidate format mismatch.")
    with open_archive(candidate, key, key_version=version) as new:
        if previous is not None:
            with open_archive(repo / ARCHIVE, key, key_version=version) as old:
                validate_history_extension(old, new)
    metadata = {"schema": 1, "generation": 1 if previous is None else previous["generation"] + 1,
                "key_version": version, "archive_sha256": digest(payload)}
    for relative, data in ((ARCHIVE, payload), (STATE, (json.dumps(metadata, sort_keys=True)+"\n").encode())):
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if read_state(repo, key, version) != metadata:
        raise ValueError("Candidate readback failed.")
    git(repo, "add", "--", ARCHIVE, STATE)
    if set(git(repo, "diff", "--cached", "--name-only").splitlines()) != {ARCHIVE, STATE}:
        raise ValueError("Unexpected staged paths or unchanged archive.")
    git(repo, "commit", "-m", "Update encrypted ban history")
    commit = git(repo, "rev-parse", "HEAD")
    git(repo, "push", "origin", "HEAD:refs/heads/main")
    return commit, metadata
