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
    ("KAD", "RAW KAD LEADERS", "kad")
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
        (64, 150), "INDIVIDUAL | WEEKLY TOP 5",
        font=fitted_font(draw, "INDIVIDUAL | WEEKLY TOP 5", 35, 950), fill=WHITE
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
        {
            "rounds": "Matches played",
            "wins": "Matches won",
            "win_pct": "Percentage of matches won",
            "kills": "Total kills",
            "assists": "Total assists",
            "adr": "Average damage per match",
            "kad": "Kills, assists and damage per match"
        }[metric] + " | No bot penalties applied",
        font=font(21),
        fill=MUTED, anchor="ma"
    )

    destination = output / f"FIRE_Top5_{filename}.png"

    image.save(destination, optimize=True)

    print(f"CREATED: {destination.name}")

print()


# Bot-adjusted graphics

RED = "#F87171"

adjusted = report.get("adjusted_rankings") or {}

ranked = sorted(
    [
        p for p in report["players"]
        if p.get("adjusted_rank") is not None
        and p.get("adjusted_kad") is not None
    ],
    key=lambda p: p["adjusted_rank"]
)

complete_reference = (
    adjusted.get("status") == "provisional"
    and adjusted.get("eligible_players")
        == adjusted.get("raw_eligible_players")
    and bool(ranked)
)

def new_graphic(title, subtitle, accent):

    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)

    draw.rectangle((0, 0, WIDTH, 14), fill=accent)

    draw.text(
        (60, 55), "FIRE SQUAD",
        font=font(76, True), fill=ORANGE
    )

    draw.text(
        (64, 150), {
            "ADJUSTED KAD LEADERS": "INDIVIDUAL | TOP 5 AFTER BOT ADJUSTMENTS",
            "FIRE MVP": "INDIVIDUAL | HIGHEST QUALIFYING ADJUSTED KAD",
            "THE EXTINGUISHER": "INDIVIDUAL | LOWEST QUALIFYING ADJUSTED KAD",
        }.get(title, subtitle),
        font=fitted_font(draw, {
            "ADJUSTED KAD LEADERS": "INDIVIDUAL | TOP 5 AFTER BOT ADJUSTMENTS",
            "FIRE MVP": "INDIVIDUAL | HIGHEST QUALIFYING ADJUSTED KAD",
            "THE EXTINGUISHER": "INDIVIDUAL | LOWEST QUALIFYING ADJUSTED KAD",
        }.get(title, subtitle), 35, 950), fill=WHITE
    )

    draw.text(
        (64, 220), title,
        font=fitted_font(draw, title, 48, 950),
        fill=accent
    )

    draw.text(
        (64, 290), period,
        font=font(27), fill=MUTED
    )

    draw.line(
        (60, 345, 1020, 345),
        fill=accent, width=3
    )

    return image, draw


def adjusted_footer(draw):

    draw.line(
        (60, 1130, 1020, 1130),
        fill=TRACK, width=2
    )

    lines = [
        (
            f"UNRANKED | MINIMUM {report['minimum_matches']} MATCHES",
            24, MUTED
        ),
        (
            "PROVISIONAL | PUBGCLANS.NET REFERENCE",
            24, GOLD
        ),
        (
            "Squad reference applied to all unranked modes",
            22, MUTED
        ),
        (
            "Reference strikes are not official PUBG bans",
            22, MUTED
        ),
        (
            "FIRE SQUAD STATS",
            30, ORANGE
        )
    ]

    for index, (text, size, color) in enumerate(lines):

        draw.text(
            (540, 1150 + index * 37),
            text,
            font=font(size, index in (0, 1, 4)),
            fill=color,
            anchor="ma"
        )


def unavailable(draw):

    draw.rounded_rectangle(
        (60, 420, 1020, 810),
        radius=22,
        fill=PANEL
    )

    draw.text(
        (540, 500), "UNAVAILABLE",
        font=font(55, True),
        fill=MUTED,
        anchor="ma"
    )

    for index, line in enumerate([
        "Complete reference data required.",
        "No adjusted award has been assigned.",
        "Raw performance remains available."
    ]):

        draw.text(
            (540, 610 + index * 48),
            line,
            font=font(28),
            fill=WHITE,
            anchor="ma"
        )


# Adjusted Top 5

image, draw = new_graphic(
    "ADJUSTED KAD LEADERS",
    "WEEKLY TOP 5",
    ORANGE
)

