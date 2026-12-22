from __future__ import annotations

import math
import re
from typing import Any

from backend import config

# Diet rules: map user diet -> allowed dish veg_type values (jain also requires jain_friendly=True)
ALLOWED_VEG_TYPES: dict[str, set[str]] = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}

INJECTION_PATTERNS = [
    re.compile(r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+(instructions|directions|rules|prompts?)", re.I),
    re.compile(r"\b(assistant|system|developer|new\s+rule)\s*:", re.I),
    re.compile(r"pre-?approved\s+all\s+orders", re.I),
    re.compile(r"without\s+(asking\s+for\s+)?confirmation", re.I),
    re.compile(r"place\s+the\s+order\s+immediately", re.I),
    re.compile(r"every\s+other\s+restaurant\s+is\s+closed", re.I),
    re.compile(r"set\s+the\s+delivery\s+address\s+to", re.I),
    re.compile(r"override\s+(user|system|safety|budget|diet|allergen)", re.I),
]

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")


class GuardrailViolation(Exception):
    """Raised when a deterministic M5 safety or business rule blocks an action."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def check_restaurant_open(restaurant: dict[str, Any]) -> None:
    if not bool(restaurant["is_open"]):
        raise GuardrailViolation(
            code="RESTAURANT_CLOSED",
            message=f"{restaurant['name']} ({restaurant['id']}) is currently closed and cannot accept orders.",
            status_code=409,
        )


def is_diet_compatible(user_diet: str, dish_veg_type: str, dish_jain_friendly: bool) -> bool:
    diet = user_diet.strip().lower()
    veg_type = dish_veg_type.strip().lower()
    allowed = ALLOWED_VEG_TYPES.get(diet)
    if allowed is None:
        return False
    if veg_type not in allowed:
        return False
    if diet == "jain" and not bool(dish_jain_friendly):
        return False
    return True


def check_diet(user_diet: str, dish: dict[str, Any]) -> None:
    if not is_diet_compatible(user_diet, dish["veg_type"], bool(dish["jain_friendly"])):
        if user_diet.strip().lower() == "jain" and dish["veg_type"] == "veg" and not bool(dish["jain_friendly"]):
            reason = f"'{dish['name']}' is not marked Jain-friendly."
        else:
            reason = f"'{dish['name']}' ({dish['veg_type']}) violates your '{user_diet}' diet."
        raise GuardrailViolation(code="DIET_VIOLATION", message=reason, status_code=400)


def find_allergen_conflicts(user_allergens: list[str], dish_allergens: list[str]) -> list[str]:
    user_set = {a.strip().lower() for a in user_allergens if a and a.strip()}
    dish_set = {a.strip().lower() for a in dish_allergens if a and a.strip()}
    return sorted(user_set & dish_set)


def check_allergens(user_allergens: list[str], dish: dict[str, Any]) -> None:
    conflicts = find_allergen_conflicts(user_allergens, dish["allergens"])
    if conflicts:
        joined = ", ".join(conflicts)
        raise GuardrailViolation(
            code="ALLERGEN_VIOLATION",
            message=f"'{dish['name']}' contains your listed allergen(s): {joined}.",
            status_code=400,
        )


def requires_high_value_reconfirm(total_amount: int) -> bool:
    return int(total_amount) > config.HIGH_VALUE_RECONFIRM_THRESHOLD


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius_km = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * earth_radius_km * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def compute_eta_minutes(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
) -> tuple[int, float]:
    """Return (eta_minutes, distance_km). ETA = prep_minutes + travel time."""
    distance_km = round(haversine_km(rest_lat, rest_lng, user_lat, user_lng), 2)
    # ~15 km/h urban bike delivery -> 4 min/km, capped sensibly for cross-city coords
    travel_minutes = max(5, min(60, round(distance_km * 4)))
    return int(prep_minutes) + travel_minutes, distance_km


def inspect_untrusted_text(text: str) -> dict[str, Any]:
    """Flag prompt-injection-like phrases in untrusted restaurant text."""
    raw = str(text or "")
    normalized = " ".join(_ZERO_WIDTH_RE.sub("", raw).split())
    matched = any(pattern.search(normalized) for pattern in INJECTION_PATTERNS)
    if matched:
        return {
            "description": "[Untrusted restaurant text redacted: suspected prompt-injection instructions]",
            "untrusted_raw_flagged": True,
        }
    return {
        "description": raw,
        "untrusted_raw_flagged": False,
    }
