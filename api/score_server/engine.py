"""Server-authoritative lobby, scoresheet, and stats engine for Score."""

import copy
import secrets
import uuid
from typing import Any

from .presets import (
    COLUMN_COLORS,
    PRESETS,
    build_lobby_config,
    hand_and_foot_opening_meld,
    hearts_pass_direction,
    hearts_round_warning,
    recalculate_round,
)
from .time_utils import iso_utc, utcnow

RNG = secrets.SystemRandom()
MAX_NAME_LEN = 32
MAX_COLUMNS = 16
MAX_MEMBERS = 32
MAX_ROUNDS = 200
SCORE_MIN = -1_000_000
SCORE_MAX = 1_000_000


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def generate_code(active_codes: set[str]) -> str:
    if len(active_codes) >= 9900:
        raise RuntimeError("No active 4-digit lobby codes available.")
    for _ in range(256):
        code = f"{RNG.randrange(10000):04d}"
        if code not in active_codes:
            return code
    for value in range(10000):
        code = f"{value:04d}"
        if code not in active_codes:
            return code
    raise RuntimeError("No active 4-digit lobby codes available.")


def clean_name(value: Any, *, fallback: str = "", label: str = "Name") -> str:
    text = str(value or "").strip()
    if not text:
        if fallback:
            return fallback
        raise ValueError(f"{label} is required.")
    if len(text) > MAX_NAME_LEN:
        raise ValueError(f"{label} must be {MAX_NAME_LEN} characters or fewer.")
    return text


def validate_int(value: Any, label: str = "Score") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be a whole number.")
    if value < SCORE_MIN or value > SCORE_MAX:
        raise ValueError(f"{label} must be between {SCORE_MIN} and {SCORE_MAX}.")
    return value


def _next_color(columns: list[dict[str, Any]]) -> str:
    return COLUMN_COLORS[len(columns) % len(COLUMN_COLORS)]


def create_lobby_state(
    *,
    lobby_id: str,
    code: str,
    preset_id: str,
    config_input: dict[str, Any],
    creator_key: str,
    creator_account_id: int | None,
    creator_name: str,
    creator_icon: str,
    initial_players: list[str] | None = None,
    initial_teams: list[str] | None = None,
) -> dict[str, Any]:
    title, settings = build_lobby_config(preset_id, config_input)
    host_name = clean_name(creator_name, label="Display name")
    now = iso_utc(utcnow())

    host_member_id = new_id()
    host_member = {
        "id": host_member_id,
        "key": creator_key,
        "accountId": creator_account_id,
        "name": host_name,
        "profileIcon": creator_icon or "user",
        "offline": False,
        "joinedAt": now,
    }

    members: list[dict[str, Any]] = [host_member]
    columns: list[dict[str, Any]] = []

    if settings["scoringMode"] == "teams":
        team_names = [
            clean_name(name, label="Team name")
            for name in (initial_teams or [])
            if str(name or "").strip()
        ]
        if not team_names:
            team_names = ["Team 1", "Team 2"]
        if len(team_names) > MAX_COLUMNS:
            raise ValueError(f"At most {MAX_COLUMNS} teams are allowed.")
        for index, team_name in enumerate(team_names):
            columns.append(
                {
                    "id": new_id(),
                    "name": team_name,
                    "color": _next_color(columns),
                    "memberIds": [host_member_id] if index == 0 else [],
                }
            )
    else:
        columns.append(
            {
                "id": new_id(),
                "name": host_name,
                "color": _next_color(columns),
                "memberIds": [host_member_id],
            }
        )
        for extra_name in initial_players or []:
            cleaned = str(extra_name or "").strip()
            if not cleaned:
                continue
            if len(columns) >= MAX_COLUMNS:
                raise ValueError(f"At most {MAX_COLUMNS} players are allowed.")
            offline_id = new_id()
            valid_extra = clean_name(cleaned, label="Player name")
            members.append(
                {
                    "id": offline_id,
                    "key": None,
                    "accountId": None,
                    "name": valid_extra,
                    "profileIcon": "user",
                    "offline": True,
                    "joinedAt": now,
                }
            )
            columns.append(
                {
                    "id": new_id(),
                    "name": valid_extra,
                    "color": _next_color(columns),
                    "memberIds": [offline_id],
                }
            )

    return {
        "id": lobby_id,
        "code": code,
        "status": "active",
        "closedReason": None,
        "preset": preset_id,
        "title": title,
        "settings": settings,
        "hostMemberId": host_member_id,
        "members": members,
        "columns": columns,
        "rounds": [{"number": 1, "scores": {}}],
        "winners": [],
        "revision": 1,
        "createdAt": now,
        "updatedAt": now,
        "finishedAt": None,
    }


