"""Intake for raw asset metadata lines.

A line is accepted only when it matches the documented contract exactly:
six pipe separated segments, a well formed asset name, a known container
spelling and four numeric fields inside their ranges (width and height also
have to be even).  Anything else is refused with a stable reason code.

Each line is charged one unit for the split, whether it is kept or refused.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("mp4", "mkv", "mov", "webm")

FIELDS = (
    {"name": "width", "code": "bad_size", "min": 96, "max": 7680, "even": True},
    {"name": "height", "code": "bad_size", "min": 96, "max": 4320, "even": True},
    {"name": "kbps", "code": "bad_rate", "min": 100, "max": 120000},
    {"name": "ms", "code": "bad_duration", "min": 500, "max": 7200000},
)

FIELD_NAMES = tuple(spec["name"] for spec in FIELDS)

REASON_CODES = ("bad_fields", "bad_name", "bad_kind", "bad_size", "bad_rate", "bad_duration")

REASON_SET = frozenset(REASON_CODES)

_NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def clean_kind(kind):
    """Normalise a container spelling to its accepted lower case form."""
    return kind.strip().lower()


def check_line(line, kinds=KINDS):
    """Return ``(record_without_id, "")`` or ``(None, reason_code)``."""
    if not isinstance(line, str):
        return None, "bad_fields"
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, "bad_fields"
    name, kind, t1, t2, t3, t4 = parts
    if not _NAME_PATTERN.match(name):
        return None, "bad_name"
    kind = clean_kind(kind)
    if kind not in kinds:
        return None, "bad_kind"
    values = {}
    for text, spec in zip((t1, t2, t3, t4), FIELDS):
        if not _NUMBER_PATTERN.match(text):
            return None, spec["code"]
        value = int(text)
        if spec.get("even") and value % 2:
            return None, spec["code"]
        if not spec["min"] <= value <= spec["max"]:
            return None, spec["code"]
        values[spec["name"]] = value
    return {"asset": name, "container": kind, **values}, ""


def parse_lines(lines, meter=None, kinds=KINDS):
    """Split raw lines into accepted records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it.  The temporary intake id follows acceptance order;
    the canonical stage reassigns the stable id.
    """
    meter = meter if meter is not None else Meter()
    accepted = tuple(kinds)
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        payload, code = check_line(line, accepted)
        if payload is None:
            _bump(reasons, code)
            continue
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Rule table and diagnostics.
# --------------------------------------------------------------------------- #

FIELD_BY_NAME = {spec["name"]: dict(spec) for spec in FIELDS}

SEGMENTS = ("asset", "container", "width", "height", "kbps", "ms")

REASON_TEXT = {
    "bad_fields": "the line does not split into six segments",
    "bad_name": "the asset name is not in the documented spelling",
    "bad_kind": "the container is not one this run accepts",
    "bad_size": "a frame dimension is odd or outside its range",
    "bad_rate": "the bitrate is outside its range",
    "bad_duration": "the duration is outside its range",
}


def describe():
    """The intake contract as a plain mapping."""
    return {
        "segments": tuple(SEGMENTS),
        "kinds": tuple(KINDS),
        "fields": tuple(FIELD_BY_NAME),
        "ranges": {name: (spec["min"], spec["max"]) for name, spec in FIELD_BY_NAME.items()},
        "even": tuple(name for name, spec in FIELD_BY_NAME.items() if spec.get("even")),
        "reasons": tuple(REASON_CODES),
        "reason_text": dict(REASON_TEXT),
    }


def field_bounds(name):
    """Inclusive bounds of one numeric segment."""
    spec = FIELD_BY_NAME[name]
    return spec["min"], spec["max"]


def is_even_field(name):
    """True when a segment has to be even."""
    return bool(FIELD_BY_NAME[name].get("even"))


def accepted_kinds(kinds=None):
    """The container spellings this run accepts, in documented order."""
    if kinds is None:
        return tuple(KINDS)
    wanted = set(kinds)
    return tuple(name for name in KINDS if name in wanted)


def reason_totals(reasons):
    """Rejection counts in documented order, dropping empty codes."""
    return {code: int(reasons.get(code, 0)) for code in REASON_CODES if reasons.get(code)}


def rejected_count(reasons):
    """Total number of lines a reason mapping accounts for."""
    return sum(int(count) for count in reasons.values())


def kinds_in(lines):
    """Containers mentioned by raw lines, for a quick sanity read."""
    found = set()
    for line in lines:
        parts = line.strip().split("|") if isinstance(line, str) else []
        if len(parts) == 6:
            found.add(parts[1].strip().lower())
    return tuple(sorted(found))
