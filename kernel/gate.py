"""S3 control, part 3: the usage gate. Plain code.

When any call comes back usage_limited (the subscription's rate window is spent), the gate
closes: no NEW call may start anywhere in the unit. Calls already running are left to finish
(killing them would waste what they've done). We can't observe when the limit clears, so the
gate doesn't reopen by itself: the unit stops as usage_limited and is re-run after the reset.
"""

from __future__ import annotations

import threading


class UsageGate:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reason: str | None = None
        self.closed_by: str | None = None  # the call that hit the limit

    def close(self, reason: str, call_id: str | None = None) -> bool:
        """Close the gate; True if this call closed it (the first to hit the limit)."""
        with self._lock:
            if self.reason is not None:
                return False
            self.reason, self.closed_by = reason or "usage limit reached", call_id
            return True

    def is_open(self) -> bool:
        with self._lock:
            return self.reason is None
