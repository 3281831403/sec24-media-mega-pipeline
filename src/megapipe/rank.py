"""Completeness scoring and result ordering.

A record feeds a profile when its frame is at least as wide and tall as the
profile asks for.  The completeness score is the sum of three integer parts:
a frame size part derived from the pixel volume tier, a bitrate part scaled
against the profile ceiling and a duration part in whole minutes capped at
sixty.  The result always lands inside the inclusive 0..1000 band.

Ordering is best score first; the asset name, then the fingerprint, break a
tie so every ordering is total and reproducible.
"""

from __future__ import annotations

from .normalize import TIER_EDGES

LEVELS = (
    {"name": "p360", "w": 640, "h": 360, "kbps": 900},
    {"name": "p540", "w": 960, "h": 540, "kbps": 1600},
    {"name": "p720", "w": 1280, "h": 720, "kbps": 2800},
    {"name": "p1080", "w": 1920, "h": 1080, "kbps": 5200},
    {"name": "p1440", "w": 2560, "h": 1440, "kbps": 9000},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}

LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000

BASE = 120

SIZE_STEP = 70

DURATION_CAP = 60

_DURATION_UNIT = 60000


def _tier_of(record):
    pixels = record["width"] * record["height"]
    for edge, tier in TIER_EDGES:
        if pixels >= edge:
            return tier
    return 4


def feeds(record, level):
    """True when this record can serve the profile at all."""
    return record["width"] >= level["w"] and record["height"] >= level["h"]


def score_of(record, level):
    """Completeness score in 0..1000 for one record at one profile."""
    if not feeds(record, level):
        return 0
    size_part = BASE + SIZE_STEP * (4 - record["tier"])
    rate = record["kbps"] if record["kbps"] < level["kbps"] else level["kbps"]
    rate_part = (rate * 1000) // level["kbps"] // 2
    duration_part = record["ms"] // _DURATION_UNIT
    if duration_part > DURATION_CAP:
        duration_part = DURATION_CAP
    return max(0, min(SCORE_MAX, size_part + rate_part + duration_part))


def order_key(record, level):
    """Sort key placing the best record first, with a total tie break."""
    return (-score_of(record, level), record["asset"], record["fingerprint"])

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Level table and diagnostics.
# --------------------------------------------------------------------------- #

LEVEL_BY_INDEX = {position: level for position, level in enumerate(LEVELS)}


def describe():
    """The scoring contract as a plain mapping."""
    return {
        "levels": [dict(level) for level in LEVELS],
        "names": tuple(LEVEL_NAMES),
        "score_max": SCORE_MAX,
        "parts": ("size", "rate", "duration"),
        "base": BASE,
        "size_step": SIZE_STEP,
        "duration_cap": DURATION_CAP,
        "duration_unit": _DURATION_UNIT,
    }


def level_of(name):
    """The profile record for a name, or ``None``."""
    return LEVEL_BY_NAME.get(name)


def level_names():
    """Profile names in documented order."""
    return tuple(LEVEL_NAMES)


def level_bounds(name):
    """Frame width and height a profile asks for."""
    level = LEVEL_BY_NAME[name]
    return level["w"], level["h"]


def level_rate(name):
    """Bitrate ceiling of a profile."""
    return LEVEL_BY_NAME[name]["kbps"]


def fits(record, level):
    """Frame dimensions of the record against the profile."""
    return record["width"] - level["w"], record["height"] - level["h"]


def levels_for(record):
    """Names of the profiles this record can serve."""
    return tuple(level["name"] for level in LEVELS if feeds(record, level))


def scores_for(record):
    """Score of one record at every profile, in documented order."""
    return {level["name"]: score_of(record, level) for level in LEVELS}


def best_level(record):
    """Profile name with the highest score for a record, or ``None``."""
    values = scores_for(record)
    if not values:
        return None
    return max(values, key=lambda key: (values[key], key))


def clamp(value):
    """Fold a score onto the documented band."""
    value = int(value)
    if value < 0:
        return 0
    if value > SCORE_MAX:
        return SCORE_MAX
    return value
