"""End to end wiring.

``build`` turns a batch of raw lines into the state every later call works
against; ``plan`` answers one request; ``summarize`` and ``text`` expose the run
summary.

The intake is fed one line at a time so a very large batch never has to be
materialised twice, which keeps peak memory flat when the collector replays a
busy hour.
"""

from __future__ import annotations

from . import Meter
from . import audit as audit_mod
from . import cache as cache_mod
from . import config as config_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import normalize as normalize_mod
from . import query as query_mod
from . import report as report_mod


def _note(state, kind, data):
    state["audit"].append(kind, data)


def build(lines, config=None, meter=None):
    """Build the state for a batch of raw lines."""
    cfg = config_mod.resolve(config)
    meter = meter if meter is not None else Meter()

    raw, reasons = ingest_mod.parse_lines(lines, meter=meter)
    records, normalised = normalize_mod.apply(raw, meter=meter)
    index_obj = index_mod.build(records, meter=meter)

    state = {
        "config": cfg,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(cfg.get("capacity", 8)),
        "audit": audit_mod.AuditLog(),
        "meter": Meter(),
        "stats": {
            "accepted": len(records),
            "ingested": len(raw),
            "duplicates": int(normalised.get("duplicates", 0)),
            "rejected": sum(int(count) for count in reasons.values()),
            "reject_reasons": dict(reasons),
            "plans": 0,
            "candidates": 0,
        },
    }
    _note(
        state,
        "build",
        {
            "assets": len(records),
            "lines": len(lines),
            "indexed": index_obj["indexed"],
        },
    )
    return state


def plan(state, spec):
    """Answer one request; ``{"ok": bool, "hits": [...]}``."""
    ok, reason = query_mod.validate(spec, query_mod.LIMIT_MAX)
    if not ok:
        _note(state, "refuse", {"reason": reason})
        return {"ok": False, "hits": [], "reason": reason}
    hits = query_mod.run(state["index"], state["cache"], spec, meter=state["meter"])
    state["stats"]["plans"] += 1
    state["stats"]["candidates"] += len(hits)
    _note(state, "plan", {"profile": spec.get("profile") if isinstance(spec, dict) else None, "hits": len(hits)})
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# State diagnostics.
# --------------------------------------------------------------------------- #


def describe():
    """The state shape and the stage order."""
    return {
        "state_fields": ("config", "records", "index", "cache", "audit", "meter", "stats"),
        "stats_fields": ("ingested", "duplicates", "reject_reasons", "plans", "candidates"),
        "stages": ("intake", "canonical", "filing", "store", "assembly", "summary"),
        "entry_points": ("build", "plan", "summarize", "text"),
    }


def counters(state):
    """Counters of a run in one flat mapping."""
    values = dict(state.get("stats", {}))
    values["records"] = len(state.get("records", ()))
    values["indexed"] = int(state.get("index", {}).get("indexed", 0))
    store = state.get("cache")
    values["hits"] = int(store.hits) if store is not None else 0
    values["misses"] = int(store.misses) if store is not None else 0
    return values


def config_of(state):
    """Resolved configuration of a run."""
    return dict(state.get("config", {}))


def records_of(state):
    """Records of a run in canonical order."""
    return list(state.get("records", ()))


def audit_of(state):
    """Audit trail of a run."""
    return state.get("audit")


def meter_of(state):
    """Work meter of the answer phase."""
    return state.get("meter")


def reset_meter(state):
    """Zero the answer phase meter."""
    state["meter"].reset()
    return state["meter"]


def answer_ids(state, spec):
    """Identifiers an answer carries, without counting it twice."""
    answer = plan(state, spec)
    if not answer.get("ok"):
        return []
    return [hit["id"] for hit in answer["hits"]]


def audit_size(state):
    """Number of entries on the trail."""
    log = state.get("audit")
    return log.size() if log is not None else 0
