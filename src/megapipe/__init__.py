"""Media mega pipeline.

Twelve stages talk to each other through plain dicts.  The shapes below are part
of the public contract and must stay stable; the stage implementations may
change, the shapes may not.

    Record = {"id": int, "asset": str, "container": str, "width": int,
              "height": int, "kbps": int, "ms": int, "family": str,
              "tier": int, "aspect": str, "fingerprint": str}
    Hit    = {"id": str, "profile": str, "score": int, "kbps": int, "tier": int}
    Spec   = {"profile": str, "min_score": int, "limit": int}
    Config = {"version": 2, "capacity": int, "top_n": int, "limit_max": int,
              "audit": bool, "containers": [str, ...]}
    State  = see :mod:`megapipe.pipeline`

Profiles are the five renditions in :mod:`megapipe.rank`; their names are
"p360", "p540", "p720", "p1080" and "p1440".

Work is accounted in abstract units.  A stage charges one unit for each item it
touches: a raw line, a normalised record, a filed placement, a posting entry, an
emitted hit.  Callers may supply a :class:`Meter`; when they do not, the stage
charges a throw-away meter so no module level state is ever involved.
"""

__all__ = ["Meter", "__version__"]

__version__ = "2"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops