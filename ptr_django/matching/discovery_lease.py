"""Publish and release only while owning a discovery calculation lease."""

from contextlib import nullcontext
from threading import RLock

# LocMemCache is process-local; guard its separate get/set/delete operations.
# Redis requires server-side comparisons to protect owners in other workers.
_local_guard = RLock()

PUBLISH = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[2], ARGV[2], 'PX', ARGV[3])
return 1
"""
RELEASE = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
return redis.call('DEL', KEYS[1])
"""


class DiscoveryLease:
    def __init__(self, backend, key, owner):
        self.backend = backend
        self.key = key
        self.owner = owner
        self.client = getattr(backend, "client", None)

    def acquire(self, timeout):
        with nullcontext() if self.client is not None else _local_guard:
            return self.backend.add(self.key, self.owner, timeout=timeout)

    def publish(self, key, value, timeout):
        if self.client is not None:
            client = self.client
            return bool(
                client.get_client(write=True).eval(
                    PUBLISH,
                    2,
                    client.make_key(self.key),
                    client.make_key(key),
                    client.encode(self.owner),
                    client.encode(value),
                    max(1, int(timeout * 1000)),
                )
            )
        with _local_guard:
            if self.backend.get(self.key) != self.owner:
                return False
            self.backend.set(key, value, timeout=timeout)
            return True

    def release(self):
        if self.client is not None:
            client = self.client
            return bool(
                client.get_client(write=True).eval(
                    RELEASE, 1, client.make_key(self.key), client.encode(self.owner)
                )
            )
        with _local_guard:
            if self.backend.get(self.key) != self.owner:
                return False
            self.backend.delete(self.key)
            return True
