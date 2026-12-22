import argparse
import json
import os
import ssl
import smtplib
from pathlib import Path
from datetime import date, timedelta
from email.message import EmailMessage
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser()
parser.add_argument("--week-start", required=True)
parser.add_argument("--dry-run", action="store_true")
args = parser.parse_args()

week = date.fromisoformat(args.week_start)

if week.weekday() != 0:
    raise SystemExit("Reporting week must start on Monday.")

week_end = week + timedelta(days=6)

report_path = ROOT / "reports" / f"weekly_{week}.json"
graphics_path = ROOT / "graphics" / str(week)

report = json.loads(
    report_path.read_text(encoding="utf-8")
)

if report["period_start"] != str(week):
    raise SystemExit("Report start date mismatch.")

if report["period_end"] != str(week_end):
    raise SystemExit("Report end date mismatch.")

expected = [
    "FIRE_Top5_Rounds.png",
    "FIRE_Top5_Wins.png",
    "FIRE_Top5_WinRate.png",
    "FIRE_Top5_Kills.png",
    "FIRE_Top5_Assists.png",
    "FIRE_Top5_ADR.png",
    "FIRE_Top5_KAD.png",
    "FIRE_Top5_AdjustedKAD.png",
    "FIRE_MVP.png",
    "FIRE_Extinguisher.png"
]

attachments = []

print("FIRE SQUAD EMAIL VALIDATION")
print("=" * 60)

for filename in expected:

    path = graphics_path / filename

    if not path.is_file():
        raise SystemExit(f"Missing attachment: {filename}")

    with Image.open(path) as image:

        if image.format != "PNG":
            raise SystemExit(f"Invalid format: {filename}")

        if image.size != (1080, 1350):
            raise SystemExit(f"Invalid dimensions: {filename}")

        image.verify()

    content = path.read_bytes()
    attachments.append((filename, content))

    print(f"VALID: {filename} ({len(content):,} bytes)")

total_bytes = sum(len(content) for _, content in attachments)

if total_bytes > 15 * 1024 * 1024:
    raise SystemExit("Attachment size exceeds safety limit.")

period = (
    f"{week:%B} {week.day} - "
    f"{week_end:%B} {week_end.day}, {week_end.year}"
)

subject = f"FIRE Squad Weekly Stats and Awards | {period}"

summary = report["summary"]

adjusted = report.get("adjusted_rankings") or {}

def describe_award(award):
    if not award:
        return "Unavailable - complete reference data required"

    return (
        f"{award['name']} | "
        f"Adjusted KAD: {award['adjusted_kad']:.3f} | "
        f"Penalty: {award['penalty_pct']:.1f}%"
    )

mvp = describe_award(
    adjusted.get("highest_adjusted_kad")
)

extinguisher = describe_award(
    adjusted.get("extinguisher")
)

reference_status = adjusted.get(
    "status", "missing_reference"
).replace("_", " ").upper()

reference_time = (
    adjusted.get("reference_observed_at")
    or "Unavailable"
)

reference_notes = "\n".join(
    adjusted.get("warnings") or [
        "No adjusted ranking reference available."
    ]
)

body = f"""FIRE SQUAD WEEKLY PERFORMANCE REPORT

Reporting period: {period}
Game type: Unranked
Minimum matches: {report['minimum_matches']}

CLAN SUMMARY

Roster members: {report['roster_members']}
Active players: {report['active_players']}
Qualified players: {report['eligible_players']}
Player rounds: {summary['player_rounds']}
Player wins: {summary['player_wins']}
Total kills: {summary['kills']}
Total assists: {summary['assists']}
Clan ADR: {summary['adr']:.2f}
Clan KAD: {summary['kad']:.2f}
Win rate: {summary['win_pct']:.2f}%

WEEKLY FIRE AWARDS

FIRE MVP: {mvp}
The Extinguisher: {extinguisher}

Adjusted ranking status: {reference_status}
Reference snapshot: {reference_time}

ATTACHED GRAPHICS

1. Most Active
2. Victory Leaders
3. Highest Win Rate
4. Top Eliminators
5. Top Wingmen
6. Heavy Hitters
7. Raw KAD Leaders
8. Adjusted KAD Leaders
9. FIRE MVP
10. The Extinguisher

LIVE DASHBOARD

https://bmorebullets.github.io/fire-squad-stats/

DATA NOTES

Statistics are based on individual player appearances.
Raw leaderboards do not include bot penalties.
Adjusted rankings use FIRE Squad scoring rules.
Reference strikes are not official PUBG bans.

{reference_notes}

Generated automatically by FIRE Squad Stats.
"""

print()
print("EMAIL SUBJECT:", subject)
print("ATTACHMENTS:", len(attachments))
print("TOTAL BYTES:", total_bytes)
print()
print(body)

if args.dry_run:
    print("DRY RUN PASSED - NO EMAIL SENT")
    raise SystemExit(0)

required = [
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "EMAIL_RECIPIENT"
]

missing = [
    name for name in required
    if not os.environ.get(name)
]

if missing:
    raise SystemExit(
        "Missing environment variables: "
        + ", ".join(missing)
    )

username = os.environ["SMTP_USERNAME"]
password = os.environ["SMTP_PASSWORD"]
recipient = os.environ["EMAIL_RECIPIENT"]

message = EmailMessage()
message["Subject"] = subject
message["From"] = username
message["To"] = recipient
message.set_content(body)

for filename, content in attachments:

    message.add_attachment(
        content,
        maintype="image",
        subtype="png",
        filename=filename
    )

context = ssl.create_default_context()

with smtplib.SMTP_SSL(
    "smtp.gmail.com",
    465,
    context=context,
    timeout=60
) as smtp:

    smtp.login(username, password)
    refused = smtp.send_message(message)

    if refused:
        raise SystemExit("SMTP recipient rejected.")

print("EMAIL ACCEPTED BY GMAIL")
print(f"Attachments sent: {len(attachments)}")
