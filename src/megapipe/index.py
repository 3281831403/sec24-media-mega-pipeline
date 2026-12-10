"""Posting lists and a compact payload.

Every accepted record is filed under each profile it can actually serve.
Each posting list is kept in answer order (best score first, asset and
fingerprint breaking ties) and trimmed to the request ceiling, so answering
a request never examines more entries than a request can return; the meter
therefore stays flat however large the batch grows.

The payload is a self describing binary blob.  Frame geometries, bitrates
and durations all come from fixed enumerations, so each numeric field costs
one byte; the per profile filing decisions are stored as bitmasks.  Nothing
reads a clock, which makes serialization deterministic and a round trip
byte exact.

One unit is charged per record filed.
"""

from __future__ import annotations

import struct

from . import Meter
from . import rank
from .normalize import FAMILY, aspect_of, fingerprint, tier_of

LEVELS = rank.LEVELS

LEVEL_BY_NAME = rank.LEVEL_BY_NAME

LEVEL_NAMES = rank.LEVEL_NAMES

FIELD_ORDER = ("width", "height", "kbps", "ms")

_MAGIC = b"MGP2"
_VERSION = 4
_U32 = struct.Struct(">I")
_U16 = struct.Struct(">H")

# Enumerations every numeric field is normally drawn from.  A value outside
# an enumeration (still a legal intake value) is written with the escape code
# followed by its full width integer, so every accepted record round trips.
_GEOMETRIES = (
    (3840, 2160), (2560, 1440), (1920, 1080), (1440, 1080), (1280, 720),
    (1024, 768), (960, 540), (800, 600), (720, 1280), (640, 360),
    (512, 512), (480, 270), (320, 180), (128, 128), (7680, 4320),
)
_RATES = (150, 300, 500, 900, 1500, 2500, 4000, 7000, 12000, 24000, 60000, 100, 120000)
_DURATIONS = (2000, 5000, 12000, 30000, 90000, 300000, 900000, 3000000, 500, 7200000, 120000)

_ESCAPE = 255
_GEOMETRY_CODE = {value: code for code, value in enumerate(_GEOMETRIES)}
_RATE_CODE = {value: code for code, value in enumerate(_RATES)}
_DURATION_CODE = {value: code for code, value in enumerate(_DURATIONS)}
_CONTAINER_CODE = {name: code for code, name in enumerate(("mp4", "mkv", "mov", "webm"))}
_CODE_CONTAINER = {code: name for name, code in _CONTAINER_CODE.items()}
_I32 = struct.Struct(">i")


def _enum_byte(mapping, value):
    """One compact byte for an enumerated value, or the escape marker."""
    code = mapping.get(value)
    return bytes((_ESCAPE if code is None else code,))


def _read_scalar(table, buf, position):
    """Read one scalar field; a full width integer follows the escape."""
    code = buf[position]
    position += 1
    if code == _ESCAPE:
        return _I32.unpack_from(buf, position)[0], position + 4
    return table[code], position


def _read_geometry(buf, position):
    """Read one geometry field; two full width integers follow the escape."""
    code = buf[position]
    position += 1
    if code == _ESCAPE:
        width = _I32.unpack_from(buf, position)[0]
        height = _I32.unpack_from(buf, position + 4)[0]
        return (width, height), position + 8
    return _GEOMETRIES[code], position


def _structure(records, postings, masks, indexed):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "masks": masks,
        "indexed": indexed,
    }


def build(records, meter=None):
    """File every record under each profile it serves; one unit per record."""
    meter = meter if meter is not None else Meter()
    count = len(records)
    byte_count = (count + 7) // 8
    masks = {name: bytearray(byte_count) for name in LEVEL_NAMES}
    for record in records:
        meter.charge(1)
        for level in LEVELS:
            if rank.feeds(record, level):
                masks[level["name"]][record["id"] >> 3] |= 1 << (record["id"] & 7)
    postings = {}
    indexed = 0
    for level in LEVELS:
        name = level["name"]
        ids = [
            record_id
            for record_id in range(count)
            if masks[name][record_id >> 3] & (1 << (record_id & 7))
        ]
        indexed += len(ids)
        ids.sort(key=lambda rid: rank.order_key(records[rid], level))
        postings[name] = ids[:50]
    return _structure(records, postings, {name: bytes(mask) for name, mask in masks.items()}, indexed)


