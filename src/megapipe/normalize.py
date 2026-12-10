"""Canonical form for accepted records.

A batch is expected to arrive already clean, so this stage only annotates each
record with the extra fields later stages read: a family label, a size tier, an
aspect label and a fingerprint.  The order of the batch is kept as it arrived,
which keeps intake and filing working on the same sequence.

One unit is charged per accepted record handed in.
"""

from __future__ import annotations

import hashlib
from math import gcd

from . import Meter

FAMILY = {"mp4": "iso", "mkv": "matroska", "mov": "quicktime", "webm": "webm"}

FAMILY_NAMES = ("iso", "matroska", "quicktime", "webm")

TIER_EDGES = (
    (3840 * 2160, 0),
    (1920 * 1080, 1),
    (1280 * 720, 2),
    (640 * 360, 3),
)

TIER_NAMES = (0, 1, 2, 3, 4)

ASPECTS = ("16:9", "4:3", "9:16", "1:1", "other")

_IDENTITY = ("asset", "container", "width", "height", "kbps", "ms")


def tier_of(width, height):
    """Size tier, zero for the largest frames and four for the smallest."""
    pixels = width * height
    for edge, tier in TIER_EDGES:
        if pixels >= edge:
            return tier
    return 4


def aspect_of(width, height):
    """Reduced aspect label for a frame size."""
    if width <= 0 or height <= 0:
        return "other"
    divisor = gcd(width, height)
    w = width // divisor
    h = height // divisor
    if w == 16 and h == 9:
        return "16:9"
    if w == 4 and h == 3:
        return "4:3"
    if w == 9 and h == 16:
        return "9:16"
    if w == 1 and h == 1:
        return "1:1"
    return "other"


def fingerprint(record):
    """Short stable identifier for the identifying fields of a record."""
    text = "|".join(str(record[name]) for name in _IDENTITY)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def decorate(record):
    """Return a copy of ``record`` carrying the derived fields."""
    out = dict(record)
    out["fingerprint"] = fingerprint(out)
    out["family"] = FAMILY[out["container"]]
    out["tier"] = tier_of(out["width"], out["height"])
    out["aspect"] = aspect_of(out["width"], out["height"])
    return out


def apply(records, meter=None):
    """Canonicalise a batch.

    Returns ``(records, stats)`` where ``stats["duplicates"]`` counts the records
    dropped because an identical one came earlier.  Identifiers are reassigned
    over the canonical order starting at zero.
    """
    meter = meter if meter is not None else Meter()
    seen = set()
    kept = []
    duplicates = 0
    for record in records:
        row = decorate(record)
        key = row["fingerprint"]
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        kept.append(row)
    kept.sort(key=lambda row: (row["fingerprint"], row["asset"]))
    for position, row in enumerate(kept):
        row["id"] = position
    return kept, {"duplicates": duplicates}

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Labels and diagnostics.
# --------------------------------------------------------------------------- #

TIER_LABELS = {0: "uhd", 1: "hd", 2: "sd", 3: "low", 4: "tiny"}

ASPECT_LABELS = {name: name for name in ASPECTS}


def describe():
    """The canonical shape this stage produces."""
    return {
        "identity": tuple(_IDENTITY),
        "families": tuple(FAMILY_NAMES),
        "family_of": dict(FAMILY),
        "tiers": tuple(TIER_NAMES),
        "tier_labels": dict(TIER_LABELS),
        "aspects": tuple(ASPECTS),
        "derived": ("fingerprint", "family", "tier", "aspect"),
    }


def identity_of(record):
    """The identifying fields of a record, as a tuple."""
    return tuple(record[name] for name in _IDENTITY)


def identity_text(record):
    """The identifying fields rendered the way the fingerprint reads them."""
    return "|".join(str(record[name]) for name in _IDENTITY)


def tier_label(tier):
    """Human readable label for a size tier."""
    return TIER_LABELS.get(int(tier), "unknown")


def tier_histogram(records):
    """How many records sit in each size tier."""
    counts = {tier: 0 for tier in TIER_NAMES}
    for record in records:
        counts[record["tier"]] = counts.get(record["tier"], 0) + 1
    return counts


def family_histogram(records):
    """How many records belong to each container family."""
    counts = {name: 0 for name in FAMILY_NAMES}
    for record in records:
        name = record["family"]
        counts[name] = counts.get(name, 0) + 1
    return counts


def aspect_histogram(records):
    """How many records carry each aspect label."""
    counts = {name: 0 for name in ASPECTS}
    for record in records:
        name = record["aspect"]
        counts[name] = counts.get(name, 0) + 1
    return counts


def fingerprints(records):
    """Fingerprints in batch order, useful when two batches are compared."""
    return [record["fingerprint"] for record in records]


def unique_fingerprints(records):
    """Distinct fingerprints in first seen order."""
    seen = []
    known = set()
    for record in records:
        key = record["fingerprint"]
        if key in known:
            continue
        known.add(key)
        seen.append(key)
    return seen
