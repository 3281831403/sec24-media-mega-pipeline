"""Run summary.

The summary is the flat record operators read: the intake counters, the
filing count, the answer counters, the busiest containers and the audit
head.  Every value is derived from the run state with no clock reading, so
the same state always renders to the same bytes.  Rendering is sorted
compact JSON with ascii output, which is also the canonical form the
replay checksum compares against.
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
    records = state["records"]
    top_n = int(state["config"].get("top_n", 5))

    per_kind = {}
    for record in records:
        name = record["container"]
        per_kind[name] = per_kind.get(name, 0) + 1
    busiest = sorted(per_kind.items(), key=lambda entry: (-entry[1], entry[0]))[:top_n]
    busiest = [[name, count] for name, count in busiest]

    cache = state.get("cache")
    audit = state.get("audit")
    return {
        "assets": len(records),
        "ingested": int(stats.get("ingested", 0)),
        "duplicates": int(stats.get("duplicates", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": {
            code: int(count) for code, count in sorted(stats.get("reject_reasons", {}).items())
        },
        "total": int(stats.get("total", 0)),
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache.hits) if cache is not None else 0,
        "cache_misses": int(cache.misses) if cache is not None else 0,
        "top_containers": busiest,
        "audit_events": audit.size() if audit is not None else 0,
        "audit_digest": audit.digest() if audit is not None else "",
        "version": "2",
    }


def render(report):
    """Render a summary as canonical text."""
    return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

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
