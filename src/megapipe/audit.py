"""Append only audit trail.

Every entry records its sequence number, its kind, its payload, the digest of
the previous entry and its own digest.  Each digest chains into the previous
one, so editing, reordering, deleting or swapping an entry breaks the chain
and :meth:`AuditLog.verify` reports it.  Payloads are canonicalised to
sorted compact JSON before hashing, which keeps the trail independent of key
insertion order.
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
        self._head = GENESIS

    def append(self, kind, data):
        """Append one entry and return its digest."""
        seq = len(self.events)
        prev = self._head
        digest = _digest(seq, kind, data, prev)
        self.events.append(
            {"seq": seq, "kind": kind, "data": data, "prev": prev, "digest": digest}
        )
        self._head = digest
        return digest

    def digest(self):
        """Head digest of the trail."""
        return self._head

    def size(self):
        return len(self.events)

    def kinds(self):
        return [event["kind"] for event in self.events]

    def verify(self):
        """Recompute the whole chain; ``False`` when any entry was disturbed.

        Editing, reordering, swapping or deleting an entry all break either a
        recomputed link or the independently remembered head digest.
        """
        prev = GENESIS
        for position, event in enumerate(self.events):
            if event.get("seq") != position:
                return False
            if event.get("prev") != prev:
                return False
            expected = _digest(position, event.get("kind"), event.get("data"), prev)
            if event.get("digest") != expected:
                return False
            prev = event["digest"]
        return prev == self._head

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
