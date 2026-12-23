from pathlib import Path
import subprocess

from cache_encryption import ENCRYPTED_CACHE_PATH
from cache_persistence import persist_cache

ROOT = Path(__file__).resolve().parents[1]
CACHE_FILE = "data/discovery_cache.enc"


def git(*args):
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Git operation failed: {args[0]}"
        )

    return result.stdout.strip()


def persist_remote_reservation(connection, key):
    if git("branch", "--show-current") != "main":
        raise RuntimeError("Expected main branch")

    git("fetch", "origin", "main")

    if git("rev-parse", "HEAD") != git(
        "rev-parse", "origin/main"
    ):
        raise RuntimeError("Remote synchronization required")

    if git("diff", "--cached", "--name-only"):
        raise RuntimeError("Unexpected staged changes")

    git("ls-files", "--error-unmatch", CACHE_FILE)

    persist_cache(
        connection,
        ENCRYPTED_CACHE_PATH,
        key,
    )

    git("add", "--", CACHE_FILE)

    if git("diff", "--cached", "--name-only") != CACHE_FILE:
        raise RuntimeError("Unexpected reservation commit contents")

    git(
        "commit",
        "-m",
        "Persist encrypted discovery reservations",
    )

    git("push", "origin", "HEAD:refs/heads/main")

    git("fetch", "origin", "main")

    if git("rev-parse", "HEAD") != git(
        "rev-parse", "origin/main"
    ):
        raise RuntimeError("Remote persistence not confirmed")

    print("Encrypted reservation persistence confirmed")
