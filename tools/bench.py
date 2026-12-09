"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
A measurement that raises is printed as ``ERR`` instead of stopping the run.
"""

from __future__ import annotations

import copy
import hashlib
import json
import random
import re
import sys
from math import gcd
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from megapipe import (  # noqa: E402
    Meter,
    audit,
    cache,
    config,
    index,
    ingest,
    migrate,
    normalize,
    pipeline,
    query,
    rank,
    replay,
)

KINDS = ("mp4", "mkv", "mov", "webm")
FIELDS = (
    ("width", 96, 7680, True),
    ("height", 96, 4320, True),
    ("kbps", 100, 120000, False),
    ("ms", 500, 7200000, False),
)
LEVELS = rank.LEVELS
LEVEL_BY_NAME = rank.LEVEL_BY_NAME
FAMILY = {"mp4": "iso", "mkv": "matroska", "mov": "quicktime", "webm": "webm"}
TIER_EDGES = ((3840 * 2160, 0), (1920 * 1080, 1), (1280 * 720, 2), (640 * 360, 3))

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")

GEOMETRIES = (
    (3840, 2160), (2560, 1440), (1920, 1080), (1440, 1080), (1280, 720),
    (1024, 768), (960, 540), (800, 600), (720, 1280), (640, 360),
    (512, 512), (480, 270), (320, 180),
)
SMALL = ((640, 360), (480, 270), (320, 180), (512, 512))
MID = ((1280, 720), (1024, 768), (960, 540), (800, 600))
BIG = ((1920, 1080), (2560, 1440), (3840, 2160), (1440, 1080), (720, 1280))
RATES = (150, 300, 500, 900, 1500, 2500, 4000, 7000, 12000, 24000, 60000)
DURATIONS = (2000, 5000, 12000, 30000, 90000, 300000, 900000, 3000000)
FLOORS = (0, 60, 120, 180, 240, 300, 360, 420, 480, 540, 600, 700)
LIMITS = (1, 2, 3, 5, 8, 12, 20)

CORPUS = 240
BAD = 24
DUPE = 12
REQUESTS = 48
CAPACITY = 8
SCALE10, BAD10, DUPE10 = 2400, 240, 120
SCALE20, BAD20, DUPE20 = 4800, 480, 240

ACC_MIN = 0.95
BUILD_OPS_MAX = 693
BUILD10_OPS_MAX = 6930
BUILD20_OPS_MAX = 13860
PLAN_OPS_MAX = 922
TIGHT_OPS_MAX = 101
BYTES_MAX = 4242
BYTES10_MAX = 43272
BYTES20_MAX = 86862
WARM_RATIO_MAX = 0.05

EXPECTED_FIELDS = {
    "assets", "ingested", "duplicates", "rejected", "reject_reasons", "total",
    "indexed", "plans", "candidates", "cache_hits", "cache_misses",
    "top_containers", "audit_events", "audit_digest", "version",
}
GENESIS = "0" * 16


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


def long_tail_lines(seed, n):
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        roll = rng.random()
        if roll < 0.70:
            width, height = rng.choice(SMALL)
        elif roll < 0.90:
            width, height = rng.choice(MID)
        elif roll < 0.99:
            width, height = rng.choice(BIG)
        else:
            width, height = (3840, 2160)
        lines.append(
            "t%04d|%s|%d|%d|%d|%d"
            % (position + 1, rng.choice(KINDS), width, height, rng.choice(RATES), rng.choice(DURATIONS))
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

INVALID_REQUESTS = [
    {"profile": "p720", "min_score": 120, "limit": 5, "extra": 1},
    {"profile": "nope", "min_score": 120, "limit": 5},
    {"profile": "p720", "min_score": -1, "limit": 5},
    {"profile": "p720", "min_score": 1001, "limit": 5},
    {"profile": "p720", "min_score": 120, "limit": 0},
    {"profile": "p720", "min_score": 120, "limit": 51},
    {"profile": "p720", "min_score": True, "limit": 5},
    {"profile": "p720", "min_score": 120.5, "limit": 5},
    {"profile": "p720", "min_score": 120, "limit": True},
    {"profile": "p720", "min_score": 120, "limit": "5"},
    {"profile": 7, "min_score": 120, "limit": 5},
    "not a request",
    7,
    None,
    [],
]

INVALID_CONFIGS = [
    {"version": 1},
    {"version": 2, "capacity": -1},
    {"version": 2, "top_n": 0},
    {"version": 2, "limit_max": 0},
    {"version": 2, "audit": "yes"},
    {"version": 2, "containers": ["avi"]},
    {"version": 2, "unknown": 1},
    "not a config",
]


def batch_with_rejects(seed, total, bad, dupe=0):
    good = make_lines(seed, total - bad - dupe)
    half = len(good) // 2
    pool = bad_lines()
    noise = [pool[position % len(pool)] for position in range(bad)]
    return good[:half] + noise + good[half:] + good[:dupe]


def parse_reference(lines, kinds=KINDS):
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        name, kind, t1, t2, t3, t4 = parts
        if not NAME_PATTERN.match(name):
            continue
        kind = kind.strip().lower()
        if kind not in kinds:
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


def make_requests(seed, n, limits=None, floors=FLOORS):
    rng = random.Random(seed)
    pool = LIMITS if limits is None else limits
    specs = []
    seen = set()
    while len(specs) < n:
        spec = {
            "profile": rng.choice([level["name"] for level in LEVELS]),
            "min_score": rng.choice(floors),
            "limit": rng.choice(pool),
        }
        key = (spec["profile"], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        specs.append(spec)
    return specs


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


def safe(fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - a broken build must still print
        return "ERR:%s" % type(exc).__name__


def rows():
    out = []
    state = None
    records = canonical(parse_reference(batch_with_rejects(41, CORPUS, BAD, DUPE)))

    def build_240():
        meter = Meter()
        built = pipeline.build(
            batch_with_rejects(41, CORPUS, BAD, DUPE),
            config={"version": 2, "capacity": CAPACITY},
            meter=meter,
        )
        return built, meter.ops

    built = safe(build_240)
    if isinstance(built, tuple):
        state, build_ops = built
    else:
        build_ops = built
    out.append(("intake ops (240 lines)", build_ops, "<=", BUILD_OPS_MAX))
    out.append(("assets accepted", safe(lambda: len(state["records"])), "==", CORPUS - BAD - DUPE))
    out.append(("lines rejected", safe(lambda: sum(state["stats"].get("reject_reasons", {}).values())), "==", BAD))
    out.append(("duplicates dropped", safe(lambda: int(state["stats"].get("duplicates", 0))), "==", DUPE))
    out.append(("filed placements", safe(lambda: int(state["index"].get("indexed", 0))), "==", expected_indexed(records)))

    def quality():
        probe = pipeline.build(batch_with_rejects(42, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        probe_records = canonical(parse_reference(batch_with_rejects(42, CORPUS, BAD, DUPE)))
        scores = []
        for spec in make_requests(101, REQUESTS):
            scores.append(f1(pipeline.plan(probe, spec)["hits"], reference_hits(probe_records, spec)))
        return round(sum(scores) / len(scores), 4)

    out.append(("mean answer f1", safe(quality), ">=", ACC_MIN))

    def plan_ops(limits=None, seed=44, requests=REQUESTS):
        probe = pipeline.build(batch_with_rejects(seed, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        for spec in make_requests(103, requests, limits=limits):
            pipeline.plan(probe, spec)
        return probe["meter"].ops

    out.append(("request ops (48)", safe(lambda: plan_ops()), "<=", PLAN_OPS_MAX))
    out.append(("request ops (limit 1)", safe(lambda: plan_ops(limits=(1,))), "<=", TIGHT_OPS_MAX))

    def payload_bytes(seed=48):
        probe = pipeline.build(batch_with_rejects(seed, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        return len(index.serialize(probe["index"]))

    out.append(("payload bytes (240)", safe(lambda: payload_bytes()), "<=", BYTES_MAX))

    def roundtrip():
        probe = pipeline.build(batch_with_rejects(48, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        data = index.serialize(probe["index"])
        return 1 if index.serialize(index.deserialize(data)) == data else 0

    out.append(("payload roundtrip exact", safe(roundtrip), "==", 1))

    def warm_ratio():
        probe = pipeline.build(batch_with_rejects(46, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        specs = [
            {"profile": LEVELS[i % len(LEVELS)]["name"], "min_score": FLOORS[i % len(FLOORS)], "limit": 5}
            for i in range(8)
        ]
        before = probe["meter"].ops
        for spec in specs:
            pipeline.plan(probe, spec)
        first = probe["meter"].ops - before
        before = probe["meter"].ops
        for spec in specs:
            pipeline.plan(probe, spec)
        second = probe["meter"].ops - before
        return 1.0 if not first else round(second / first, 3)

    out.append(("warm / cold op ratio", safe(warm_ratio), "<=", WARM_RATIO_MAX))

    def consistency():
        probe = pipeline.build(batch_with_rejects(51, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        probe_records = canonical(parse_reference(batch_with_rejects(51, CORPUS, BAD, DUPE)))
        wrong = 0
        for spec in make_requests(106, 12):
            a = pipeline.plan(probe, spec)["hits"]
            b = pipeline.plan(probe, spec)["hits"]
            if a != b or a != reference_hits(probe_records, spec):
                wrong += 1
        return wrong

    out.append(("store / index mismatches", safe(consistency), "==", 0))

    def capacity_wrong():
        probe_records = canonical(parse_reference(batch_with_rejects(52, CORPUS, BAD, DUPE)))
        wrong = 0
        for capacity in (0, 1, 3, 8):
            probe = pipeline.build(batch_with_rejects(52, CORPUS, BAD, DUPE), config={"version": 2, "capacity": capacity})
            for spec in make_requests(107, 6):
                if pipeline.plan(probe, spec)["hits"] != reference_hits(probe_records, spec):
                    wrong += 1
        return wrong

    out.append(("answers moved by capacity", safe(capacity_wrong), "==", 0))

    def store_at_zero():
        probe = pipeline.build(batch_with_rejects(52, CORPUS, BAD, DUPE), config={"version": 2, "capacity": 0})
        for spec in make_requests(107, 6):
            pipeline.plan(probe, spec)
        return probe["cache"].stats()["size"]

    out.append(("store size at capacity 0", safe(store_at_zero), "<=", 0))

    def highest_score():
        probe = pipeline.build(batch_with_rejects(49, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        highest = 0
        for level in LEVELS:
            for record in probe["records"]:
                value = rank.score_of(record, level)
                if value > highest:
                    highest = value
        return highest

    out.append(("highest score", safe(highest_score), "<=", 1000))

    def malformed_rejected():
        probe = pipeline.build(bad_lines(), config={"version": 2, "capacity": CAPACITY})
        return pipeline.summarize(probe)["rejected"]

    out.append(("malformed lines rejected", safe(malformed_rejected), "==", len(bad_lines())))

    def bad_requests():
        probe = pipeline.build(batch_with_rejects(57, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        leaked = 0
        for spec in INVALID_REQUESTS:
            try:
                if pipeline.plan(probe, spec).get("ok"):
                    leaked += 1
            except Exception:  # noqa: BLE001
                leaked += 1
        return leaked

    out.append(("bad requests accepted", safe(bad_requests), "==", 0))

    def identical():
        one = pipeline.build(batch_with_rejects(58, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        two = pipeline.build(batch_with_rejects(58, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        same = index.serialize(one["index"]) == index.serialize(two["index"]) and pipeline.text(one) == pipeline.text(two)
        return 1 if same else 0

    out.append(("identical rebuild", safe(identical), "==", 1))

    def summary_fields():
        probe = pipeline.build(batch_with_rejects(60, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        report = pipeline.summarize(probe)
        return len(EXPECTED_FIELDS - set(report))

    out.append(("missing report fields", safe(summary_fields), "==", 0))

    def audit_ok():
        probe = pipeline.build(batch_with_rejects(68, CORPUS, BAD, DUPE), config={"version": 2, "capacity": CAPACITY})
        pipeline.plan(probe, make_requests(117, 1)[0])
        log = probe["audit"]
        if not log.verify():
            return 0
        events = copy.deepcopy(log.events)
        if not events or len(events) < 2:
            return 0
        events[1]["data"]["tampered"] = 1
        log.events[:] = events
        detected = 1 if log.verify() is False else 0
        return detected

    out.append(("audit tamper detected", safe(audit_ok), "==", 1))

    def config_guard():
        leaked = 0
        for candidate in INVALID_CONFIGS:
            try:
                config.resolve(candidate)
                leaked += 1
            except Exception:  # noqa: BLE001
                pass
        return leaked

    out.append(("bad configs accepted", safe(config_guard), "==", 0))

    def migration():
        old = {"version": 1, "cache_size": 6, "max_limit": 20, "kinds": ["mkv", "mp4"], "trace": False}
        try:
            lifted = migrate.from_v1(copy.deepcopy(old))
            return 1 if migrate.to_v1(lifted) == old else 0
        except Exception:  # noqa: BLE001
            return 0

    out.append(("migration roundtrip", safe(migration), "==", 1))

    def replay_stable():
        lines = batch_with_rejects(96, CORPUS, BAD, DUPE)
        probe = pipeline.build(lines, config={"version": 2, "capacity": CAPACITY})
        script = replay.record(probe, make_requests(122, 12))
        one = replay.run(lines, script)
        two = replay.run(lines, script)
        return 1 if one["answers"] == two["answers"] and one["text"] == two["text"] else 0

    out.append(("replay stable", safe(replay_stable), "==", 1))

    for label, total, bad, dupe, seed in (
        ("x10", SCALE10, BAD10, DUPE10, 71),
        ("x20", SCALE20, BAD20, DUPE20, 76),
    ):
        def scale_ops(total=total, bad=bad, dupe=dupe, seed=seed):
            meter = Meter()
            pipeline.build(
                batch_with_rejects(seed, total, bad, dupe),
                config={"version": 2, "capacity": CAPACITY},
                meter=meter,
            )
            return meter.ops

        def scale_bytes(total=total, bad=bad, dupe=dupe, seed=seed):
            probe = pipeline.build(batch_with_rejects(seed, total, bad, dupe), config={"version": 2, "capacity": CAPACITY})
            return len(index.serialize(probe["index"]))

        out.append(("intake ops (%s)" % label, safe(scale_ops), "<=",
                    BUILD10_OPS_MAX if label == "x10" else BUILD20_OPS_MAX))
        out.append(("payload bytes (%s)" % label, safe(scale_bytes), "<=",
                    BYTES10_MAX if label == "x10" else BYTES20_MAX))

        def scale_plan(total=total, bad=bad, dupe=dupe, seed=seed):
            probe = pipeline.build(batch_with_rejects(seed, total, bad, dupe), config={"version": 2, "capacity": CAPACITY})
            for spec in make_requests(72, REQUESTS):
                pipeline.plan(probe, spec)
            return probe["meter"].ops

        out.append(("request ops (%s)" % label, safe(scale_plan), "<=", PLAN_OPS_MAX))
    return out


def main():
    print("%-28s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    measured = rows()
    for name, value, op, limit in measured:
        if isinstance(value, str):
            ok = False
        elif op == "<=":
            ok = value is not None and value <= limit
        elif op == ">=":
            ok = value is not None and value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print(
            "%-28s %14s %5s %-10s %s"
            % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL")
        )
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())