"""Run configuration: defaults and resolution.

A configuration carries a store capacity, a report width, a request limit
ceiling, an audit switch and the containers the run accepts.  ``resolve``
fills whatever the caller left out and validates every entry against the
schema; an unknown entry, a wrong type or a value outside its band makes the
whole candidate invalid with a ``ValueError``, so a bad setting can never
silently reach a run.
"""

from __future__ import annotations

import hashlib
import json

KINDS = ("mp4", "mkv", "mov", "webm")

DEFAULTS = {
    "version": 2,
    "capacity": 4,
    "top_n": 5,
    "limit_max": 50,
    "audit": True,
    "containers": list(KINDS),
}

CAPACITY_MAX = 64

TOP_MAX = 8

LIMIT_MIN = 1

LIMIT_MAX_MAX = 50

_KEYS = frozenset(DEFAULTS)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def check(config):
    """Return ``(ok, reason)`` for a candidate configuration."""
    if not isinstance(config, dict):
        return False, "bad_config"
    unknown = set(config) - _KEYS
    if unknown:
        return False, "bad_keys"
    if "version" in config and config["version"] != 2:
        return False, "bad_version"
    if "capacity" in config and (not _is_int(config["capacity"]) or not 0 <= config["capacity"] <= CAPACITY_MAX):
        return False, "bad_capacity"
    if "top_n" in config and (not _is_int(config["top_n"]) or not 1 <= config["top_n"] <= TOP_MAX):
        return False, "bad_top_n"
    if "limit_max" in config and (not _is_int(config["limit_max"]) or not LIMIT_MIN <= config["limit_max"] <= LIMIT_MAX_MAX):
        return False, "bad_limit_max"
    if "audit" in config and not isinstance(config["audit"], bool):
        return False, "bad_audit"
    if "containers" in config:
        containers = config["containers"]
        if not isinstance(containers, list) or not containers:
            return False, "bad_containers"
        if any(not isinstance(name, str) or name not in KINDS for name in containers):
            return False, "bad_containers"
        if len(set(containers)) != len(containers):
            return False, "bad_containers"
    return True, ""


def resolve(config=None):
    """Return a fully resolved and validated configuration."""
    candidate = dict(DEFAULTS)
    if config is not None:
        ok, reason = check(config)
        if not ok:
            raise ValueError(reason)
        candidate.update(config)
    candidate["containers"] = list(candidate["containers"])
    return candidate


def fingerprint(config):
    """Short digest of a configuration."""
    text = json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Schema and diagnostics.
# --------------------------------------------------------------------------- #

SCHEMA = {
    "version": {"type": "int", "allowed": (2,)},
    "capacity": {"type": "int", "min": 0, "max": CAPACITY_MAX},
    "top_n": {"type": "int", "min": 1, "max": TOP_MAX},
    "limit_max": {"type": "int", "min": LIMIT_MIN, "max": LIMIT_MAX_MAX},
    "audit": {"type": "bool"},
    "containers": {"type": "list", "of": "container", "min_items": 1},
}


def describe():
    """The configuration contract as a plain mapping."""
    return {
        "keys": tuple(DEFAULTS),
        "schema": {name: dict(spec) for name, spec in SCHEMA.items()},
        "defaults": {name: DEFAULTS[name] for name in DEFAULTS},
        "kinds": tuple(KINDS),
    }


def ranges():
    """Inclusive numeric ranges of the configuration."""
    return {
        "capacity": (0, CAPACITY_MAX),
        "top_n": (1, TOP_MAX),
        "limit_max": (LIMIT_MIN, LIMIT_MAX_MAX),
    }


def default_of(name):
    """Documented default of one entry."""
    return DEFAULTS[name]


def known_names():
    """Every documented configuration entry."""
    return tuple(DEFAULTS)


def same(left, right):
    """True when two configurations agree entry by entry."""
    if set(left) != set(right):
        return False
    return all(left[name] == right[name] for name in left)


def only_known(config):
    """The unknown entries of a candidate configuration."""
    if not isinstance(config, dict):
        return tuple()
    return tuple(sorted(set(config) - _KEYS))


def narrowed(config, **changes):
    """A copy of a configuration with a few entries replaced."""
    merged = dict(config)
    merged.update(changes)
    return merged
