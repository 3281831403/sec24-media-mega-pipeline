"""Configuration migration and rollback.

Older runs carry a flat configuration: a store size, a request ceiling, a
container list and a trace switch.  ``from_v1`` lifts that shape to the current
schema and ``to_v1`` lowers a current configuration back to it.
"""

from __future__ import annotations

from . import config as config_mod

V1_KEYS = frozenset({"version", "cache_size", "max_limit", "kinds", "trace"})

V2_KEYS = frozenset(config_mod.DEFAULTS)


def _check_v1(old):
    """Return True when ``old`` is a well formed version one configuration."""
    if set(old) - V1_KEYS:
        return False
    cache_size = old.get("cache_size", V1_DEFAULTS["cache_size"])
    if isinstance(cache_size, bool) or not isinstance(cache_size, int):
        return False
    if not 0 <= cache_size <= config_mod.CAPACITY_MAX:
        return False
    max_limit = old.get("max_limit", V1_DEFAULTS["max_limit"])
    if isinstance(max_limit, bool) or not isinstance(max_limit, int):
        return False
    if not config_mod.LIMIT_MIN <= max_limit <= config_mod.LIMIT_MAX_MAX:
        return False
    kinds = old.get("kinds", V1_DEFAULTS["kinds"])
    if not isinstance(kinds, (list, tuple)) or not kinds:
        return False
    if any(not isinstance(name, str) or name not in config_mod.KINDS for name in kinds):
        return False
    if not isinstance(old.get("trace", V1_DEFAULTS["trace"]), bool):
        return False
    return True


def from_v1(old):
    """Lift a version one configuration to the current schema."""
    if not isinstance(old, dict):
        raise ValueError("bad_config")
    version = old.get("version")
    if version == 2:
        return dict(old)
    if version != 1:
        raise ValueError("bad_version")
    if not _check_v1(old):
        raise ValueError("bad_config")
    cache_size = old.get("cache_size", V1_DEFAULTS["cache_size"])
    max_limit = old.get("max_limit", V1_DEFAULTS["max_limit"])
    kinds = old.get("kinds", list(V1_DEFAULTS["kinds"]))
    trace = old.get("trace", V1_DEFAULTS["trace"])
    return {
        "version": 2,
        "capacity": cache_size,
        "top_n": config_mod.DEFAULTS["top_n"],
        "limit_max": max_limit,
        "audit": trace,
        "containers": list(kinds),
    }


def to_v1(new):
    """Lower a current configuration back to the version one shape."""
    if not isinstance(new, dict):
        raise ValueError("bad_config")
    return {
        "version": 1,
        "cache_size": new.get("capacity"),
        "max_limit": new.get("limit_max"),
        "kinds": list(new.get("containers", ())),
        "trace": bool(new.get("audit", True)),
    }


def migrate(value):
    """Migrate whichever schema ``value`` is written in."""
    if not isinstance(value, dict):
        raise ValueError("bad_config")
    version = detect_version(value)
    if version == 1:
        return from_v1(value)
    if version == 2:
        return dict(value)
    raise ValueError("bad_version")


def rollback(value):
    """Lower a current configuration to the previous schema."""
    return to_v1(value)

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Schema diagnostics.
# --------------------------------------------------------------------------- #

V1_DEFAULTS = {
    "version": 1,
    "cache_size": 8,
    "max_limit": 50,
    "kinds": list(config_mod.DEFAULTS["containers"]),
    "trace": True,
}


def describe():
    """Both schemas as a plain mapping."""
    return {
        "v1": tuple(sorted(V1_KEYS)),
        "v2": tuple(sorted(V2_KEYS)),
        "renamed": renamed_entries(),
        "added": added_entries(),
        "versions": (1, 2),
    }


def detect_version(value):
    """Schema version of a mapping, or ``None`` when it is not a mapping."""
    if not isinstance(value, dict):
        return None
    version = value.get("version")
    if version in (1, 2):
        return version
    return None


def is_v1(value):
    """True when a value is written in the old schema."""
    return detect_version(value) == 1


def is_v2(value):
    """True when a value is written in the current schema."""
    return detect_version(value) == 2


def v1_keys():
    """Entries the old schema carries."""
    return tuple(sorted(V1_KEYS))


def v2_keys():
    """Entries the current schema carries."""
    return tuple(sorted(V2_KEYS))


def renamed_entries():
    """Entry names that moved between the two schemas."""
    return {"cache_size": "capacity", "max_limit": "limit_max", "kinds": "containers", "trace": "audit"}


def added_entries():
    """Entries the current schema adds."""
    return ("top_n",)


def upgrade(value):
    """Lift an old configuration; current schemas pass through."""
    return migrate(value)


def downgrade(value):
    """Lower a current configuration."""
    return rollback(value)