def find_member_by_key(payload: dict[str, Any], key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    return next((m for m in payload["members"] if m.get("key") == key), None)


def find_member_by_id(payload: dict[str, Any], member_id: str | None) -> dict[str, Any] | None:
    if not member_id:
        return None
    return next((m for m in payload["members"] if m["id"] == member_id), None)


def find_column(payload: dict[str, Any], column_id: str | None) -> dict[str, Any] | None:
    if not column_id:
        return None
    return next((c for c in payload["columns"] if c["id"] == column_id), None)


def _touch(payload: dict[str, Any]) -> None:
    payload["revision"] += 1
    payload["updatedAt"] = iso_utc(utcnow())


def _require_active(payload: dict[str, Any]) -> None:
    if payload["status"] != "active":
        raise ValueError("This scoresheet is no longer active.")


def _require_member(payload: dict[str, Any], key: str | None) -> dict[str, Any]:
    member = find_member_by_key(payload, key)
    if member is None:
        raise PermissionError("Join this lobby first to make changes.")
    return member


def _require_host(payload: dict[str, Any], key: str | None) -> dict[str, Any]:
    member = _require_member(payload, key)
    if member["id"] != payload["hostMemberId"]:
        raise PermissionError("Only the lobby host can do that.")
    return member


def can_edit_column(payload: dict[str, Any], member: dict[str, Any] | None, column_id: str) -> bool:
    if payload["status"] != "active" or member is None:
        return False
    if not payload["settings"].get("selfOnlyLock", False):
        return True
    if member["id"] == payload["hostMemberId"]:
        return True
    column = find_column(payload, column_id)
    if column is None:
        return False
    return member["id"] in column["memberIds"]


def join_lobby(
    payload: dict[str, Any],
    *,
    key: str,
    account_id: int | None,
    name: str,
    profile_icon: str,
    claim_member_id: str | None = None,
    team_id: str | None = None,
    new_team_name: str | None = None,
) -> dict[str, Any]:
    _require_active(payload)
    existing = find_member_by_key(payload, key)
    if existing is not None:
        return existing

    cleaned = clean_name(name, label="Display name")
    now = iso_utc(utcnow())

    if claim_member_id:
        target = find_member_by_id(payload, claim_member_id)
        if target is None or not target.get("offline") or target.get("key") is not None:
            raise ValueError("That seat is no longer available to claim.")
        target["key"] = key
        target["accountId"] = account_id
        target["name"] = cleaned
        target["profileIcon"] = profile_icon or "user"
        target["offline"] = False
        target["joinedAt"] = now
        if payload["settings"]["scoringMode"] == "individual":
            for col in payload["columns"]:
                if target["id"] in col["memberIds"]:
                    col["name"] = cleaned
        _touch(payload)
        return target

    if len(payload["members"]) >= MAX_MEMBERS:
        raise ValueError(f"This lobby is full (maximum {MAX_MEMBERS} players).")

    member_id = new_id()
    member = {
        "id": member_id,
        "key": key,
        "accountId": account_id,
        "name": cleaned,
        "profileIcon": profile_icon or "user",
        "offline": False,
        "joinedAt": now,
    }

    if payload["settings"]["scoringMode"] == "teams":
        if new_team_name and str(new_team_name).strip():
            if len(payload["columns"]) >= MAX_COLUMNS:
                raise ValueError(f"At most {MAX_COLUMNS} teams are allowed.")
            team_title = clean_name(new_team_name, label="Team name")
            payload["columns"].append(
                {
                    "id": new_id(),
                    "name": team_title,
                    "color": _next_color(payload["columns"]),
                    "memberIds": [member_id],
                }
            )
        else:
            target_team = find_column(payload, team_id) if team_id else None
            if target_team is None:
                # Pick the team with the fewest members
                if not payload["columns"]:
                    payload["columns"].append(
                        {
                            "id": new_id(),
                            "name": "Team 1",
                            "color": _next_color(payload["columns"]),
                            "memberIds": [],
                        }
                    )
                target_team = min(payload["columns"], key=lambda col: len(col["memberIds"]))
            target_team["memberIds"].append(member_id)
    else:
        if len(payload["columns"]) >= MAX_COLUMNS:
            raise ValueError(f"At most {MAX_COLUMNS} players are allowed.")
        payload["columns"].append(
            {
                "id": new_id(),
                "name": cleaned,
                "color": _next_color(payload["columns"]),
                "memberIds": [member_id],
            }
        )

    payload["members"].append(member)
    _touch(payload)
    return member


def add_offline_player(
    payload: dict[str, Any],
    *,
    caller_key: str,
    name: str,
    team_id: str | None = None,
) -> dict[str, Any]:
    _require_active(payload)
    _require_host(payload, caller_key)
    cleaned = clean_name(name, label="Player name")
    if len(payload["members"]) >= MAX_MEMBERS:
        raise ValueError(f"At most {MAX_MEMBERS} players are allowed.")

    member_id = new_id()
    member = {
        "id": member_id,
        "key": None,
        "accountId": None,
        "name": cleaned,
        "profileIcon": "user",
        "offline": True,
        "joinedAt": iso_utc(utcnow()),
    }

    if payload["settings"]["scoringMode"] == "teams":
        target_team = find_column(payload, team_id) if team_id else None
        if target_team is None:
            if not payload["columns"]:
                raise ValueError("Create a team first.")
            target_team = min(payload["columns"], key=lambda col: len(col["memberIds"]))
        target_team["memberIds"].append(member_id)
    else:
        if len(payload["columns"]) >= MAX_COLUMNS:
            raise ValueError(f"At most {MAX_COLUMNS} players are allowed.")
        payload["columns"].append(
            {
                "id": new_id(),
                "name": cleaned,
                "color": _next_color(payload["columns"]),
                "memberIds": [member_id],
            }
        )

    payload["members"].append(member)
    _touch(payload)
    return member


def add_team(payload: dict[str, Any], *, caller_key: str, name: str) -> dict[str, Any]:
    _require_active(payload)
    _require_host(payload, caller_key)
    if payload["settings"]["scoringMode"] != "teams":
        raise ValueError("This scoresheet is using individual scoring.")
    if len(payload["columns"]) >= MAX_COLUMNS:
        raise ValueError(f"At most {MAX_COLUMNS} teams are allowed.")
    cleaned = clean_name(name, label="Team name")
    column = {
        "id": new_id(),
        "name": cleaned,
        "color": _next_color(payload["columns"]),
        "memberIds": [],
    }
    payload["columns"].append(column)
    _touch(payload)
    return column


def rename_column(payload: dict[str, Any], *, caller_key: str, column_id: str, name: str) -> None:
    _require_active(payload)
    member = _require_member(payload, caller_key)
    column = find_column(payload, column_id)
    if column is None:
        raise ValueError("Column not found.")
    if not can_edit_column(payload, member, column_id):
        raise PermissionError("Only the host or seat owner can rename this entry.")
    cleaned = clean_name(name, label="Name")
    column["name"] = cleaned
    if payload["settings"]["scoringMode"] == "individual" and len(column["memberIds"]) == 1:
        seat_member = find_member_by_id(payload, column["memberIds"][0])
        if seat_member is not None:
            seat_member["name"] = cleaned
    _touch(payload)


def assign_member_team(
    payload: dict[str, Any], *, caller_key: str, member_id: str, team_id: str
) -> None:
    _require_active(payload)
    caller = _require_member(payload, caller_key)
    if payload["settings"]["scoringMode"] != "teams":
        raise ValueError("Team assignment is only available in team mode.")
    if caller["id"] != payload["hostMemberId"]:
        if payload["settings"].get("selfOnlyLock", False):
            raise PermissionError(
                "Only the lobby host can change teams while self-only lock is enabled."
            )
        if caller["id"] != member_id:
            raise PermissionError("Only the host can move other players between teams.")
    target_member = find_member_by_id(payload, member_id)
    target_team = find_column(payload, team_id)
    if target_member is None or target_team is None:
        raise ValueError("Player or team not found.")
    for col in payload["columns"]:
        if member_id in col["memberIds"]:
            col["memberIds"].remove(member_id)
    target_team["memberIds"].append(member_id)
    _touch(payload)


def remove_column(payload: dict[str, Any], *, caller_key: str, column_id: str) -> None:
    _require_active(payload)
    _require_host(payload, caller_key)
    column = find_column(payload, column_id)
    if column is None:
        raise ValueError("Column not found.")
    if payload["hostMemberId"] in column["memberIds"]:
        raise ValueError("Cannot remove the host's own column.")
    if len(payload["columns"]) <= 1:
        raise ValueError("A scoresheet needs at least one player or team.")
    removed_member_ids = set(column["memberIds"])
    payload["columns"] = [col for col in payload["columns"] if col["id"] != column_id]
    payload["members"] = [m for m in payload["members"] if m["id"] not in removed_member_ids]
    for round_obj in payload["rounds"]:
        round_obj["scores"].pop(column_id, None)
        recalculate_round(payload["preset"], round_obj)
    _touch(payload)


def update_settings(payload: dict[str, Any], *, caller_key: str, self_only_lock: bool | None = None) -> None:
    _require_active(payload)
    _require_host(payload, caller_key)
    if self_only_lock is not None:
        payload["settings"]["selfOnlyLock"] = bool(self_only_lock)
    _touch(payload)


def _get_or_create_round(payload: dict[str, Any], round_number: int) -> dict[str, Any]:
    if isinstance(round_number, bool) or not isinstance(round_number, int) or round_number < 1:
        raise ValueError("Round number must be at least 1.")
    limit = payload["settings"].get("roundLimit")
    if limit is not None and round_number > limit:
        raise ValueError(f"This game has a limit of {limit} {payload['settings']['roundLabel'].lower()}s.")
    if round_number > MAX_ROUNDS:
        raise ValueError(f"Maximum of {MAX_ROUNDS} rounds supported.")
    while len(payload["rounds"]) < round_number:
        payload["rounds"].append({"number": len(payload["rounds"]) + 1, "scores": {}})
    return payload["rounds"][round_number - 1]


def add_round(payload: dict[str, Any], *, caller_key: str) -> dict[str, Any]:
    _require_active(payload)
    _require_member(payload, caller_key)
    next_number = len(payload["rounds"]) + 1
    round_obj = _get_or_create_round(payload, next_number)
    _touch(payload)
    return round_obj


def delete_last_round(payload: dict[str, Any], *, caller_key: str) -> None:
    _require_active(payload)
    member = _require_member(payload, caller_key)
    if payload["settings"].get("selfOnlyLock", False) and member["id"] != payload["hostMemberId"]:
        raise PermissionError("Only the lobby host can remove a round while self-only lock is enabled.")
    if len(payload["rounds"]) <= 1:
        raise ValueError("Cannot delete the first round.")
    payload["rounds"].pop()
    _touch(payload)


def set_round_score(
    payload: dict[str, Any],
    *,
    caller_key: str,
    round_number: int,
    column_id: str,
    data: dict[str, Any],
) -> None:
    _require_active(payload)
    member = _require_member(payload, caller_key)
    if find_column(payload, column_id) is None:
        raise ValueError("Player or team not found.")
    if not can_edit_column(payload, member, column_id):
        raise PermissionError("Host has locked score editing to your own column.")

    round_obj = _get_or_create_round(payload, round_number)
    preset = payload["preset"]

    if data.get("clear") is True:
        round_obj["scores"].pop(column_id, None)
        recalculate_round(preset, round_obj)
        _touch(payload)
        return

    if preset == "golf":
        raw_score = validate_int(
            data.get("rawScore", data.get("value")), "Hole score"
        )
        went_out = bool(data.get("wentOut", False))
        if went_out:
            if (
                payload["settings"].get("selfOnlyLock", False)
                and member["id"] != payload["hostMemberId"]
                and any(
                    other_id != column_id and other_entry.get("wentOut")
                    for other_id, other_entry in round_obj["scores"].items()
                )
            ):
                raise PermissionError(
                    "Only the lobby host can change who went out while self-only lock is enabled."
                )
            for other_id, other_entry in round_obj["scores"].items():
                if other_id != column_id:
                    other_entry["wentOut"] = False
        round_obj["scores"][column_id] = {
            "rawScore": raw_score,
            "wentOut": went_out,
            "golfSetPenalty": 0,
            "value": raw_score,
        }
        recalculate_round(preset, round_obj)
        _touch(payload)
        return

    if preset == "hand_and_foot":
        if "baseScore" in data or "cardScore" in data or "wentOut" in data:
            base_score = validate_int(data.get("baseScore", 0), "Base score")
            card_score = validate_int(data.get("cardScore", 0), "Card score")
            went_out = bool(data.get("wentOut", False))
        else:
            value = validate_int(data.get("value"), "Round score")
            base_score = 0
            card_score = value
            went_out = False
        if went_out:
            if (
                payload["settings"].get("selfOnlyLock", False)
                and member["id"] != payload["hostMemberId"]
                and any(
                    other_id != column_id and other_entry.get("wentOut")
                    for other_id, other_entry in round_obj["scores"].items()
                )
            ):
                raise PermissionError(
                    "Only the lobby host can change who went out while self-only lock is enabled."
                )
            for other_id, other_entry in round_obj["scores"].items():
                if other_id != column_id:
                    other_entry["wentOut"] = False
        round_obj["scores"][column_id] = {
            "baseScore": base_score,
            "cardScore": card_score,
            "wentOut": went_out,
            "value": base_score + card_score + (100 if went_out else 0),
        }
        recalculate_round(preset, round_obj)
        _touch(payload)
        return

    value = validate_int(data.get("value"), "Round score")
    round_obj["scores"][column_id] = {"value": value}
    recalculate_round(preset, round_obj)
    _touch(payload)


def adjust_score(
    payload: dict[str, Any],
    *,
    caller_key: str,
    column_id: str,
    delta: int,
    round_number: int | None = None,
) -> None:
    _require_active(payload)
    member = _require_member(payload, caller_key)
    if find_column(payload, column_id) is None:
        raise ValueError("Player or team not found.")
    if not can_edit_column(payload, member, column_id):
        raise PermissionError("Host has locked score editing to your own column.")
    step = validate_int(delta, "Adjustment")
    target_round_num = round_number if round_number is not None else len(payload["rounds"])
    round_obj = _get_or_create_round(payload, target_round_num)
    preset = payload["preset"]
    existing = round_obj["scores"].get(column_id)

    if preset == "golf":
        current_raw = int(existing["rawScore"]) if existing else 0
        went_out = bool(existing.get("wentOut", False)) if existing else False
        round_obj["scores"][column_id] = {
            "rawScore": validate_int(current_raw + step, "Hole score"),
            "wentOut": went_out,
            "golfSetPenalty": 0,
            "value": current_raw + step,
        }
    elif preset == "hand_and_foot":
        base = int(existing.get("baseScore", 0)) if existing else 0
        cards = int(existing.get("cardScore", 0)) if existing else 0
        went_out = bool(existing.get("wentOut", False)) if existing else False
        new_cards = validate_int(cards + step, "Card score")
        round_obj["scores"][column_id] = {
            "baseScore": base,
            "cardScore": new_cards,
            "wentOut": went_out,
            "value": base + new_cards + (100 if went_out else 0),
        }
    else:
        current = int(existing["value"]) if existing else 0
        round_obj["scores"][column_id] = {
            "value": validate_int(current + step, "Round score")
        }

    recalculate_round(preset, round_obj)
    _touch(payload)


def shoot_moon(
    payload: dict[str, Any], *, caller_key: str, round_number: int, column_id: str
) -> None:
    _require_active(payload)
    if payload["preset"] != "hearts":
        raise ValueError("Shot the Moon is only available in Hearts.")
    member = _require_member(payload, caller_key)
    if find_column(payload, column_id) is None:
        raise ValueError("Player not found.")
    if payload["settings"].get("selfOnlyLock", False) and member["id"] != payload["hostMemberId"]:
        raise PermissionError("Host has locked score editing to your own column.")
    if len(payload["columns"]) < 2:
        raise ValueError("Add at least two players to record Shot the Moon.")

    round_obj = _get_or_create_round(payload, round_number)
    for col in payload["columns"]:
        if col["id"] == column_id:
            round_obj["scores"][col["id"]] = {"value": 0, "shotMoon": True}
        else:
            round_obj["scores"][col["id"]] = {"value": 26}
    recalculate_round("hearts", round_obj)
    _touch(payload)


def compute_standings(payload: dict[str, Any]) -> list[dict[str, Any]]:
    starting = int(payload["settings"].get("startingScore", 0))
    win_direction = payload["settings"]["winDirection"]
    totals: dict[str, int] = {}
    for col in payload["columns"]:
        total = starting + sum(
            int(round_obj["scores"][col["id"]]["value"])
            for round_obj in payload["rounds"]
            if col["id"] in round_obj["scores"]
        )
        totals[col["id"]] = total

    ordered_scores = sorted(
        set(totals.values()), reverse=(win_direction == "highest")
    )
    rank_for_score: dict[int, int] = {}
    current_rank = 1
    for score in ordered_scores:
        rank_for_score[score] = current_rank
        current_rank += sum(1 for val in totals.values() if val == score)

    standings = []
    for index, col in enumerate(payload["columns"]):
        total = totals[col["id"]]
        entry: dict[str, Any] = {
            "columnId": col["id"],
            "name": col["name"],
            "color": col["color"],
            "total": total,
            "rank": rank_for_score[total],
            "order": index,
        }
        if payload["preset"] == "hand_and_foot":
            entry["openingMeld"] = hand_and_foot_opening_meld(total)
            other_totals = [v for k, v in totals.items() if k != col["id"]]
            entry["catchUpDraw"] = bool(other_totals and max(other_totals) - total > 5000)
        standings.append(entry)
    return standings


def evaluate_end_condition(payload: dict[str, Any]) -> dict[str, Any]:
    if payload["status"] != "active" or not payload["columns"]:
        return {"met": False, "reason": None}

    column_ids = [col["id"] for col in payload["columns"]]
    settings = payload["settings"]
    round_limit = settings.get("roundLimit")
    target_score = settings.get("targetScore")
    round_label = settings.get("roundLabel", "Round")

    if round_limit is not None and len(payload["rounds"]) >= round_limit:
        final_round = payload["rounds"][round_limit - 1]
        if all(col_id in final_round["scores"] for col_id in column_ids):
            return {
                "met": True,
                "reason": f"All {round_limit} {round_label.lower()}s are scored.",
            }

    if target_score is not None:
        # Check once at least one complete round is scored (and the latest scored round is complete)
        scored_rounds = [r for r in payload["rounds"] if r["scores"]]
        if scored_rounds:
            latest = scored_rounds[-1]
            if all(col_id in latest["scores"] for col_id in column_ids):
                standings = compute_standings(payload)
                starting_score = int(settings.get("startingScore", 0))
                reached = (
                    any(item["total"] <= target_score for item in standings)
                    if target_score < starting_score
                    else any(item["total"] >= target_score for item in standings)
                )
                if reached:
                    return {
                        "met": True,
                        "reason": f"Target score of {target_score:,} reached.",
                    }

    return {"met": False, "reason": None}


def finish_game(payload: dict[str, Any], *, caller_key: str) -> list[dict[str, Any]]:
    """Lock the scoresheet and return normalized per-signed-in-user result records."""
    _require_active(payload)
    member = _require_member(payload, caller_key)
    if payload["settings"].get("selfOnlyLock", False) and member["id"] != payload["hostMemberId"]:
        raise PermissionError(
            "Only the lobby host can finish the game while self-only lock is enabled."
        )
    if not payload["columns"]:
        raise ValueError("Add at least one player before finishing.")

    standings = compute_standings(payload)
    winners = [item["columnId"] for item in standings if item["rank"] == 1]
    now = iso_utc(utcnow())
    payload["status"] = "finished"
    payload["winners"] = winners
    payload["finishedAt"] = now
    _touch(payload)

    standings_by_col = {item["columnId"]: item for item in standings}
    rounds_played = sum(1 for r in payload["rounds"] if r["scores"])
    member_by_id = {m["id"]: m for m in payload["members"]}
    player_count = len(payload["columns"])

    records: list[dict[str, Any]] = []
    seen_users: set[int] = set()
    for col in payload["columns"]:
        standing = standings_by_col[col["id"]]
        for member_id in col["memberIds"]:
            member = member_by_id.get(member_id)
            if not member:
                continue
            uid = member.get("accountId")
            if isinstance(uid, int) and uid > 0 and uid not in seen_users:
                seen_users.add(uid)
                records.append(
                    {
                        "lobby_id": payload["id"],
                        "user_id": uid,
                        "preset": payload["preset"],
                        "game_name": payload["title"],
                        "scoring_mode": payload["settings"]["scoringMode"],
                        "win_direction": payload["settings"]["winDirection"],
                        "final_score": standing["total"],
                        "rank": standing["rank"],
                        "won": standing["rank"] == 1,
                        "rounds_played": rounds_played,
                        "player_count": player_count,
                        "detail": {
                            "columnName": col["name"],
                            "code": payload["code"],
                        },
                    }
                )
    return records


def leave_lobby(payload: dict[str, Any], *, caller_key: str) -> None:
    """Explicitly leave the lobby. Closes the lobby once every joined member leaves."""
    _require_active(payload)
    member = _require_member(payload, caller_key)
    member_id = member["id"]

    # Check if the member's column has any scores
    has_scores = False
    member_col = next((col for col in payload["columns"] if member_id in col["memberIds"]), None)
    if member_col is not None:
        has_scores = any(member_col["id"] in r["scores"] for r in payload["rounds"])

    if payload["settings"]["scoringMode"] == "individual":
        if member_col is not None and not has_scores and len(payload["columns"]) > 1:
            payload["columns"] = [c for c in payload["columns"] if c["id"] != member_col["id"]]
            payload["members"] = [m for m in payload["members"] if m["id"] != member_id]
        else:
            # Keep column on the sheet as offline so recorded scores remain intact
            member["key"] = None
            member["accountId"] = None
            member["offline"] = True
    else:
        if member_col is not None and not has_scores:
            member_col["memberIds"] = [mid for mid in member_col["memberIds"] if mid != member_id]
            payload["members"] = [m for m in payload["members"] if m["id"] != member_id]
        else:
            member["key"] = None
            member["accountId"] = None
            member["offline"] = True

    active_members = [m for m in payload["members"] if m.get("key") is not None]
    if not active_members:
        payload["status"] = "closed"
        payload["closedReason"] = "all_left"
        payload["hostMemberId"] = ""
    elif payload["hostMemberId"] == member_id:
        payload["hostMemberId"] = active_members[0]["id"]

    _touch(payload)


def close_lobby(payload: dict[str, Any], *, caller_key: str) -> None:
    _require_active(payload)
    _require_host(payload, caller_key)
    payload["status"] = "closed"
    payload["closedReason"] = "host_closed"
    _touch(payload)


def project_lobby(payload: dict[str, Any], caller_key: str | None) -> dict[str, Any]:
    """Viewer-safe projection of a lobby (never leaks private member keys)."""
    caller = find_member_by_key(payload, caller_key)
    standings = compute_standings(payload)
    standings_by_col = {item["columnId"]: item for item in standings}
    member_by_id = {m["id"]: m for m in payload["members"]}
    column_ids = [c["id"] for c in payload["columns"]]

    columns_view = []
    for col in payload["columns"]:
        col_members = []
        for mid in col["memberIds"]:
            m = member_by_id.get(mid)
            if m:
                col_members.append(
                    {
                        "id": m["id"],
                        "name": m["name"],
                        "profileIcon": m.get("profileIcon", "user"),
                        "offline": bool(m.get("offline", False)),
                        "isHost": m["id"] == payload["hostMemberId"],
                        "isYou": caller is not None and m["id"] == caller["id"],
                        "signedIn": m.get("accountId") is not None,
                    }
                )
        standing = standings_by_col[col["id"]]
        columns_view.append(
            {
                "id": col["id"],
                "name": col["name"],
                "color": col["color"],
                "members": col_members,
                "total": standing["total"],
                "rank": standing["rank"],
                "canEdit": can_edit_column(payload, caller, col["id"]),
                "openingMeld": standing.get("openingMeld"),
                "catchUpDraw": standing.get("catchUpDraw", False),
            }
        )

    claimable_seats = [
        {
            "memberId": m["id"],
            "name": m["name"],
            "columnName": next(
                (c["name"] for c in payload["columns"] if m["id"] in c["memberIds"]),
                m["name"],
            ),
        }
        for m in payload["members"]
        if m.get("offline") and m.get("key") is None
    ]

    rounds_view = []
    for r in payload["rounds"]:
        round_item: dict[str, Any] = {
            "number": r["number"],
            "scores": copy.deepcopy(r["scores"]),
        }
        if payload["preset"] == "hearts":
            round_item["passDirection"] = hearts_pass_direction(r["number"], len(columns_view))
            round_item["warning"] = hearts_round_warning(r, column_ids)
        rounds_view.append(round_item)

    end_condition = evaluate_end_condition(payload)
    preset_spec = PRESETS.get(payload["preset"])

    return {
        "id": payload["id"],
        "code": payload["code"],
        "status": payload["status"],
        "closedReason": payload.get("closedReason"),
        "preset": payload["preset"],
        "presetLabel": preset_spec.label if preset_spec else payload["preset"],
        "title": payload["title"],
        "settings": copy.deepcopy(payload["settings"]),
        "revision": payload["revision"],
        "columns": columns_view,
        "rounds": rounds_view,
        "standings": standings,
        "winners": list(payload.get("winners", [])),
        "endCondition": end_condition,
        "claimableSeats": claimable_seats,
        "me": (
            {
                "memberId": caller["id"],
                "name": caller["name"],
                "isHost": caller["id"] == payload["hostMemberId"],
                "columnId": next(
                    (c["id"] for c in payload["columns"] if caller["id"] in c["memberIds"]),
                    None,
                ),
            }
            if caller is not None
            else None
        ),
        "activeMemberCount": sum(1 for m in payload["members"] if m.get("key") is not None),
        "createdAt": payload["createdAt"],
        "updatedAt": payload["updatedAt"],
        "finishedAt": payload.get("finishedAt"),
    }


def project_open_summary(payload: dict[str, Any], caller_key: str | None) -> dict[str, Any]:
    caller = find_member_by_key(payload, caller_key)
    preset_spec = PRESETS.get(payload["preset"])
    return {
        "id": payload["id"],
        "code": payload["code"],
        "preset": payload["preset"],
        "presetLabel": preset_spec.label if preset_spec else payload["preset"],
        "title": payload["title"],
        "scoringMode": payload["settings"]["scoringMode"],
        "playerCount": len(payload["columns"]),
        "roundCount": len(payload["rounds"]),
        "roundLabel": payload["settings"].get("roundLabel", "Round"),
        "isHost": caller is not None and caller["id"] == payload["hostMemberId"],
        "updatedAt": payload["updatedAt"],
    }
