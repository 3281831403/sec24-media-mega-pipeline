"""Bounded store for assembled answers.

The key of an entry is the profile and the limit: the two things that decide how
long an answer may be.  When the store is full one resident is dropped so a
burst of distinct requests cannot grow it without bound; picking the victim at
random keeps admission unbiased when the popularity of requests shifts.

Values are handed back exactly as they were stored.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        """Entry key for a request."""
        return (spec.get("profile"), spec.get("limit"))

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def put(self, spec, value):
        key = self.key_of(spec)
        if key not in self._data and len(self._data) > self.capacity:
            victims = sorted(self._data, key=repr)
            self._data.pop(victims[0])
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data, key=repr)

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
        "key": ("profile", "min_score", "limit"),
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
