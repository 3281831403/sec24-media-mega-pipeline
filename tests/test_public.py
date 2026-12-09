"""Public checks for sec24-media-mega-pipeline.

The batch is generated deterministically here, so a failure is reproducible.
Nothing in this file measures a budget: it pins the contract the counted targets
are built on, namely what a batch reports about itself, what a hit looks like,
how the score floor and the limit narrow a result, that the payload round-trips
and that the summary carries the documented fields.
"""

from __future__ import annotations

import json
import random
import re

from megapipe import cache, config, index, pipeline, query

KINDS = ("mp4", "mkv", "mov", "webm")
FIELDS = (
    ("width", 96, 7680, True),
    ("height", 96, 4320, True),
    ("kbps", 100, 120000, False),
    ("ms", 500, 7200000, False),
)
LEVELS = index.LEVELS
LEVEL_BY_NAME = index.LEVEL_BY_NAME
SCORE_MAX = 1000
FAMILY = {"mp4": "iso", "mkv": "matroska", "mov": "quicktime", "webm": "webm"}
TIER_EDGES = ((3840 * 2160, 0), (1920 * 1080, 1), (1280 * 720, 2), (640 * 360, 3))

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")

GEOMETRIES = (
    (3840, 2160), (2560, 1440), (1920, 1080), (1440, 1080), (1280, 720),
    (1024, 768), (960, 540), (800, 600), (720, 1280), (640, 360),
    (512, 512), (480, 270), (320, 180),
)
RATES = (150, 300, 500, 900, 1500, 2500, 4000, 7000, 12000, 24000, 60000)
DURATIONS = (2000, 5000, 12000, 30000, 90000, 300000, 900000, 3000000)


def make_lines(seed, n):
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        width, height = rng.choice(GEOMETRIES)
        kind = rng.choice(KINDS)
        if rng.random() < 0.15:
            kind = kind.upper()
        lines.append(
            "a%04d|%s|%d|%d|%d|%d"
            % (position + 1, kind, width, height, rng.choice(RATES), rng.choice(DURATIONS))
        )
    return lines


def bad_lines():
    return [
        "not-a-line",
        "a0001|mp4|1920|1080|8000",
        "a0001|mp4|1920|1080|8000|120000|extra",
        "",
        "A0001|mp4|1920|1080|8000|120000",
        "0001|mp4|1920|1080|8000|120000",
        "a|mp4|1920|1080|8000|120000",
        "a0001|avi|1920|1080|8000|120000",
        "a0001||1920|1080|8000|120000",
        "a0001|mp4x|1920|1080|8000|120000",
        "a0001|mp4|1921|1080|8000|120000",
        "a0001|mp4|1920|1081|8000|120000",
        "a0001|mp4|0|1080|8000|120000",
        "a0001|mp4|1920|99999|8000|120000",
        "a0001|mp4|abcdef|1080|8000|120000",
        "a0001|mp4|1920|1080|50|120000",
        "a0001|mp4|1920|1080|200000|120000",
        "a0001|mp4|1920|1080|8000|200",
        "a0001|mp4|1920|1080|8000|8000000",
        "a0001|mp4|1920|1080|8000|1s",
    ]


BOUNDARY_LINES = [
    "e001|mp4|128|128|100|500",
    "e002|mkv|7680|4320|120000|7200000",
    "e003|mov|640|360|100|120000",
    "e004|webm|1920|1080|120000|900000",
]


def FLOORS():
    return (0, 60, 120, 180, 240, 300, 360, 420, 480, 540, 600, 700)


def make_requests(seed, n, limits=(1, 2, 3, 5, 8, 12, 20)):
    rng = random.Random(seed)
    specs = []
    seen = set()
    while len(specs) < n:
        spec = {
            "profile": rng.choice([level["name"] for level in LEVELS]),
            "min_score": rng.choice(FLOORS()),
            "limit": rng.choice(limits),
        }
        key = (spec["profile"], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        specs.append(spec)
    return specs


def parse_reference(lines):
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        name, kind, t1, t2, t3, t4 = parts
        if not NAME_PATTERN.match(name):
            continue
        kind = kind.strip().lower()
        if kind not in KINDS:
            continue
        values = {}
        refused = False
        for text, (field, low, high, even) in zip((t1, t2, t3, t4), FIELDS):
            if not NUMBER_PATTERN.match(text):
                refused = True
                break
            value = int(text)
            if even and value % 2:
                refused = True
                break
            if not low <= value <= high:
                refused = True
                break
            values[field] = value
        if refused:
            continue
        record = {"asset": name, "container": kind}
        record.update(values)
        records.append(record)
    return records


def ref_fingerprint(record):
    text = "|".join(str(record[name]) for name in ("asset", "container", "width", "height", "kbps", "ms"))
    import hashlib

    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def ref_tier(record):
    pixels = record["width"] * record["height"]
    for edge, tier in TIER_EDGES:
        if pixels >= edge:
            return tier
    return 4


def canonical(records):
    seen = set()
    kept = []
    for record in records:
        row = dict(record)
        row["fingerprint"] = ref_fingerprint(row)
        row["family"] = FAMILY[row["container"]]
        row["tier"] = ref_tier(row)
        if row["fingerprint"] in seen:
            continue
        seen.add(row["fingerprint"])
        kept.append(row)
    kept.sort(key=lambda row: (row["fingerprint"], row["asset"]))
    for position, row in enumerate(kept):
        row["id"] = position
    return kept


def ref_feeds(record, level):
    return record["width"] >= level["w"] and record["height"] >= level["h"]


def ref_score(record, level):
    if not ref_feeds(record, level):
        return 0
    size_part = 120 + 70 * (4 - record["tier"])
    rate = record["kbps"] if record["kbps"] < level["kbps"] else level["kbps"]
    rate_part = (rate * 1000) // level["kbps"] // 2
    duration_part = record["ms"] // 60000
    if duration_part > 60:
        duration_part = 60
    return max(0, min(1000, size_part + rate_part + duration_part))


def reference_hits(records, spec):
    level = LEVEL_BY_NAME[spec["profile"]]
    rows = []
    for record in records:
        if not ref_feeds(record, level):
            continue
        score = ref_score(record, level)
        if score < spec["min_score"]:
            continue
        rows.append((score, record))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["asset"], pair[1]["fingerprint"]))
    return [
        {"id": record["asset"], "profile": level["name"], "score": score,
         "kbps": record["kbps"], "tier": record["tier"]}
        for score, record in rows[: spec["limit"]]
    ]