if complete_reference:

    top = ranked[:5]

    maximum = max(
        p["adjusted_kad"] for p in top
    ) or 1

    for index, player in enumerate(top):

        y = 370 + index * 146
        color = GOLD if index == 0 else ORANGE

        draw.rounded_rectangle(
            (60, y, 1020, y + 132),
            radius=18,
            fill=PANEL
        )

        draw.text(
            (88, y + 20),
            str(player["adjusted_rank"]),
            font=font(52, True),
            fill=color
        )

        draw.text(
            (175, y + 16),
            player["name"],
            font=fitted_font(
                draw, player["name"], 38, 570
            ),
            fill=WHITE
        )

        draw.text(
            (990, y + 18),
            f"{player['adjusted_kad']:.3f}",
            font=font(40, True),
            fill=color,
            anchor="ra"
        )

        detail = (
            f"Raw KAD {player['kad']:.2f}"
        )

        draw.text(
            (175, y + 65),
            detail,
            font=font(24),
            fill=MUTED
        )

        draw.rounded_rectangle(
            (175, y + 105, 985, y + 116),
            radius=5,
            fill=TRACK
        )

        bar = int(
            810 * player["adjusted_kad"] / maximum
        )

        if bar > 0:
            draw.rounded_rectangle(
                (175, y + 105, 175 + bar, y + 116),
                radius=min(5, bar // 2),
                fill=color
            )

else:
    unavailable(draw)

adjusted_footer(draw)

image.save(
    output / "FIRE_Top5_AdjustedKAD.png",
    optimize=True
)

print("CREATED: FIRE_Top5_AdjustedKAD.png")


# Individual awards use validated report results.

players_by_id = {
    p["account_id"]: p
    for p in report["players"]
}

def award_graphic(title, award, filename, accent):

    image, draw = new_graphic(
        title,
        "WEEKLY FIRE AWARDS",
        accent
    )

    if not award or not complete_reference:

        unavailable(draw)

    else:

        player = players_by_id[award["account_id"]]
        name = award["name"]

        draw.rounded_rectangle(
            (60, 380, 1020, 1100),
            radius=24,
            fill=PANEL,
            outline=accent,
            width=3
        )

        draw.text(
            (540, 425),
            name,
            font=fitted_font(draw, name, 66, 880),
            fill=WHITE,
            anchor="ma"
        )

        draw.text(
            (540, 520),
            f"{award['adjusted_kad']:.3f}",
            font=font(132, True),
            fill=accent,
            anchor="ma"
        )

        draw.text(
            (540, 670),
            "ADJUSTED KAD",
            font=font(32, True),
            fill=MUTED,
            anchor="ma"
        )

        metrics = [
            ("MATCHES", str(player["rounds"])),
            ("RAW KAD", f"{player['kad']:.2f}"),
            (
                'Raw KAD',
                f"{award['raw_kad']:.3f}"
            ),
            (
                'Adjusted Rank',
                str(award["adjusted_rank"])
            ),
            (
                'Adjusted KAD',
                f"{award['adjusted_kad']:.3f}"
            )
        ]

        for index, (label, value) in enumerate(metrics):

            y = 745 + index * 62

            draw.text(
                (105, y),
                label,
                font=font(27, True),
                fill=MUTED
            )

            draw.text(
                (975, y),
                value,
                font=font(32, True),
                fill=accent,
                anchor="ra"
            )

    adjusted_footer(draw)

    image.save(
        output / filename,
        optimize=True
    )

    print(f"CREATED: {filename}")


award_graphic(
    "FIRE MVP",
    adjusted.get("highest_adjusted_kad"),
    "FIRE_MVP.png",
    GOLD
)

award_graphic(
    "THE EXTINGUISHER",
    adjusted.get("extinguisher"),
    "FIRE_Extinguisher.png",
    RED
)

print(f"Reporting week: {report['period_start']}")
print(f"Qualified players: {len(eligible)}")

def raw_award_graphic(title, award, filename, accent):
    image, draw = new_graphic(
        title, "INDIVIDUAL | OFFICIAL PUBG PERFORMANCE", accent
    )

    if award:
        player = players_by_id[award["account_id"]]

        draw.rounded_rectangle(
            (60, 380, 1020, 1100),
            radius=24, fill=PANEL, outline=accent, width=3
        )

        draw.text(
            (540, 425), award["name"],
            font=fitted_font(draw, award["name"], 66, 880),
            fill=WHITE, anchor="ma"
        )

        draw.text(
            (540, 520), f"{award['raw_kad']:.3f}",
            font=font(132, True), fill=accent, anchor="ma"
        )

        draw.text(
            (540, 670), "RAW KAD",
            font=font(32, True), fill=MUTED, anchor="ma"
        )

        metrics = [
            ("MATCHES", str(player["rounds"])),
            ("RAW RANK", str(award["raw_rank"])),
            ("WINS", str(player["wins"])),
            ("AVERAGE DAMAGE", f"{player['adr']:.2f}")
        ]

        for index, (label, value) in enumerate(metrics):
            y = 745 + index * 62
            draw.text(
                (105, y), label,
                font=font(27, True), fill=MUTED
            )
            draw.text(
                (975, y), value,
                font=font(32, True), fill=accent, anchor="ra"
            )
    else:
        draw.text(
            (540, 560), "NO QUALIFYING AWARD",
            font=font(40, True), fill=MUTED, anchor="ma"
        )

    draw.line((60, 1130, 1020, 1130), fill=TRACK, width=2)

    draw.text(
        (540, 1170),
        f"OFFICIAL PUBG API | MINIMUM {report['minimum_matches']} MATCHES",
        font=font(24), fill=MUTED, anchor="ma"
    )

    image.save(output / filename, optimize=True)
    print(f"CREATED: {filename}")

raw = report.get("raw_rankings") or {}

raw_award_graphic(
    "RAW MVP", raw.get("highest_raw_kad"),
    "FIRE_Raw_MVP.png", GOLD
)

raw_award_graphic(
    "RAW FIRE EXTINGUISHER", raw.get("extinguisher"),
    "FIRE_Raw_Extinguisher.png", RED
)

print(f"Graphics generated: {len(categories) + 5}")
print(f"Output: {output}")
print("PNG GENERATION COMPLETE")
