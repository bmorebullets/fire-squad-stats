import json
from validate_publication import validate_directory
import re
import shutil
import csv
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "site"
REPORTS = ROOT / "reports"
DIST = ROOT / "dist"
STATUS_PATH = ROOT / "data" / "roster_status.json"

REQUIRED_FILES = (
    "index.html",
    "styles.css",
    "app.js"
)

def load_json(path):
    return json.loads(
        path.read_text(encoding="utf-8")
    )

print("FIRE SQUAD DASHBOARD BUILD")
print("=" * 60)

for filename in REQUIRED_FILES:
    if not (SOURCE / filename).is_file():
        raise SystemExit(
            f"Missing website source: {filename}"
        )

if not STATUS_PATH.is_file():
    raise SystemExit("Missing roster status file")

weekly_reports = sorted(
    REPORTS.glob("weekly_*.json"),
    reverse=True
)

if not weekly_reports:
    raise SystemExit("No weekly reports available")

weeks = []
files_to_copy = []

for report_path in weekly_reports:

    match = re.fullmatch(
        r"weekly_(\d{4}-\d{2}-\d{2})\.json",
        report_path.name
    )

    if not match:
        continue

    date = match.group(1)
    report = load_json(report_path)

    if report["period_start"] != date:
        raise SystemExit(
            f"Report date mismatch: {report_path.name}"
        )

    csv_path = REPORTS / f"weekly_{date}.csv"

    if not csv_path.is_file():
        raise SystemExit(
            f"Missing weekly CSV: {csv_path.name}"
        )

    with csv_path.open(
        newline="", encoding="utf-8"
    ) as file:
        rows = list(csv.DictReader(file))

    if len(rows) != len(report["players"]):
        raise SystemExit(
            f"Player count mismatch: {csv_path.name}"
        )

    entry = {
        "start": report["period_start"],
        "end": report["period_end"],
        "weekly_json": f"data/{report_path.name}",
        "weekly_csv": f"data/{csv_path.name}",
        "comparison_json": None,
        "comparison_csv": None
    }

    files_to_copy.extend([
        report_path,
        csv_path
    ])

    comparison_json = (
        REPORTS / f"comparison_{date}.json"
    )

    comparison_csv = (
        REPORTS / f"comparison_{date}.csv"
    )

    if comparison_json.exists() != comparison_csv.exists():
        raise SystemExit(
            f"Incomplete comparison files for {date}"
        )

    if comparison_json.is_file():

        comparison = load_json(comparison_json)

        if comparison["current_period"]["start"] != date:
            raise SystemExit(
                f"Comparison date mismatch: {date}"
            )

        with comparison_csv.open(
            newline="", encoding="utf-8"
        ) as file:
            comparison_rows = list(csv.DictReader(file))

        if len(comparison_rows) != len(comparison["players"]):
            raise SystemExit(
                f"Comparison player count mismatch: {date}"
            )

        entry["comparison_json"] = (
            f"data/{comparison_json.name}"
        )

        entry["comparison_csv"] = (
            f"data/{comparison_csv.name}"
        )

        files_to_copy.extend([
            comparison_json,
            comparison_csv
        ])

    weeks.append(entry)

    print(
        f"REPORT: {date} | "
        f"{len(report['players'])} players | "
        f"Comparison: "
        f"{'Yes' if entry['comparison_json'] else 'No'}"
    )

if not weeks:
    raise SystemExit("No valid weekly reports found")

status = load_json(STATUS_PATH)

collection = {
    key: status.get(key)
    for key in (
        "checked_at",
        "official_member_count",
        "clan_level",
        "active_members",
        "verified_members",
        "discovery_member_count",
        "warnings"
    )
}

manifest = {
    "site_name": "FIRE Squad Statistics",
    "generated_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "latest_week": weeks[0]["start"],
    "collection": collection,
    "weeks": weeks
}

validate_directory(REPORTS)

if DIST.is_symlink():
    raise SystemExit(
        "Deployment directory must not be a symbolic link"
    )

if DIST.exists():
    shutil.rmtree(DIST)

DIST.mkdir()
data_dir = DIST / "data"
data_dir.mkdir()

for filename in REQUIRED_FILES:
    shutil.copy2(
        SOURCE / filename,
        DIST / filename
    )

for path in files_to_copy:
    shutil.copy2(
        path,
        data_dir / path.name
    )

manifest_path = data_dir / "manifest.json"

manifest_path.write_text(
    json.dumps(manifest, indent=2) + "\n",
    encoding="utf-8"
)

(DIST / ".nojekyll").touch()

files = [
    path for path in DIST.rglob("*")
    if path.is_file()
]

total_size = sum(
    path.stat().st_size for path in files
)

print("\nBUILD SUMMARY")
print("=" * 60)
print(f"Weekly reports: {len(weeks)}")
print(f"Latest week: {manifest['latest_week']}")
print(f"Statistical files: {len(files_to_copy)}")
print(f"Deployment files: {len(files)}")
print(f"Deployment size: {total_size:,} bytes")
print(f"Output directory: {DIST}")
print("RESULT: BUILD PASSED")
