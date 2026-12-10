"""Adversarial verification of every README delivery promise."""
from __future__ import annotations

import copy
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from megapipe import audit, cache, config, index, migrate, pipeline, query, rank, replay  # noqa: E402
from test_public import (  # noqa: E402
    bad_lines, canonical, make_lines, make_requests, parse_reference, reference_hits,
)

failures = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), "-", name)
    if not cond:
        failures.append(name)


lines240 = make_lines(11, 240) + bad_lines()[:0]
batch = make_lines(41, 204) + bad_lines() + make_lines(41, 204)[:36]
# build a 240-line batch with 24 bad and 12 dupes like the bench
from importlib import import_module
bench = import_module("bench") if False else None
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import bench as B  # noqa: E402

batch = B.batch_with_rejects(41, B.CORPUS, B.BAD, B.DUPE)
records = canonical(parse_reference(batch))

# 1. quality on both large scales: f1 >= .95 and exact ordered tuples
for scale, bad, dupe, seed in ((2400, 240, 120, 71), (4800, 480, 240, 76)):
    big = B.batch_with_rejects(seed, scale, bad, dupe)
    big_records = canonical(parse_reference(big))
    state = pipeline.build(big, config={"version": 2, "capacity": 8})
    scores = []
    exact = True
    for spec in B.make_requests(99, 48):
        got = pipeline.plan(state, spec)["hits"]
        want = reference_hits(big_records, spec)
        scores.append(B.f1(got, want))
        if [(h["id"], h["profile"], h["score"], h["kbps"], h["tier"]) for h in got] != \
           [(h["id"], h["profile"], h["score"], h["kbps"], h["tier"]) for h in want]:
            exact = False
    check("scale %d mean f1 >= .95 (%.4f)" % (scale, sum(scores) / len(scores)),
          sum(scores) / len(scores) >= 0.95)
    check("scale %d exact ordered tuples" % scale, exact)

# 2. capacity 0 / 1, continuous eviction, shuffled requests never move answers
ref_records = canonical(parse_reference(B.batch_with_rejects(52, B.CORPUS, B.BAD, B.DUPE)))
for cap in (0, 1, 3, 8):
    state = pipeline.build(B.batch_with_rejects(52, B.CORPUS, B.BAD, B.DUPE),
                           config={"version": 2, "capacity": cap})
    specs = B.make_requests(107, 24)
    rng = random.Random(7)
    rng.shuffle(specs)
    # repeat to force continuous eviction at cap 1
    ok = True
    for _ in range(4):
        for spec in specs:
            if pipeline.plan(state, spec)["hits"] != reference_hits(ref_records, spec):
                ok = False
    check("capacity %s answers stable under shuffled repeated requests" % cap, ok)
    check("capacity %s resident bound" % cap, state["cache"].stats()["size"] <= max(cap, 0))

# 3. rejected lines/requests never move counters or bytes
state = pipeline.build(batch, config={"version": 2, "capacity": 8})
before_report = pipeline.summarize(state)
before_bytes = len(index.serialize(state["index"]))
s2 = pipeline.build(batch + [bad_lines()[0]], config={"version": 2, "capacity": 8})
check("extra bad line rejected, counters unchanged",
      pipeline.summarize(s2)["rejected"] == before_report["rejected"] + 1
      and pipeline.summarize(s2)["assets"] == before_report["assets"])
check("extra bad line leaves payload bytes unchanged",
      len(index.serialize(s2["index"])) == before_bytes)
refuse_audit_before = state["audit"].size()
refused = [pipeline.plan(state, spec)["ok"] is False for spec in B.INVALID_REQUESTS]
check("all 15 invalid requests refused", len(refused) == len(B.INVALID_REQUESTS) and all(refused))
after_report = pipeline.summarize(state)
check("refused requests do not move plan/candidate counters",
      after_report["plans"] == before_report["plans"]
      and after_report["candidates"] == before_report["candidates"])
check("refused requests leave audit events",
      after_report["audit_events"] == refuse_audit_before + len(B.INVALID_REQUESTS))

# 4. replay twice and shuffled replay: identical bytes and text
lines = B.batch_with_rejects(96, B.CORPUS, B.BAD, B.DUPE)
probe = pipeline.build(lines, config={"version": 2, "capacity": 8})
specs = B.make_requests(122, 12)
script = replay.record(probe, specs)
r1, r2 = replay.run(lines, script), replay.run(lines, script)
check("replay answers identical", r1["answers"] == r2["answers"])
check("replay text identical", r1["text"] == r2["text"])
shuffled = list(specs)
random.Random(3).shuffle(shuffled)
script_sh = replay.record(probe, shuffled)
r3 = replay.run(lines, script_sh)
check("shuffled request replay text identical", r3["text"] == r1["text"])
check("shuffled request replay answers identical (as sets/order)",
      sorted(map(repr, r3["answers"])) == sorted(map(repr, r1["answers"])))

# 5. same batch rebuilt twice (and shuffled intake) -> same bytes and text
s1 = pipeline.build(batch, config={"version": 2, "capacity": 8})
s2 = pipeline.build(batch, config={"version": 2, "capacity": 8})
check("identical rebuild bytes+text",
      index.serialize(s1["index"]) == index.serialize(s2["index"])
      and pipeline.text(s1) == pipeline.text(s2))
