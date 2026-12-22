import argparse
import json
from pathlib import Path
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
OUTPUT = ROOT / "graphics"

parser = argparse.ArgumentParser()
parser.add_argument("--week-start")
args = parser.parse_args()

if args.week_start:
    source = REPORTS / f"weekly_{args.week_start}.json"
else:
    source = sorted(REPORTS.glob("weekly_*.json"))[-1]

report = json.loads(source.read_text(encoding="utf-8"))

output = OUTPUT / report["period_start"]
output.mkdir(parents=True, exist_ok=True)

WIDTH = 1080
HEIGHT = 1350

BG = "#14171C"
PANEL = "#20252D"
ORANGE = "#F97316"
GOLD = "#FBBF24"
WHITE = "#F5F5F5"
MUTED = "#A1AAB8"
TRACK = "#343B45"

def font(size, bold=False):
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold
        else "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold else
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    ]

    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)

    return ImageFont.load_default(size=size)

def fitted_font(draw, text, size, width):
    while size > 20:
        selected = font(size, True)
        if draw.textlength(text, font=selected) <= width:
            return selected
        size -= 1

    return font(size, True)

def format_value(value, metric):
    if metric == "win_pct":
        return f"{value:.2f}%"

    if metric in ("adr", "kad"):
        return f"{value:.2f}"

    return f"{int(value):,}"

categories = [
    ("Rounds", "MOST ACTIVE", "rounds"),
    ("Wins", "VICTORY LEADERS", "wins"),
    ("WinRate", "HIGHEST WIN RATE", "win_pct"),
    ("Kills", "TOP ELIMINATORS", "kills"),
    ("Assists", "TOP WINGMEN", "assists"),
    ("ADR", "HEAVY HITTERS", "adr"),
    ("KAD", "OVERALL PERFORMANCE", "kad")
]

eligible = [
    p for p in report["players"]
    if p["rounds"] >= report["minimum_matches"]
]

start = datetime.fromisoformat(report["period_start"])
end = datetime.fromisoformat(report["period_end"])

period = (
    f"{start:%b} {start.day} - "
    f"{end:%b} {end.day}, {end.year}"
).upper()

for filename, title, metric in categories:

    players = sorted(
        eligible,
        key=lambda p: (
            -p[metric],
            -p["rounds"],
            p["name"].lower()
        )
    )[:5]

    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)

    draw.rectangle((0, 0, WIDTH, 14), fill=ORANGE)

    draw.text(
        (60, 55), "FIRE SQUAD",
        font=font(76, True), fill=ORANGE
    )

    draw.text(
        (64, 150), "WEEKLY TOP 5",
        font=font(35, True), fill=WHITE
    )

    draw.text(
        (64, 220), title,
        font=fitted_font(draw, title, 48, 950),
        fill=WHITE
    )

    draw.text(
        (64, 290), period,
        font=font(27), fill=MUTED
    )

    draw.line(
        (60, 345, 1020, 345),
        fill=ORANGE, width=3
    )

    maximum = max(
        (p[metric] for p in players),
        default=1
    ) or 1

    for index, player in enumerate(players):

        y = 380 + index * 156
        color = GOLD if index == 0 else ORANGE

        draw.rounded_rectangle(
            (60, y, 1020, y + 140),
            radius=18, fill=PANEL
        )

        draw.text(
            (88, y + 30), str(index + 1),
            font=font(58, True), fill=color
        )

        name = player["name"]

        draw.text(
            (175, y + 22), name,
            font=fitted_font(draw, name, 39, 580),
            fill=WHITE
        )

        value = format_value(player[metric], metric)

        draw.text(
            (990, y + 24), value,
            font=font(40, True),
            fill=color, anchor="ra"
        )

        draw.rounded_rectangle(
            (175, y + 85, 985, y + 105),
            radius=8, fill=TRACK
        )

        bar = int(810 * player[metric] / maximum)

        if bar > 0:
            draw.rounded_rectangle(
                (175, y + 85, 175 + bar, y + 105),
                radius=min(8, bar // 2),
                fill=color
            )

    if not players:
        draw.text(
            (65, 420), "No qualifying players",
            font=font(40, True), fill=MUTED
        )

    draw.line(
        (60, 1180, 1020, 1180),
        fill=TRACK, width=2
    )

    draw.text(
        (540, 1210),
        f"UNRANKED | MINIMUM {report['minimum_matches']} MATCHES",
        font=font(24, True),
        fill=MUTED, anchor="ma"
    )

    draw.text(
        (540, 1250),
        "FIRE SQUAD STATS",
        font=font(32, True),
        fill=ORANGE, anchor="ma"
    )

    draw.text(
        (540, 1300),
        "Raw statistics - bot adjustments pending",
        font=font(21),
        fill=MUTED, anchor="ma"
    )

    destination = output / f"FIRE_Top5_{filename}.png"

    image.save(destination, optimize=True)

    print(f"CREATED: {destination.name}")

print()
print(f"Reporting week: {report['period_start']}")
print(f"Qualified players: {len(eligible)}")
print(f"Graphics generated: {len(categories)}")
print(f"Output: {output}")
print("PNG GENERATION COMPLETE")
