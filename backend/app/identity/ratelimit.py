"""Small in-memory limiter for failed sign-in attempts (per client address).

Access keys carry 256 bits of randomness, so guessing one is not realistic; the
limiter mainly stops a script from hammering the sign-in endpoint. It is
in-memory, so it resets on restart and is per process. Behind a reverse proxy
every client would share one address; this prototype is meant to run locally.
"""

import threading
import time
from collections import deque


class SignInLimiter:
    def __init__(self, max_failures: int = 10, window_seconds: float = 300, clock=time.monotonic):
        self.max_failures = max_failures
        self.window = window_seconds
        self._clock = clock
        self._failures: dict[str, deque] = {}
        self._lock = threading.Lock()

    def _trim(self, key: str) -> deque:
        q = self._failures.setdefault(key, deque())
        cutoff = self._clock() - self.window
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._trim(key)) >= self.max_failures

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._trim(key).append(self._clock())

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