shuf = list(batch)
random.Random(5).shuffle(shuf)
s3 = pipeline.build(shuf, config={"version": 2, "capacity": 8})
check("shuffled intake identical bytes+text",
      index.serialize(s1["index"]) == index.serialize(s3["index"])
      and pipeline.text(s1) == pipeline.text(s3))

# 6. score never exceeds 1000 on any record/level
state = pipeline.build(batch, config={"version": 2, "capacity": 8})
check("all scores within 0..1000",
      all(0 <= rank.score_of(r, lv) <= 1000 for r in state["records"] for lv in rank.LEVELS))

# 7. audit: modify / reorder / delete / swap all detected
state = pipeline.build(batch, config={"version": 2, "capacity": 8})
pipeline.plan(state, B.make_requests(117, 1)[0])
log = state["audit"]
check("audit verifies clean", log.verify() is True)
base = copy.deepcopy(log.events)

log.events = copy.deepcopy(base)
log.events[1]["data"]["x"] = 1
check("audit detects data modification", log.verify() is False)

log.events = copy.deepcopy(base)
log.events[0], log.events[1] = log.events[1], log.events[0]
check("audit detects swap/reorder", log.verify() is False)

log.events = copy.deepcopy(base)
del log.events[1]
check("audit detects deletion", log.verify() is False)

log.events = copy.deepcopy(base)
log.events[-1]["seq"] = 99
check("audit detects seq tamper", log.verify() is False)

log.events = copy.deepcopy(base)
log.events[1]["digest"] = "f" * 16
check("audit detects digest forgery", log.verify() is False)

# 8. invalid configs and invalid v1 configs all rejected
leaked = []
for cand in B.INVALID_CONFIGS:
    try:
        config.resolve(cand)
        leaked.append(cand)
    except Exception:
        pass
check("all 8 invalid configs refused", not leaked)
invalid_v1 = [
    {"version": 1, "cache_size": -1, "max_limit": 20, "kinds": ["mkv"], "trace": True},
    {"version": 1, "cache_size": 8, "max_limit": 99, "kinds": ["mkv"], "trace": True},
    {"version": 1, "cache_size": 8, "max_limit": 20, "kinds": ["avi"], "trace": True},
    {"version": 1, "cache_size": 8, "max_limit": 20, "kinds": [], "trace": True},
    {"version": 1, "cache_size": 8, "max_limit": 20, "kinds": ["mkv"], "trace": "yes"},
    {"version": 2, "cache_size": 8},
    "nope",
]
v1_leak = []
for cand in invalid_v1:
    try:
        migrate.from_v1(cand)
        v1_leak.append(cand)
    except Exception:
        pass
check("all invalid v1 configs refused", not v1_leak)

# 9. migration roundtrip field for field, original untouched
old = {"version": 1, "cache_size": 6, "max_limit": 20, "kinds": ["mkv", "mp4"], "trace": False}
old_copy = copy.deepcopy(old)
lifted = migrate.from_v1(old)
back = migrate.to_v1(lifted)
check("migration roundtrip field-identical", back == old)
check("migration does not mutate original", old == old_copy)
check("migrated config resolves and runs",
      pipeline.build(batch, config=lifted)["config"]["capacity"] == 6)

# 10. payload roundtrip restores identical structure incl. masks/postings
data = index.serialize(state["index"])
restored = index.deserialize(data)
check("serialize(deserialize(x)) == x", index.serialize(restored) == data)
check("restored indexed count matches", restored["indexed"] == state["index"]["indexed"])
for spec in B.make_requests(15, 12):
    if query.run(restored, cache.Cache(8), spec) != reference_hits(records, spec):
        check("restored index answers match reference", False)
        break
else:
    check("restored index answers match reference", True)

# 11. summary has all 15 fields at every scale and balances
for scale, bad, dupe, seed in ((240, 24, 12, 41), (2400, 240, 120, 71), (4800, 480, 240, 76)):
    st = pipeline.build(B.batch_with_rejects(seed, scale, bad, dupe),
                        config={"version": 2, "capacity": 8})
    rep = pipeline.summarize(st)
    check("15 fields present at scale %d" % scale, set(rep) == B.EXPECTED_FIELDS)
    check("intake balances at scale %d" % scale,
          rep["assets"] + rep["duplicates"] + rep["rejected"] == rep["total"])
    import json
    check("render canonical at scale %d" % scale,
          pipeline.text(st) == json.dumps(rep, sort_keys=True, separators=(",", ":"), ensure_ascii=True))

# 12. warm second round nearly free
st = pipeline.build(batch, config={"version": 2, "capacity": 8})
specs = [{"profile": rank.LEVELS[i % 5]["name"], "min_score": B.FLOORS[i % 12], "limit": 5}
         for i in range(8)]
for s in specs:
    pipeline.plan(st, s)
st["meter"].reset()
for s in specs:
    pipeline.plan(st, s)
check("warm round charges zero ops", st["meter"].ops == 0)

# 13. diagnostic APIs still functional
check("describe() APIs work", all(callable(getattr(m, "describe")) for m in
      (audit, cache, config, index, migrate, pipeline, query, rank, replay)))
check("pipeline diagnostics work",
      pipeline.describe()["entry_points"] == ("build", "plan", "summarize", "text")
      and len(pipeline.records_of(state)) == len(state["records"])
      and pipeline.audit_size(state) == state["audit"].size())

print()
if failures:
    print("%d FAILURES:" % len(failures))
    for f in failures:
        print(" -", f)
    raise SystemExit(1)
print("ALL ADVERSARIAL CHECKS PASSED")
