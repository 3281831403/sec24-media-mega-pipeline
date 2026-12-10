"""Configuration migration and rollback.

Older runs carry a flat configuration: a store size, a request ceiling, a
container list and a trace switch.  ``from_v1`` lifts that shape to the
current schema without touching the original mapping, and ``to_v1`` lowers a
current configuration back to the old one.  Both directions validate their
input, so an invalid setting in either schema is refused instead of being
carried across.

The upgrade adds the new ``top_n`` entry at its documented default; lowering
drops it again, which makes the round trip field for field identical.
"""

from __future__ import annotations

from . import config as config_mod

V1_KEYS = frozenset({"version", "cache_size", "max_limit", "kinds", "trace"})

V2_KEYS = frozenset(config_mod.DEFAULTS)

V1_DEFAULTS = {
    "version": 1,
    "cache_size": 8,
    "max_limit": 50,
    "kinds": list(config_mod.DEFAULTS["containers"]),
    "trace": True,
}


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _check_v1(old):
    if not isinstance(old, dict) or set(old) != V1_KEYS:
        raise ValueError("bad_config")
    if old.get("version") != 1:
        raise ValueError("bad_config")
    if not _is_int(old["cache_size"]) or not 0 <= old["cache_size"] <= config_mod.CAPACITY_MAX:
        raise ValueError("bad_config")
    if not _is_int(old["max_limit"]) or not config_mod.LIMIT_MIN <= old["max_limit"] <= config_mod.LIMIT_MAX_MAX:
        raise ValueError("bad_config")
    if not isinstance(old["trace"], bool):
        raise ValueError("bad_config")
    kinds = old["kinds"]
    if not isinstance(kinds, list) or not kinds:
        raise ValueError("bad_config")
    if any(not isinstance(name, str) or name not in config_mod.KINDS for name in kinds):
        raise ValueError("bad_config")
    if len(set(kinds)) != len(kinds):
        raise ValueError("bad_config")


def _check_v2(new):
    ok, _reason = config_mod.check(new)
    if not ok:
        raise ValueError("bad_config")


def from_v1(old):
    """Lift a version one configuration to the current schema."""
    _check_v1(old)
    return {
        "version": 2,
        "capacity": old["cache_size"],
        "top_n": config_mod.DEFAULTS["top_n"],
        "limit_max": old["max_limit"],
        "audit": old["trace"],
        "containers": list(old["kinds"]),
    }


def to_v1(new):
    """Lower a current configuration back to the version one shape."""
    _check_v2(new)
    return {
        "version": 1,
        "cache_size": new["capacity"],
        "max_limit": new["limit_max"],
        "kinds": list(new["containers"]),
        "trace": new["audit"],
    }


def migrate(value):
    """Migrate whichever schema ``value`` is written in."""
    if isinstance(value, dict) and value.get("version") == 1:
        return from_v1(value)
    _check_v2(value)
    return dict(value)


def rollback(value):
    """Lower a current configuration to the previous schema."""
    return to_v1(value)

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Schema diagnostics.
# --------------------------------------------------------------------------- #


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
