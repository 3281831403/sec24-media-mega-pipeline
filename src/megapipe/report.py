"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest containers.  Everything in it is derived from
the state alone, never from the wall clock, so two runs of the same batch print
byte for byte the same text.
"""

from __future__ import annotations

import json

FIELDS = (
    "assets",
    "ingested",
    "duplicates",
    "rejected",
    "reject_reasons",
    "total",
    "indexed",
    "plans",
    "candidates",
    "cache_hits",
    "cache_misses",
    "top_containers",
    "audit_events",
    "audit_digest",
    "version",
)


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["container"]
        per_kind[name] = per_kind.get(name, 0) + 1
    busiest = sorted(per_kind.items(), key=lambda pair: (-pair[1], pair[0]))[:3]

    accepted = int(stats.get("accepted", len(state["records"])))
    rejected = int(stats.get("rejected", 0))
    store = state.get("cache")
    log = state.get("audit")
    return {
        "assets": accepted,
        "ingested": int(stats.get("ingested", accepted)),
        "duplicates": int(stats.get("duplicates", 0)),
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + int(stats.get("duplicates", 0)) + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(store.hits) if store is not None else 0,
        "cache_misses": int(store.misses) if store is not None else 0,
        "top_containers": [[name, count] for name, count in busiest],
        "audit_events": log.size() if log is not None else 0,
        "audit_digest": log.digest() if log is not None else "0" * 16,
        "version": "2",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(
        report, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Field contract and diagnostics.
# --------------------------------------------------------------------------- #

FIELD_ORDER = tuple(FIELDS)


def describe():
    """The summary contract as a plain mapping."""
    return {
        "fields": FIELD_ORDER,
        "field_count": len(FIELD_ORDER),
        "integer_fields": (
            "assets", "ingested", "duplicates", "rejected", "total", "indexed",
            "plans", "candidates", "cache_hits", "cache_misses", "audit_events",
        ),
        "mapping_fields": ("reject_reasons",),
        "list_fields": ("top_containers",),
        "text_fields": ("audit_digest", "version"),
        "rendered": "sorted compact json",
    }


def missing_fields(report):
    """Documented fields the summary does not carry."""
    return tuple(name for name in FIELD_ORDER if name not in report)


def extra_fields(report):
    """Fields the summary carries beyond the documented set."""
    return tuple(sorted(set(report) - set(FIELD_ORDER)))


def field_count(report):
    """How many documented fields the summary carries."""
    return sum(1 for name in FIELD_ORDER if name in report)


def checksum(report):
    """Short digest of a rendered summary."""
    import hashlib

    return hashlib.sha1(render(report).encode("utf-8")).hexdigest()[:12]


def totals(report):
    """The three intake counts that always have to add up."""
    return (
        int(report.get("assets", 0)),
        int(report.get("duplicates", 0)),
        int(report.get("rejected", 0)),
    )


def balanced(report):
    """True when the intake counts add up to the reported total."""
    assets, duplicates, rejected = totals(report)
    return assets + duplicates + rejected == int(report.get("total", -1))
