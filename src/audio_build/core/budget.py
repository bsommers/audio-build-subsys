"""Call and spend caps checked before any paid request (G6)."""

from __future__ import annotations

import threading

from audio_build.errors import BudgetExceeded
from audio_build.models import CostEstimate

_ROUNDING = 1e-9


class Budget:
    """Process- or build-wide counter. Reservations are never refunded."""

    def __init__(self, *, max_calls: int, max_cost_usd: float | None = None) -> None:
        self.max_calls = max_calls
        self.max_cost_usd = max_cost_usd
        self.calls = 0
        self.spent_usd = 0.0  # known costs only
        self._lock = threading.Lock()

    def check_and_reserve(
        self, estimate: CostEstimate, *, max_cost_usd: float | None = None, calls: int = 1
    ) -> None:
        """Reserve `calls` and `estimate`, or raise without reserving anything."""
        with self._lock:
            if self.calls + calls > self.max_calls:
                raise BudgetExceeded(
                    f"Call budget exhausted ({self.calls} of {self.max_calls} used)",
                    hint="Raise AUDIO_BUILD_MAX_CALLS",
                )
            capped = max_cost_usd is not None or self.max_cost_usd is not None
            if estimate.usd is None:
                if capped:
                    raise BudgetExceeded(
                        "A cost cap is set but the cost cannot be estimated", hint="cost unknown"
                    )
            else:
                if max_cost_usd is not None and estimate.usd > max_cost_usd + _ROUNDING:
                    raise BudgetExceeded(
                        f"Estimated ${estimate.usd:.2f} exceeds the ${max_cost_usd:.2f} cap"
                    )
                total = self.spent_usd + estimate.usd
                if self.max_cost_usd is not None and total > self.max_cost_usd + _ROUNDING:
                    raise BudgetExceeded(
                        f"Spend would reach ${total:.2f}, over the ${self.max_cost_usd:.2f} cap"
                    )
                self.spent_usd = total
            self.calls += calls