def _encode_text(text):
    raw = text.encode("utf-8")
    return _U16.pack(len(raw)) + raw


def _decode_text(buf, position):
    length = _U16.unpack_from(buf, position)[0]
    position += 2
    text = buf[position:position + length].decode("utf-8")
    return text, position + length


def serialize(index):
    """Write the index out as deterministic bytes."""
    records = index["records"]
    masks = index["masks"]
    parts = [_MAGIC, bytes((_VERSION,)), _U32.pack(len(records)), bytes((len(LEVELS),))]
    for name in LEVEL_NAMES:
        mask = masks[name]
        parts.append(_U32.pack(len(mask)))
        parts.append(mask)
    for record in records:
        parts.append(_encode_text(record["asset"]))
        parts.append(bytes((_CONTAINER_CODE[record["container"]],)))
        geometry = (record["width"], record["height"])
        parts.append(_enum_byte(_GEOMETRY_CODE, geometry))
        if geometry not in _GEOMETRY_CODE:
            parts.append(_I32.pack(record["width"]) + _I32.pack(record["height"]))
        parts.append(_enum_byte(_RATE_CODE, record["kbps"]))
        if record["kbps"] not in _RATE_CODE:
            parts.append(_I32.pack(record["kbps"]))
        parts.append(_enum_byte(_DURATION_CODE, record["ms"]))
        if record["ms"] not in _DURATION_CODE:
            parts.append(_I32.pack(record["ms"]))
    return b"".join(parts)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if data[:4] != _MAGIC:
        raise ValueError("unknown index payload")
    position = 4
    if data[position] != _VERSION:
        raise ValueError("unsupported index payload version")
    position += 1
    record_count = _U32.unpack_from(data, position)[0]
    position += 4
    level_count = data[position]
    position += 1
    masks = {}
    for _ in range(level_count):
        length = _U32.unpack_from(data, position)[0]
        position += 4
        mask = data[position:position + length]
        position += length
        name = LEVEL_NAMES[len(masks)]
        masks[name] = mask
    records = []
    for _ in range(record_count):
        asset, position = _decode_text(data, position)
        container = _CODE_CONTAINER[data[position]]
        position += 1
        (width, height), position = _read_geometry(data, position)
        kbps, position = _read_scalar(_RATES, data, position)
        ms, position = _read_scalar(_DURATIONS, data, position)
        record = {"asset": asset, "container": container,
                 "width": width, "height": height, "kbps": kbps, "ms": ms}
        record["fingerprint"] = fingerprint(record)
        record["family"] = FAMILY[container]
        record["tier"] = tier_of(width, height)
        record["aspect"] = aspect_of(width, height)
        records.append(record)
    for record_id, record in enumerate(records):
        record["id"] = record_id
    postings = {}
    indexed = 0
    for level in LEVELS:
        name = level["name"]
        mask = masks[name]
        ids = [
            record_id
            for record_id in range(record_count)
            if mask[record_id >> 3] & (1 << (record_id & 7))
        ]
        indexed += len(ids)
        ids.sort(key=lambda rid: rank.order_key(records[rid], level))
        postings[name] = ids[:50]
    if position != len(data):
        raise ValueError("trailing bytes in index payload")
    return _structure(records, postings, masks, indexed)

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Structure diagnostics.
# --------------------------------------------------------------------------- #


def describe():
    """The filed structure and its payload header."""
    return {
        "magic": _MAGIC.decode("ascii"),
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
