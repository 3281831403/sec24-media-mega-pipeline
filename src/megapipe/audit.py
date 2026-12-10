"""Append only audit trail.

Every entry records what happened and what it was about.  The trail is kept as a
plain list so it can be inspected, sliced and printed without any decoding step;
each entry also carries the sequence number, the digest of the entry before it
and its own digest, so any edit, reorder, deletion or swap is visible on
:meth:`AuditLog.verify`.
"""

from __future__ import annotations

import hashlib
import json

GENESIS = "0000000000000000"

DIGEST_SIZE = 16


def canonical(kind, data):
    """Canonical text of one entry payload."""
    return json.dumps(
        {"kind": kind, "data": data},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _digest(seq, kind, data, prev):
    text = "%d|%s|%s" % (seq, prev, canonical(kind, data))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:DIGEST_SIZE]


class AuditLog:
    """A trail of the events of one run."""

    def __init__(self):
        self.events = []

    def append(self, kind, data):
        """Append one entry."""
        seq = len(self.events)
        prev = self.events[-1]["digest"] if self.events else GENESIS
        digest = _digest(seq, kind, data, prev)
        self.events.append(
            {"seq": seq, "kind": kind, "data": data, "prev": prev, "digest": digest}
        )
        return digest

    def digest(self):
        """Head digest of the trail."""
        if not self.events:
            return GENESIS
        return self.events[-1]["digest"]

    def size(self):
        return len(self.events)

    def kinds(self):
        return [event["kind"] for event in self.events]

    def verify(self):
        """Recompute the whole chain."""
        running = GENESIS
        for position, event in enumerate(self.events):
            if not isinstance(event, dict):
                return False
            if event.get("seq") != position:
                return False
            if event.get("prev") != running:
                return False
            kind = event.get("kind")
            data = event.get("data")
            digest = event.get("digest")
            expected = _digest(position, kind, data, running)
            if digest != expected:
                return False
            running = digest
        return True

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Trail diagnostics.
# --------------------------------------------------------------------------- #

EVENT_KINDS = ("build", "plan", "refuse")


def describe():
    """The trail contract as a plain mapping."""
    return {
        "genesis": GENESIS,
        "digest_size": DIGEST_SIZE,
        "event_fields": ("seq", "kind", "data", "prev", "digest"),
        "kinds": tuple(EVENT_KINDS),
        "hash": "sha256 truncated",
    }


def head(log):
    """Head digest of a trail."""
    return log.digest()


def entry_at(log, position):
    """One entry of a trail, or ``None`` when the position is out of range."""
    if 0 <= position < len(log.events):
        return log.events[position]
    return None


def entries_of(log, kind):
    """Every entry of one kind, in trail order."""
    return [event for event in log.events if event.get("kind") == kind]


def count_of(log, kind):
    """How many entries of one kind the trail carries."""
    return sum(1 for event in log.events if event.get("kind") == kind)


def kinds_present(log):
    """Distinct entry kinds in trail order."""
    seen = []
    for event in log.events:
        kind = event.get("kind")
        if kind not in seen:
            seen.append(kind)
    return tuple(seen)


def rows(log):
    """Flat rows for printing a trail."""
    return [(event.get("seq"), event.get("kind"), event.get("digest")) for event in log.events]


def last_kind(log):
    """Kind of the newest entry, or an empty string."""
    return log.events[-1].get("kind", "") if log.events else ""
