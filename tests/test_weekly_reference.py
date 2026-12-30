import sys
import sqlite3
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "scripts")
)

from weekly_bot_stats import select_reference, add_bot_statistics


class ReferenceTests(unittest.TestCase):

    def setUp(self):
        self.cutoff = (
            datetime.now(timezone.utc) - timedelta(days=1)
        )

    def record(self, age=2, pct=10, strikes=0):
        return {
            "last_bot_scan": (
                self.cutoff - timedelta(days=age)
            ).isoformat(),
            "bot_percent": pct,
            "bot_strikes": strikes,
            "platform": "xbox"
        }

    def entry(self, offset, players):
        return {
            "observed_at": (
                self.cutoff + timedelta(days=offset)
            ).isoformat(),
            "players": players
        }

    def test_latest_reference_per_player(self):

        history = {"days": {
            "older": self.entry(-3, {
                "A": self.record(4, 30),
                "B": self.record(4, 10),
                "C": self.record(4, 10)
            }),
            "latest": self.entry(-1, {
                "A": self.record(2, 10),
                "C": self.record(8, 10)
            }),
            "at_cutoff": self.entry(0, {
                "D": self.record(2, 10)
            }),
            "after": self.entry(0.25, {
                "A": self.record(1, 99),
                "E": self.record(1, 10)
            })
        }}

        result = select_reference(history, self.cutoff)
        players = result["players"]

        self.assertEqual(players["A"]["bot_pct"], 10)
        self.assertEqual(players["B"]["bot_pct"], 10)

        self.assertEqual(
            players["B"]["observed_at"],
            history["days"]["older"]["observed_at"]
        )

        self.assertNotIn("C", players)
        self.assertNotIn("D", players)
        self.assertNotIn("E", players)

    def test_never_scanned_is_excluded(self):

        record = self.record()
        record["last_bot_scan"] = None

        result = select_reference(
            {"days": {
                "latest": self.entry(-1, {"A": record})
            }},
            self.cutoff
        )

        self.assertEqual(result["players"], {})

    def test_no_pre_cutoff_observation(self):

        result = select_reference(
            {"days": {
                "after": self.entry(0.25, {
                    "A": self.record()
                })
            }},
            self.cutoff
        )

        self.assertIsNone(result)

    def players(self):
        return [
            {
                "account_id": "A",
                "name": "Player A",
                "platform": "xbox",
                "_raw_kad": 4.0,
                "rounds": 25,
                "eligible": True
            },
            {
                "account_id": "B",
                "name": "Player B",
                "platform": "xbox",
                "_raw_kad": 2.0,
                "rounds": 25,
                "eligible": True
            }
        ]

    def calculate(self, players, allow=False):
        with sqlite3.connect(":memory:") as conn:
            return add_bot_statistics(
                conn, players,
                "2026-12-21", "2026-12-27",
                "2026-12-21T05:00:00Z",
                "2026-12-28T05:00:00Z",
                allow_reference_unavailable=allow
            )

    def test_archive_failure_strict_mode(self):

        with patch(
            "weekly_bot_stats.load_reference",
            side_effect=ValueError("Invalid archive")
        ):
            with self.assertRaises(ValueError):
                self.calculate(self.players())

    def test_archive_failure_raw_fallback(self):

        players = self.players()

        with patch(
            "weekly_bot_stats.load_reference",
            side_effect=ValueError("Invalid archive")
        ):
            result = self.calculate(players, allow=True)

        self.assertEqual(result["status"], "missing_reference")
        self.assertIsNone(result["highest_adjusted_kad"])
        self.assertIsNone(result["extinguisher"])
        self.assertEqual(players[0]["raw_kad"], 4.0)
        self.assertEqual(players[1]["raw_kad"], 2.0)

    def test_complete_reference_awards(self):

        reference = select_reference(
            {"days": {
                "latest": self.entry(-1, {
                    "A": self.record(),
                    "B": self.record()
                })
            }},
            self.cutoff
        )

        players = self.players()

        with patch(
            "weekly_bot_stats.load_reference",
            return_value=reference
        ):
            result = self.calculate(players)

        self.assertEqual(result["status"], "provisional")
        self.assertEqual(
            result["highest_adjusted_kad"]["name"], "Player A"
        )
        self.assertEqual(
            result["extinguisher"]["name"], "Player B"
        )

        for player in players:
            self.assertNotIn("reference_bot_pct", player)
            self.assertNotIn("reference_strikes", player)

    def test_partial_reference_withholds_awards(self):

        reference = select_reference(
            {"days": {
                "latest": self.entry(-1, {
                    "A": self.record()
                })
            }},
            self.cutoff
        )

        with patch(
            "weekly_bot_stats.load_reference",
            return_value=reference
        ):
            result = self.calculate(self.players())

        self.assertEqual(result["status"], "incomplete_reference")
        self.assertIsNone(result["highest_adjusted_kad"])
        self.assertIsNone(result["extinguisher"])


if __name__ == "__main__":
    unittest.main()
