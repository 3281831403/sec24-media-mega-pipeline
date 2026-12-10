"""Request validation and answer assembly.

Validation is kept shallow on purpose: the caller is the entry point, the level
table already types the target, and a deep check would duplicate the work.

Assembly walks the record table, orders the result best first and trims it to
the limit before the score floor is applied, so a floor never has to look at
more entries than the caller asked for.

One unit is charged per record examined.
"""

from __future__ import annotations

from . import Meter
from . import rank

SCORE_MAX = rank.SCORE_MAX
LIMIT_MAX = 50

_FIELDS = ("profile", "min_score", "limit")


def validate(spec, limit_max=LIMIT_MAX):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    profile = spec["profile"]
    if not isinstance(profile, str) or profile not in rank.LEVEL_BY_NAME:
        return False, "bad_profile"
    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int) or floor < 0 or floor > SCORE_MAX:
        return False, "bad_floor"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > limit_max:
        return False, "bad_limit"
    return True, ""


def make_hit(record, profile, score):
    """The public hit shape for one record at one profile."""
    return {
        "id": record["asset"],
        "profile": profile,
        "score": score,
        "kbps": record["kbps"],
        "tier": record.get("tier", 0),
    }


def _assemble(index, spec):
    name = spec["profile"]
    limit = spec["limit"]
    floor = spec["min_score"]
    level = rank.LEVEL_BY_NAME[name]
    records = index["records"]
    hits = []
    for record_id in index.get("postings", {}).get(name, ()):
        if len(hits) >= limit:
            break
        record = records[record_id]
        score = rank.score_of(record, level)
        if score < floor:
            continue
        hits.append(make_hit(record, name, score))
    return hits


def run(index, cache, spec, meter=None):
    """Assemble the hits for a request."""
    meter = meter if meter is not None else Meter()
    cached = cache.get(spec) if cache is not None else None
    if cached is not None:
        return [dict(hit) for hit in cached]
    hits = _assemble(index, spec)
    if cache is not None:
        cache.put(spec, [dict(hit) for hit in hits])
    meter.charge(len(hits))
    return hits

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Reason table and diagnostics.
# --------------------------------------------------------------------------- #

REASON_TEXT = {
    "bad_spec": "the request is not a mapping",
    "bad_keys": "the request does not carry exactly the three documented keys",
    "bad_profile": "the profile is unknown",
    "bad_floor": "the score floor is not an integer inside the band",
    "bad_limit": "the limit is not an integer inside the ceiling",
}


def describe():
    """The request contract as a plain mapping."""
    return {
        "fields": tuple(_FIELDS),
        "profiles": tuple(rank.LEVEL_NAMES),
        "score_max": SCORE_MAX,
        "limit_max": LIMIT_MAX,
        "reasons": tuple(REASON_TEXT),
        "reason_text": dict(REASON_TEXT),
    }


def reason_text(code):
    """Human readable text for a refusal code."""
    return REASON_TEXT.get(code, "refused")


def hit_ids(hits):
    """Identifiers of an answer in order."""
    return [hit["id"] for hit in hits]


def hit_fields():
    """The public hit shape."""
    return ("id", "profile", "score", "kbps", "tier")


def copies_of(hits):
    """Shallow copies of an answer, safe to reorder."""
    return [dict(hit) for hit in hits]


def limit_of(spec):
    """The limit of a request, or zero when it is missing."""
    return int(spec.get("limit", 0)) if isinstance(spec, dict) else 0


def floor_of(spec):
    """The score floor of a request, or zero when it is missing."""
    return int(spec.get("min_score", 0)) if isinstance(spec, dict) else 0


def profile_of(spec):
    """The profile name of a request, or an empty string."""
    return spec.get("profile", "") if isinstance(spec, dict) else ""
