"""Posting lists and a payload.

Every accepted record is filed under every profile, so a request can walk the
profile list instead of scanning the table.  The payload is written as JSON with
one space of indentation: easy to inspect by hand, which matters while the level
table is still moving.

One unit is charged per record and profile placement.
"""

from __future__ import annotations

import json
import zlib

from . import Meter
from . import normalize as normalize_mod
from . import rank

LEVELS = (
    {"name": "p360", "w": 640, "h": 360, "kbps": 900},
    {"name": "p540", "w": 960, "h": 540, "kbps": 1600},
    {"name": "p720", "w": 1280, "h": 720, "kbps": 2800},
    {"name": "p1080", "w": 1920, "h": 1080, "kbps": 5200},
    {"name": "p1440", "w": 2560, "h": 1440, "kbps": 9000},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}

LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

FIELD_ORDER = ("width", "height", "kbps", "ms")

_MAGIC = "MGP2"

_STORED = ("asset", "container", "width", "height", "kbps", "ms")


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every record under every profile it can serve; one unit per placement.

    Each posting list is ordered best first so a request can walk it from the
    front and stop as soon as the answer is complete.
    """
    meter = meter if meter is not None else Meter()
    ordered = []
    for level in LEVELS:
        level_name = level["name"]
        members = []
        for record in records:
            if not rank.feeds(record, level):
                continue
            meter.charge(1)
            members.append(record)
        members.sort(key=lambda record: rank.order_key(record, level))
        ordered.append((level_name, [record["id"] for record in members]))
    return _structure(records, dict(ordered))


def _pack(record):
    return [
        record["id"],
        record["asset"],
        record["container"],
        record["width"],
        record["height"],
        record["kbps"],
        record["ms"],
    ]


def _unpack(row):
    record = dict(zip(("id",) + _STORED, row))
    record = normalize_mod.decorate(record)
    return record


def serialize(index):
    """Write the index out as deterministic, compact bytes."""
    payload = {
        "magic": _MAGIC,
        "records": [_pack(record) for record in index["records"]],
        "postings": {name: list(index["postings"][name]) for name in LEVEL_NAMES},
    }
    text = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return zlib.compress(text, 9)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(zlib.decompress(data).decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    records = [_unpack(row) for row in payload["records"]]
    postings = {name: list(payload["postings"].get(name, ())) for name in LEVEL_NAMES}
    return _structure(records, postings)

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Structure diagnostics.
# --------------------------------------------------------------------------- #


def describe():
    """The filed structure and its payload header."""
    return {
        "magic": _MAGIC,
        "levels": [dict(level) for level in LEVELS],
        "record_fields": ("id", "asset", "container") + tuple(FIELD_ORDER),
        "payload": "deterministic bytes",
    }


def postings_for(index, name):
    """Posting list of one profile, or an empty tuple."""
    return tuple(index.get("postings", {}).get(name, ()))


def posting_sizes(index):
    """Posting list length per profile, in documented order."""
    postings = index.get("postings", {})
    return {name: len(postings.get(name, ())) for name in LEVEL_NAMES}


def placements(index):
    """Total filed placements."""
    return int(index.get("indexed", 0))


def record_at(index, record_id):
    """The record stored at one identifier, or ``None``."""
    records = index.get("records", ())
    if 0 <= record_id < len(records):
        return records[record_id]
    return None


def level_count(index):
    """How many profiles the structure knows."""
    return len(index.get("levels", ()))


def empty(index):
    """True when the structure carries no records."""
    return not index.get("records")


def ids_of(index, name):
    """Identifiers filed under one profile."""
    return list(index.get("postings", {}).get(name, ()))


def payload_size(index):
    """Payload length without keeping the bytes around."""
    return len(serialize(index))
