"""Detection of delayed readings, based on the bridge's agePower.

``agePower`` (``/v1/json``) is the time in milliseconds since the bridge received the last
power reading. On firmware ``app:build-110.5`` it carries a constant offset of about 7 s
(11-12 s while readings are current) and rises by exactly the size of a backlog when the
bridge's publishing path has been stalled. So the absolute value says little, but the
deviation from the normal value is a reliable measure of how late readings are.

In the energy-saving update setting the bridge only publishes significant changes, and
agePower grows between two published readings (saw tooth). The minimum over a window is the
age at which a reading was published, which is what is compared with the baseline.

The baseline is either set by the user or learned: the 10th percentile of the hourly minima
of the last 7 days. A backlog that lasts a few days does not move it.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
from typing import Any

WINDOW = 60.0  # s, window for the age at publication
BUCKET = 3600.0  # s, one history entry per hour
HISTORY_BUCKETS = 7 * 24  # 7 days
PERCENTILE = 0.10
MIN_SAMPLES_FIRST_BUCKET = 10  # window minima before a partial first hour counts


@dataclass(slots=True)
class _Bucket:
    start: float  # wall clock, s
    minimum: float  # s
    samples: int


class DelayTracker:
    """Estimates how late the bridge delivers its readings."""

    def __init__(
        self,
        margin: float,
        hold: float,
        fixed_baseline: float | None = None,
        history: list[list[float]] | None = None,
        window: float = WINDOW,
    ) -> None:
        """Initialize the tracker.

        margin: seconds above the baseline that count as delayed.
        hold: seconds the margin must be exceeded before ``delayed`` turns on.
        fixed_baseline: baseline in seconds, None or 0 to learn it.
        history: exported hourly minima ``[[start, minimum, samples], ...]`` to restore.
        """
        self.margin = margin
        self.hold = hold
        self.fixed_baseline = fixed_baseline if fixed_baseline else None
        self.window = window
        self._samples: deque[tuple[float, float]] = deque()  # (monotonic, age s)
        self._buckets: deque[_Bucket] = deque(maxlen=HISTORY_BUCKETS)
        self._current: _Bucket | None = None
        self._over_since: float | None = None
        self._now = 0.0
        self.last_age: float | None = None
        for entry in history or []:
            try:
                start, minimum, samples = float(entry[0]), float(entry[1]), int(entry[2])
            except (TypeError, ValueError, IndexError):
                continue
            if math.isfinite(minimum) and minimum >= 0:
                self._buckets.append(_Bucket(start, minimum, samples))

    def add(self, monotonic: float, wall: float, age_ms: Any) -> bool:
        """Add one agePower sample. Returns True when an hourly bucket was closed."""
        if isinstance(age_ms, bool) or not isinstance(age_ms, (int, float)) or age_ms < 0:
            return False
        age = float(age_ms) / 1000
        self.last_age = age
        self._samples.append((monotonic, age))
        while self._samples and monotonic - self._samples[0][0] > self.window:
            self._samples.popleft()
        window_min = self.window_min
        assert window_min is not None

        closed = False
        bucket_start = wall - (wall % BUCKET)
        if self._current is None or self._current.start != bucket_start:
            if self._current is not None:
                self._buckets.append(self._current)
                closed = True
            self._current = _Bucket(bucket_start, window_min, 0)
        self._current.minimum = min(self._current.minimum, window_min)
        self._current.samples += 1

        delay = self.delay
        if delay is not None and delay > self.margin:
            if self._over_since is None:
                self._over_since = monotonic
        else:
            self._over_since = None
        self._now = monotonic
        return closed

    @property
    def window_min(self) -> float | None:
        """Lowest agePower in the window, in seconds: the age at publication."""
        return min(age for _, age in self._samples) if self._samples else None

    @property
    def learned_baseline(self) -> float | None:
        """Baseline learned from the history, in seconds."""
        minima = [b.minimum for b in self._buckets]
        if self._current is not None and (self._current.samples >= MIN_SAMPLES_FIRST_BUCKET or minima):
            minima.append(self._current.minimum)
        if not minima:
            return None
        minima.sort()
        return minima[int(PERCENTILE * (len(minima) - 1))]

    @property
    def baseline(self) -> float | None:
        """Baseline in seconds: fixed by the user or learned."""
        return self.fixed_baseline if self.fixed_baseline else self.learned_baseline

    @property
    def delay(self) -> float | None:
        """Estimated delay of the readings in seconds."""
        window_min, baseline = self.window_min, self.baseline
        if window_min is None or baseline is None:
            return None
        return max(0.0, window_min - baseline)

    @property
    def delayed(self) -> bool | None:
        """True once the delay has exceeded the margin for the hold time."""
        if self.delay is None:
            return None
        if self._over_since is None:
            return False
        return self._now - self._over_since >= self.hold

    def export(self) -> list[list[float]]:
        """Hourly minima for storage, including the current hour."""
        buckets = list(self._buckets)
        if self._current is not None:
            buckets.append(self._current)
        return [[b.start, round(b.minimum, 3), b.samples] for b in buckets[-HISTORY_BUCKETS:]]

    def as_dict(self) -> dict[str, Any]:
        """State for diagnostics."""
        return {
            "last_age": self.last_age,
            "window_min": self.window_min,
            "baseline": self.baseline,
            "learned_baseline": self.learned_baseline,
            "fixed_baseline": self.fixed_baseline,
            "delay": self.delay,
            "delayed": self.delayed,
            "margin": self.margin,
            "hold": self.hold,
            "history_hours": len(self._buckets),
        }
