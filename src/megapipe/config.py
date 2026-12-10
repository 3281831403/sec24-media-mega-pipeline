"""Run configuration: defaults and resolution.

A configuration carries a store capacity, a report width, a request limit
ceiling, an audit switch and the containers the run accepts.  ``resolve`` fills
whatever the caller left out and folds the container list, so later stages can
read every entry without a second existence check.
"""

from __future__ import annotations

import hashlib
import json

KINDS = ("mp4", "mkv", "mov", "webm")

DEFAULTS = {
    "version": 2,
    "capacity": 4,
    "top_n": 5,
    "limit_max": 40,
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
    version = config.get("version", DEFAULTS["version"])
    if not _is_int(version) or version != 2:
        return False, "bad_version"
    if "capacity" in config:
        value = config["capacity"]
        if not _is_int(value) or not 0 <= value <= CAPACITY_MAX:
            return False, "bad_capacity"
    if "top_n" in config:
        value = config["top_n"]
        if not _is_int(value) or not 1 <= value <= TOP_MAX:
            return False, "bad_top_n"
    if "limit_max" in config:
        value = config["limit_max"]
        if not _is_int(value) or not LIMIT_MIN <= value <= LIMIT_MAX_MAX:
            return False, "bad_limit_max"
    if "audit" in config:
        value = config["audit"]
        if not isinstance(value, bool):
            return False, "bad_audit"
    if "containers" in config:
        value = config["containers"]
        if not isinstance(value, (list, tuple)) or not value:
            return False, "bad_containers"
        for name in value:
            if not isinstance(name, str) or name not in KINDS:
                return False, "bad_containers"
    return True, ""


def resolve(config=None):
    """Return a fully resolved configuration.

    Raises :class:`ValueError` carrying the reason code when a candidate is not
    a valid current-schema configuration.
    """
    if config is not None:
        ok, reason = check(config)
        if not ok:
            raise ValueError(reason)
    merged = dict(DEFAULTS)
    if config is not None:
        merged.update(config)
    merged["version"] = 2
    merged["containers"] = list(merged["containers"])
    return merged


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
