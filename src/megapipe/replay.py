"""Recorded request scripts and their replay.

A script ties a batch of requests to the configuration they were recorded
under.  The recording carries no clock reading and the run summary carries
none either, so replaying the same script against the same lines produces
identical answers and identical rendered text every time.
"""

from __future__ import annotations

from . import config as config_mod
from . import pipeline

VERSION = "r1"

_FIELDS = ("profile", "min_score", "limit")


def canonical(specs):
    """Canonical request list: validated, deduplicated, ordered."""
    unique = {}
    for spec in specs:
        key = (spec["profile"], spec["min_score"], spec["limit"])
        unique[key] = spec
    return [unique[key] for key in sorted(unique)]


def record(state, specs):
    """Record a request script for the configuration of ``state``."""
    config = dict(state["config"])
    return {
        "version": VERSION,
        "config": config,
        "config_digest": config_mod.fingerprint(config),
        "requests": canonical(specs),
    }


def run(lines, script=None, config=None):
    """Replay a script against a batch of raw lines."""
    requests = list(script.get("requests", ())) if script is not None else []
    if config is None and script is not None:
        config = script.get("config")
    state = pipeline.build(lines, config=config)
    answers = []
    for spec in requests:
        answer = pipeline.plan(state, spec)
        answers.append(answer["hits"] if answer.get("ok") else [])
    report = pipeline.summarize(state)
    return {
        "version": VERSION,
        "requests": requests,
        "answers": answers,
        "report": report,
        "text": pipeline.text(state),
        "audit_ok": state["audit"].verify(),
        "config_digest": config_mod.fingerprint(state["config"]),
        "ops": state["meter"].ops,
    }

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Script diagnostics.
# --------------------------------------------------------------------------- #


def describe():
    """The script contract as a plain mapping."""
    return {
        "version": VERSION,
        "request_fields": tuple(_FIELDS),
        "script_fields": ("version", "config", "config_digest", "requests"),
        "order": "canonical",
        "duplicates": "dropped",
    }


def request_key(spec):
    """Canonical ordering key of one request."""
    return (spec["profile"], spec["min_score"], spec["limit"])


def request_count(script):
    """How many requests a script carries."""
    if not isinstance(script, dict):
        return 0
    return len(script.get("requests", ()))


def request_keys(script):
    """Canonical keys of a script, in script order."""
    return [request_key(spec) for spec in script.get("requests", ())]


def fields_of(spec):
    """The three documented entries of a request."""
    return tuple(spec[name] for name in _FIELDS)


def empty_script(config=None):
    """A script with no requests."""
    cfg = dict(config) if config else None
    return {
        "version": VERSION,
        "config": cfg,
        "config_digest": config_mod.fingerprint(cfg) if cfg is not None else "",
        "requests": [],
    }


def fingerprint_of(script):
    """Short digest of the requests a script carries."""
    import hashlib
    import json

    text = json.dumps(script.get("requests", ()), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def is_canonical(script):
    """True when the script order is canonical and free of duplicates."""
    keys = request_keys(script)
    return keys == sorted(set(keys))
