"""Preset definitions, validation, and smart-scoring helpers for Score."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PresetSpec:
    id: str
    label: str
    description: str
    locked: bool
    win_direction: str
    target_score: int | None
    round_limit: int | None
    starting_score: int
    allow_teams: bool
    default_scoring_mode: str
    round_label: str


PRESETS: dict[str, PresetSpec] = {
    "hearts": PresetSpec(
        id="hearts",
        label="Hearts",
        description="Lowest score wins · Plays to 100 · Pass tracker & Shot the Moon",
        locked=True,
        win_direction="lowest",
        target_score=100,
        round_limit=None,
        starting_score=0,
        allow_teams=False,
        default_scoring_mode="individual",
        round_label="Hand",
    ),
    "hand_and_foot": PresetSpec(
        id="hand_and_foot",
        label="Hand & Foot",
        description="Highest score wins · Plays to 10,000 · Base + Card + Went out (+100)",
        locked=True,
        win_direction="highest",
        target_score=10000,
        round_limit=None,
        starting_score=0,
        allow_teams=True,
        default_scoring_mode="teams",
        round_label="Round",
    ),
    "golf": PresetSpec(
        id="golf",
        label="Golf",
        description="Lowest score wins · 9 holes · Auto +10 when set after going out",
        locked=True,
        win_direction="lowest",
        target_score=None,
        round_limit=9,
        starting_score=0,
        allow_teams=False,
        default_scoring_mode="individual",
        round_label="Hole",
    ),
    "clear_the_deck": PresetSpec(
        id="clear_the_deck",
        label="Clear the Deck",
        description="Lowest score wins · Open-ended or custom round/point limit",
        locked=False,
        win_direction="lowest",
        target_score=None,
        round_limit=None,
        starting_score=0,
        allow_teams=False,
        default_scoring_mode="individual",
        round_label="Round",
    ),
    "bespoke": PresetSpec(
        id="bespoke",
        label="Custom",
        description="Build your own scoresheet with custom rules, target, or teams",
        locked=False,
        win_direction="highest",
        target_score=None,
        round_limit=None,
        starting_score=0,
        allow_teams=True,
        default_scoring_mode="individual",
        round_label="Round",
    ),
}

PRESET_ORDER = ("hearts", "hand_and_foot", "golf", "clear_the_deck", "bespoke")

COLUMN_COLORS = (
    "#c6a6b0",
    "#d2b477",
    "#8fb4a3",
    "#9ab0d4",
    "#d89b7e",
    "#b89bd4",
    "#9cc4c9",
    "#d4939c",
)


def list_presets() -> list[dict[str, Any]]:
    return [
        {
            "id": spec.id,
            "label": spec.label,
            "description": spec.description,
            "locked": spec.locked,
            "winDirection": spec.win_direction,
            "targetScore": spec.target_score,
            "roundLimit": spec.round_limit,
            "startingScore": spec.starting_score,
            "allowTeams": spec.allow_teams,
            "defaultScoringMode": spec.default_scoring_mode,
            "roundLabel": spec.round_label,
        }
        for spec in (PRESETS[key] for key in PRESET_ORDER)
    ]


def _parse_optional_int(value: Any, name: str, *, minimum: int, maximum: int) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number.")
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return value


def build_lobby_config(preset_id: str, raw: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if preset_id not in PRESETS:
        raise ValueError("Unknown game preset.")
    spec = PRESETS[preset_id]

    if preset_id == "bespoke":
        title = str(raw.get("title") or "").strip()
        if not title:
            raise ValueError("Enter a game name for a custom scoresheet.")
        if len(title) > 48:
            raise ValueError("Game name must be 48 characters or fewer.")
        win_direction = raw.get("winDirection", spec.win_direction)
        if win_direction not in ("highest", "lowest"):
            raise ValueError("Choose highest or lowest score wins.")
        scoring_mode = raw.get("scoringMode", spec.default_scoring_mode)
        if scoring_mode not in ("individual", "teams"):
            raise ValueError("Choose individual or team scoring.")
        target_score = _parse_optional_int(
            raw.get("targetScore"), "Target score", minimum=-1000000, maximum=1000000
        )
        round_limit = _parse_optional_int(
            raw.get("roundLimit"), "Round limit", minimum=1, maximum=100
        )
        starting_score = _parse_optional_int(
            raw.get("startingScore", 0), "Starting score", minimum=-100000, maximum=100000
        )
        if starting_score is None:
            starting_score = 0
        if target_score is not None and target_score == starting_score:
            raise ValueError("Target score must differ from starting score.")
        return title, {
            "winDirection": win_direction,
            "targetScore": target_score,
            "roundLimit": round_limit,
            "startingScore": starting_score,
            "scoringMode": scoring_mode,
            "roundLabel": spec.round_label,
            "lockedRules": False,
            "selfOnlyLock": bool(raw.get("selfOnlyLock", False)),
        }

    if preset_id == "clear_the_deck":
        target_score = _parse_optional_int(
            raw.get("targetScore"), "Point limit", minimum=1, maximum=100000
        )
        round_limit = _parse_optional_int(
            raw.get("roundLimit"), "Round limit", minimum=1, maximum=100
        )
        return spec.label, {
            "winDirection": spec.win_direction,
            "targetScore": target_score,
            "roundLimit": round_limit,
            "startingScore": spec.starting_score,
            "scoringMode": "individual",
            "roundLabel": spec.round_label,
            "lockedRules": False,
            "selfOnlyLock": bool(raw.get("selfOnlyLock", False)),
        }

    # Locked presets: Hearts, Golf, Hand & Foot
    scoring_mode = spec.default_scoring_mode
    if spec.allow_teams:
        requested_mode = raw.get("scoringMode", spec.default_scoring_mode)
        if requested_mode not in ("individual", "teams"):
            raise ValueError("Choose individual or team scoring.")
        scoring_mode = requested_mode

    return spec.label, {
        "winDirection": spec.win_direction,
        "targetScore": spec.target_score,
        "roundLimit": spec.round_limit,
        "startingScore": spec.starting_score,
        "scoringMode": scoring_mode,
        "roundLabel": spec.round_label,
        "lockedRules": True,
        "selfOnlyLock": bool(raw.get("selfOnlyLock", False)),
    }


def hearts_pass_direction(round_number: int, column_count: int) -> str:
    if column_count == 4:
        return ("Left", "Right", "Across", "Hold")[(round_number - 1) % 4]
    return ("Left", "Right", "Hold")[(round_number - 1) % 3]


def hand_and_foot_opening_meld(total_score: int) -> int:
    if total_score >= 6000:
        return 120
    if total_score > 3000:
        return 90
    return 50


def recalculate_round(preset_id: str, round_obj: dict[str, Any]) -> None:
    """Recompute derived values for a round (Golf went-out +10 set penalty, Hand & Foot totals)."""
    scores: dict[str, dict[str, Any]] = round_obj["scores"]

    if preset_id == "golf":
        went_out_id = next(
            (col_id for col_id, entry in scores.items() if entry.get("wentOut")),
            None,
        )
        for col_id, entry in scores.items():
            raw = int(entry["rawScore"])
            entry["rawScore"] = raw
            entry["golfSetPenalty"] = 0
            entry["value"] = raw
        if went_out_id is not None:
            went_out_entry = scores[went_out_id]
            others = [
                entry for col_id, entry in scores.items() if col_id != went_out_id
            ]
            if others and any(other["rawScore"] <= went_out_entry["rawScore"] for other in others):
                went_out_entry["golfSetPenalty"] = 10
                went_out_entry["value"] = went_out_entry["rawScore"] + 10
        return

    if preset_id == "hand_and_foot":
        for entry in scores.values():
            base = int(entry.get("baseScore", 0))
            cards = int(entry.get("cardScore", 0))
            went_out = bool(entry.get("wentOut", False))
            entry["baseScore"] = base
            entry["cardScore"] = cards
            entry["wentOut"] = went_out
            entry["value"] = base + cards + (100 if went_out else 0)
        return

    for entry in scores.values():
        entry["value"] = int(entry["value"])


def hearts_round_warning(round_obj: dict[str, Any], column_ids: list[str]) -> str | None:
    if len(column_ids) < 2:
        return None
    scores = round_obj["scores"]
    if not all(col_id in scores for col_id in column_ids):
        return None
    values = [int(scores[col_id]["value"]) for col_id in column_ids]
    total = sum(values)
    if total == 26:
        return None
    # Valid Shot-the-Moon hand: one player 0, all others 26
    if values.count(0) == 1 and values.count(26) == len(values) - 1:
        return None
    return f"Hand totals {total} pts (standard Hearts hand is 26)"