def expected_indexed(records):
    return sum(1 for record in records for level in LEVELS if ref_feeds(record, level))


def ids(hits):
    return [hit["id"] for hit in hits]


def tuples(hits):
    return [(hit["id"], hit["profile"], hit["score"], hit["kbps"], hit["tier"]) for hit in hits]


def test_batch_counts_and_reject_reasons():
    lines = make_lines(11, 240) + bad_lines() + BOUNDARY_LINES
    records = canonical(parse_reference(lines))
    state = pipeline.build(lines, config={"version": 2, "capacity": 8})
    report = pipeline.summarize(state)
    assert report["assets"] == len(records) == 244
    assert report["ingested"] == 240 + len(BOUNDARY_LINES)
    assert report["rejected"] == len(bad_lines())
    assert report["duplicates"] == 0
    assert report["total"] == len(lines)
    assert report["indexed"] == expected_indexed(records)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())
    assert set(report["reject_reasons"]) <= {
        "bad_fields", "bad_name", "bad_kind", "bad_size", "bad_rate", "bad_duration"
    }
    top = report["top_containers"]
    assert top and all(isinstance(entry, list) and len(entry) == 2 for entry in top)
    counts = [entry[1] for entry in top]
    assert counts == sorted(counts, reverse=True)


def test_request_shape_and_exact_order():
    lines = make_lines(12, 200)
    records = canonical(parse_reference(lines))
    state = pipeline.build(lines, config={"version": 2, "capacity": 8})
    spec = {"profile": "p540", "min_score": 240, "limit": 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and len(hits) == 5
    for hit in hits:
        assert set(hit) == {"id", "profile", "score", "kbps", "tier"}
        assert isinstance(hit["id"], str)
        assert hit["profile"] == spec["profile"]
        for field in ("score", "kbps", "tier"):
            assert isinstance(hit[field], int) and not isinstance(hit[field], bool)
    order = [(-hit["score"], hit["id"]) for hit in hits]
    assert order == sorted(order)
    assert tuples(hits) == tuples(reference_hits(records, spec))


def test_score_floor_and_boundary_answers():
    lines = make_lines(13, 200) + BOUNDARY_LINES
    records = canonical(parse_reference(lines))
    state = pipeline.build(lines, config={"version": 2, "capacity": 8})
    for floor in (0, 120, 300, 540, 700, 900):
        for limit in (1, 3, 8):
            spec = {"profile": "p720", "min_score": floor, "limit": limit}
            answer = pipeline.plan(state, spec)
            assert answer["ok"] is True
            assert ids(answer["hits"]) == ids(reference_hits(records, spec)), spec
            for hit in answer["hits"]:
                assert hit["score"] >= floor
                assert hit["score"] <= SCORE_MAX
    for level in LEVELS:
        spec = {"profile": level["name"], "min_score": 0, "limit": 50}
        assert tuples(pipeline.plan(state, spec)["hits"]) == tuples(reference_hits(records, spec))


def test_payload_roundtrips_and_answers():
    lines = make_lines(14, 200) + bad_lines()
    records = canonical(parse_reference(lines))
    state = pipeline.build(lines, config={"version": 2, "capacity": 8})
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    assert restored["indexed"] == expected_indexed(records)
    for spec in make_requests(15, 12):
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert from_copy == reference_hits(records, spec), spec
        assert from_copy == pipeline.plan(state, spec)["hits"], spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(16, 160) + bad_lines()[:6]
    state = pipeline.build(lines, config={"version": 2, "capacity": 8})
    assert pipeline.plan(state, {"profile": "p540", "min_score": 240, "limit": 5})["ok"] is True
    assert pipeline.plan(state, {"profile": "bad", "min_score": 240, "limit": 5})["ok"] is False
    report = pipeline.summarize(state)
    expected = {
        "assets", "ingested", "duplicates", "rejected", "reject_reasons", "total",
        "indexed", "plans", "candidates", "cache_hits", "cache_misses",
        "top_containers", "audit_events", "audit_digest", "version",
    }
    assert set(report) == expected
    assert report["version"] == "2"
    assert report["plans"] == 1
    assert report["assets"] == 160
    assert report["total"] == len(lines)
    assert report["assets"] + report["duplicates"] + report["rejected"] == len(lines)
    assert report["audit_events"] == 3
    assert len(report["audit_digest"]) == 16
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert rendered == json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert config.resolve()["version"] == 2