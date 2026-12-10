"""Bounded store for assembled answers.

The store keeps, per profile and limit, the ordered candidate list assembled
from the posting list and trimmed to that limit; the score floor is applied
again on every read, so it never needs an entry of its own.  Admission is
strict: a closed store (capacity zero) never holds anything, and a full
store evicts the least recently used resident before the new one enters.

Values are handed back as copies, so a caller can never mutate a resident.
"""

from __future__ import annotations

from collections import OrderedDict


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        """Entry key for a request: the profile and the answer length."""
        if not isinstance(spec, dict):
            return None
        return (spec.get("profile"), spec.get("limit"))

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return [dict(hit) for hit in self._data[key]]
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key in self._data:
            self._data.move_to_end(key)
            self._data[key] = [dict(hit) for hit in value]
            return
        while len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = [dict(hit) for hit in value]

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)

    def clear(self):
        self._data.clear()
        self.hits = 0
        self.misses = 0

# --- contract diagnostics (appended) ---


# --------------------------------------------------------------------------- #
# Diagnostics.
# --------------------------------------------------------------------------- #


def describe():
    """The store contract as a plain mapping."""
    return {
        "key": ("profile", "limit"),
        "capacity_default": 8,
        "admission": "least recently used",
        "stats": ("hits", "misses", "size"),
    }


def peek(store, spec):
    """The stored value for a request without moving the counters."""
    return store._data.get(store.key_of(spec))


def contains(store, spec):
    """True when a request has an entry."""
    return store.key_of(spec) in store._data


def load_factor(store):
    """Residents over capacity, zero when the store is closed."""
    if store.capacity <= 0:
        return 0.0
    return len(store._data) / float(store.capacity)


def metrics(store):
    """Counters plus capacity in one flat mapping."""
    values = store.stats()
    values["capacity"] = store.capacity
    return values


def remembers(store, spec):
    """True when a request is answered from the store."""
    return contains(store, spec)


def reset(store):
    """Drop every resident and every counter."""
    store.clear()
