"""Authenticated PUBGClans.net API client."""

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request


BASE_URL = "https://www.pubgclans.net/api"
ACCOUNT_PATTERN = re.compile(r"account\.[0-9a-fA-F]{32}")
VALID_PLATFORMS = {"xbox", "psn"}

MAX_BATCH_SIZE = 26
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class PUBGClansAPIError(RuntimeError):
    """API request or response validation failure."""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):

    def redirect_request(
        self, req, fp, code, msg, headers, newurl
    ):
        return None


class PUBGClansClient:

    def __init__(self, timeout=60):

        username = os.environ.get("PUBGCLANS_USERNAME")
        password = os.environ.get("PUBGCLANS_PASSWORD")

        if not username or not password:
            raise PUBGClansAPIError(
                "PUBGClans.net credentials are missing."
            )

        if ":" in username:
            raise PUBGClansAPIError(
                "Invalid authentication username."
            )

        token = base64.b64encode(
            f"{username}:{password}".encode("utf-8")
        ).decode("ascii")

        self._headers = {
            "Authorization": f"Basic {token}",
            "Accept": "application/json",
            "User-Agent": "FIRE-Squad-Stats"
        }

        self._timeout = timeout

        self._opener = urllib.request.build_opener(
            NoRedirectHandler()
        )

    def _get(self, endpoint, parameters):

        if endpoint not in {"getbanhistory", "getplayerid", "getbotstats"}:
            raise PUBGClansAPIError(
                "Unsupported API endpoint."
            )

        query = urllib.parse.urlencode(parameters)

        request = urllib.request.Request(
            f"{BASE_URL}/{endpoint}?{query}",
            headers=self._headers,
            method="GET"
        )

        try:

            with self._opener.open(
                request,
                timeout=self._timeout
            ) as response:

                body = response.read(
                    MAX_RESPONSE_BYTES + 1
                )

                if len(body) > MAX_RESPONSE_BYTES:
                    raise PUBGClansAPIError(
                        "API response exceeds size limit."
                    )

        except urllib.error.HTTPError as error:

            code = error.code
            error.close()

            if code == 429:
                message = "API rate limit reached."

            elif code in (401, 403):
                message = "API authentication or access denied."

            elif 300 <= code < 400:
                message = "API redirect blocked."

            elif code == 404:
                message = "API resource not found."

            else:
                message = f"API request failed: HTTP {code}."

            raise PUBGClansAPIError(message) from None

        except (urllib.error.URLError, TimeoutError, OSError):

            raise PUBGClansAPIError(
                "API connection failed."
            ) from None

        try:

            payload = json.loads(body)

        except (ValueError, UnicodeError):

            raise PUBGClansAPIError(
                "Invalid API JSON response."
            ) from None

        if not isinstance(payload, dict):
            raise PUBGClansAPIError(
                "Invalid API response structure."
            )

        if "error" in payload:
            raise PUBGClansAPIError(
                "API returned an error response."
            )

        return payload

    @staticmethod
    def _validate_account_id(account_id):

        if (
            not isinstance(account_id, str)
            or not ACCOUNT_PATTERN.fullmatch(account_id)
        ):
            raise PUBGClansAPIError(
                "Invalid PUBG account ID."
            )

    @classmethod
    def _validate_identity(cls, player):

        if not isinstance(player, dict):
            raise PUBGClansAPIError(
                "Invalid player record."
            )

        cls._validate_account_id(
            player.get("player_id")
        )

        name = player.get("player_name")
        platform = player.get("platform")

        if not isinstance(name, str) or not name.strip():
            raise PUBGClansAPIError(
                "Missing player name."
            )

        if (
            not isinstance(platform, str)
            or platform not in VALID_PLATFORMS
        ):
            raise PUBGClansAPIError(
                "Invalid player platform."
            )

    @classmethod
    def _validate_ban_record(cls, player):

        cls._validate_identity(player)

        ban_type = player.get("ban_type")
        banned_days = player.get("banned_days")

        if (
            not isinstance(ban_type, str)
            or not ban_type.strip()
        ):
            raise PUBGClansAPIError(
                "Missing ban classification."
            )

        if type(banned_days) is not int or banned_days < 0:
            raise PUBGClansAPIError(
                "Invalid cumulative banned days."
            )

        return {
            "player_id": player["player_id"],
            "player_name": player["player_name"],
            "platform": player["platform"],
            "ban_type": ban_type,
            "banned_days": banned_days
        }

    def get_player_id(self, gamertag, platform):

        if (
            not isinstance(gamertag, str)
            or not gamertag.strip()
        ):
            raise PUBGClansAPIError(
                "Invalid gamertag."
            )

        if (
            not isinstance(platform, str)
            or platform not in VALID_PLATFORMS
        ):
            raise PUBGClansAPIError(
                "Invalid platform."
            )

        payload = self._get(
            "getplayerid",
            {
                "gamertag": gamertag,
                "platform": platform
            }
        )

        player = payload.get("player")

        self._validate_identity(player)

        if (
            player["platform"] != platform
            or player["player_name"].casefold()
            != gamertag.casefold()
        ):
            raise PUBGClansAPIError(
                "Player identity mismatch."
            )

        return {
            "player_id": player["player_id"],
            "player_name": player["player_name"],
            "platform": player["platform"]
        }

    def get_ban_history(self, account_ids):

        if not isinstance(account_ids, (list, tuple)):
            raise PUBGClansAPIError(
                "Account IDs must be a list or tuple."
            )

        if not 1 <= len(account_ids) <= MAX_BATCH_SIZE:
            raise PUBGClansAPIError(
                "Unsupported batch size."
            )

        for account_id in account_ids:
            self._validate_account_id(account_id)

        requested = set(account_ids)

        if len(requested) != len(account_ids):
            raise PUBGClansAPIError(
                "Duplicate requested account IDs."
            )

        payload = self._get(
            "getbanhistory",
            {
                "players": ",".join(account_ids)
            }
        )

        players = payload.get("players")

        if not isinstance(players, list):
            raise PUBGClansAPIError(
                "Expected players array missing."
            )

        records = {}

        for player in players:

            record = self._validate_ban_record(player)

            account_id = record["player_id"]

            if account_id not in requested:
                raise PUBGClansAPIError(
                    "Unexpected account returned."
                )

            if account_id in records:
                raise PUBGClansAPIError(
                    "Duplicate account returned."
                )

            records[account_id] = record

        missing = sorted(
            requested.difference(records)
        )

        return {
            "requested_count": len(requested),
            "returned_count": len(records),
            "missing_count": len(missing),
            "coverage_pct": round(
                len(records) / len(requested) * 100,
                2
            ),
            "complete": not missing,
            "missing_accounts": missing,
            "players": records
        }

    @classmethod
    def _validate_bot_record(cls, player):
        from datetime import datetime, timezone
        cls._validate_identity(player)
        strikes = player.get("bot_strikes")
        percent = player.get("bot_percent")
        if type(strikes) is not int or strikes < 0:
            raise PUBGClansAPIError("Invalid bot strike count.")
        if type(percent) not in (int, float) or not 0 <= percent <= 100:
            raise PUBGClansAPIError("Invalid bot percentage.")
        if "last_bot_scan" not in player:
            raise PUBGClansAPIError("Missing bot scan timestamp.")
        scan = player["last_bot_scan"]
        if scan is not None:
            try:
                if not isinstance(scan, str):
                    raise ValueError()
                timestamp = datetime.fromisoformat(scan.replace("Z", "+00:00"))
                if timestamp.tzinfo is None or timestamp > datetime.now(timezone.utc):
                    raise ValueError()
                scan = timestamp.astimezone(timezone.utc).isoformat()
            except (ValueError, OverflowError):
                raise PUBGClansAPIError("Invalid bot scan timestamp.") from None
        return {"player_id": player["player_id"], "player_name": player["player_name"],
                "platform": player["platform"], "bot_strikes": strikes,
                "bot_percent": percent, "last_bot_scan": scan}

    def get_bot_stats(self, account_ids):
        if not isinstance(account_ids, (list, tuple)) or not 1 <= len(account_ids) <= 100:
            raise PUBGClansAPIError("Unsupported bot batch size.")
        for account_id in account_ids:
            self._validate_account_id(account_id)
        requested = set(account_ids)
        if len(requested) != len(account_ids):
            raise PUBGClansAPIError("Duplicate requested account IDs.")
        payload = self._get("getbotstats", {"players": ",".join(account_ids)})
        players = payload.get("players")
        if not isinstance(players, list):
            raise PUBGClansAPIError("Expected players array missing.")
        records = {}
        for player in players:
            record = self._validate_bot_record(player)
            account = record["player_id"]
            if account not in requested or account in records:
                raise PUBGClansAPIError("Unexpected or duplicate account returned.")
            records[account] = record
        missing = sorted(requested.difference(records))
        return {"requested_count": len(requested), "returned_count": len(records),
                "missing_count": len(missing), "coverage_pct": round(100 * len(records) / len(requested), 2),
                "complete": not missing, "missing_accounts": missing, "players": records}
