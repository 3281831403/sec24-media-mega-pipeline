"""Request validation and answer assembly.

A request is accepted only when it is a mapping carrying exactly the three
documented keys with values of the documented types and inside their bands:
a known profile, an integer score floor in 0..1000 and an integer limit in
1..limit_max.  Anything else is refused with a stable reason.

Assembly walks the posting list of the requested profile instead of scanning
the table, scores every candidate it needs and caches the ordered list per
profile and limit; the floor is applied on every read.  One unit is charged
per record examined, and a cache hit charges nothing.
"""

from __future__ import annotations

from . import Meter
from . import rank

SCORE_MAX = rank.SCORE_MAX
LIMIT_MAX = 50

_FIELDS = ("profile", "min_score", "limit")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec, limit_max=LIMIT_MAX):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    if not isinstance(spec["profile"], str) or spec["profile"] not in rank.LEVEL_BY_NAME:
        return False, "bad_profile"
    if not _is_int(spec["min_score"]) or not 0 <= spec["min_score"] <= SCORE_MAX:
        return False, "bad_floor"
    if not _is_int(spec["limit"]) or not 1 <= spec["limit"] <= limit_max:
        return False, "bad_limit"
    return True, ""


def make_hit(record, profile, score):
    """The public hit shape for one record at one profile."""
    return {
        "id": record["asset"],
        "profile": profile,
        "score": score,
        "kbps": record["kbps"],
        "tier": record["tier"],
    }


def run(index, store, spec, meter=None):
    """Assemble the hits for a validated request.

    The cache stores, per profile and limit, the ordered candidate list
    trimmed to that limit; the floor narrows a copy of it on every read.
    """
    meter = meter if meter is not None else Meter()
    name = spec["profile"]
    limit = spec["limit"]
    floor = spec["min_score"]
    level = rank.LEVEL_BY_NAME[name]

    cached = store.get(spec)
    if cached is None:
        cached = []
        records = index["records"]
        for record_id in index["postings"][name][:limit]:
            meter.charge(1)
            record = records[record_id]
            cached.append(make_hit(record, name, rank.score_of(record, level)))
        cached.sort(key=lambda hit: (-hit["score"], hit["id"]))
        store.put(spec, cached)
    return [hit for hit in cached if hit["score"] >= floor]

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
