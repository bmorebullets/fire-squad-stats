import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PRIVATE_FIELDS = {
    "reference_bot_pct",
    "reference_strikes",
    "reference_ban_type",
    "bot_strikes",
    "bot_percent",
    "bot_pct",
    "strikes",
    "ban_type",
    "banned_days",
    "bot_multiplier",
    "strike_multiplier",
    "combined_multiplier",
    "penalty_pct",
    "last_bot_scan"
}

def check_json(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key.casefold() in PRIVATE_FIELDS:
                raise ValueError("Restricted JSON field detected.")
            check_json(child)
    elif isinstance(value, list):
        for child in value:
            check_json(child)

def validate_directory(directory):
    count = 0
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError("Publication alias rejected.")
        if not path.is_file():
            continue
        if path.suffix.lower() == ".json":
            check_json(json.loads(
                path.read_text(encoding="utf-8-sig")
            ))
            count += 1
        elif path.suffix.lower() == ".csv":
            with path.open(
                encoding="utf-8-sig", newline=""
            ) as handle:
                fields = next(csv.reader(handle), [])
                if not fields:
                    raise ValueError("Missing CSV header.")
                if any(
                    field.casefold() in PRIVATE_FIELDS
                    for field in fields
                ):
                    raise ValueError("Restricted CSV field detected.")
            count += 1
    return count

def main():
    count = validate_directory(ROOT / "reports")
    if not count:
        raise ValueError("No reports validated.")
    print(f"PASS: {count} public report files validated")

if __name__ == "__main__":
    main()
