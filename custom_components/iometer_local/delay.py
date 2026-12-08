"""Detection of delayed readings, based on the bridge's agePower.

``agePower`` (``/v1/json``) is the time in milliseconds since the bridge received the last
power reading. It rises by the size of a backlog when the bridge's publishing path has been
stalled. But it is not a pure age: it also contains the error of the clock that time-stamps
the readings. On firmware ``app:build-110.5`` that clock is set every six hours, and agePower
steps by a few seconds each time, once by 30 s, while the readings themselves stay on time.

Both effects can be told apart. Subtracting agePower from the time of the request gives the
moment the latest reading was received. A backlog never moves that moment backwards: while the
bridge is stalled, agePower grows second by second, and afterwards the readings come in order,
only late. A clock step does move it backwards, from one poll to the next: the newest reading
would have been received before the previous one. Such a step is added to a clock offset, and
the offset is subtracted from agePower before it is compared with the baseline. Steps across a
gap in polling are not trusted and count as delay.

The offset never goes below zero and is only ever lowered automatically: as soon as the
corrected age falls below the baseline, the offset is reduced by the difference. So a clock
that steps back, or an offset restored after a restart that no longer fits, cannot hide a real
backlog for longer than one poll.

In the energy-saving update setting the bridge only publishes significant changes, and
agePower grows between two published readings (saw tooth). The minimum over a window is the
age at which a reading was published, which is what is compared with the baseline.

The baseline is either set by the user or learned: the 10th percentile of the hourly minima
of the corrected age over the last 7 days. A backlog that lasts a few days does not move it.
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
STEP_MIN = 2.5  # s, backward jump of the receive time that counts as a clock step
MAX_GAP = 5.0  # s, polls further apart than this are a gap: no step detection across it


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
        clock_offset: Any = 0.0,
        max_gap: float = MAX_GAP,
    ) -> None:
        """Initialize the tracker.

        margin: seconds above the baseline that count as delayed.
        hold: seconds the margin must be exceeded before ``delayed`` turns on.
        fixed_baseline: baseline in seconds, None or 0 to learn it.
        history: exported hourly minima ``[[start, minimum, samples], ...]`` to restore.
        clock_offset: stored clock offset in seconds to restore.
        max_gap: polls further apart than this many seconds are not checked for clock steps.
        """
        self.margin = margin
        self.hold = hold
        self.fixed_baseline = fixed_baseline if fixed_baseline else None
        self.window = window
        self.max_gap = max_gap
        self._samples: deque[tuple[float, float]] = deque()  # (monotonic, raw age s)
        self._buckets: deque[_Bucket] = deque(maxlen=HISTORY_BUCKETS)
        self._current: _Bucket | None = None
        self._over_since: float | None = None
        self._now = 0.0
        self._previous: tuple[float, float, float] | None = None  # (monotonic, raw age s, latency s)
        self.last_age: float | None = None
        self.clock_offset = 0.0
        self.clock_steps = 0
        self.last_clock_step: tuple[float, float] | None = None  # (wall clock, size s)
        self.new_clock_step: float | None = None  # size of a step found by the last add()
        if (
            isinstance(clock_offset, (int, float))
            and not isinstance(clock_offset, bool)
            and math.isfinite(clock_offset)
            and clock_offset > 0
        ):
            self.clock_offset = float(clock_offset)
        for entry in history or []:
            try:
                start, minimum, samples = float(entry[0]), float(entry[1]), int(entry[2])
            except (TypeError, ValueError, IndexError):
                continue
            if math.isfinite(minimum) and minimum >= 0:
                self._buckets.append(_Bucket(start, minimum, samples))

    def add(self, monotonic: float, wall: float, age_ms: Any, latency: float = 0.0) -> bool:
        """Add one agePower sample.

        monotonic: time of the request, best the middle between sending it and the reply.
        latency: duration of the request in seconds; widens the tolerance of the step check.

        Returns True when state worth storing changed: an hourly bucket was closed or a clock
        step was found.
        """
        self.new_clock_step = None
        if isinstance(age_ms, bool) or not isinstance(age_ms, (int, float)) or age_ms < 0:
            return False
        age = float(age_ms) / 1000
        latency = max(0.0, float(latency))
        self.last_age = age

        if self._previous is not None:
            previous_time, previous_age, previous_latency = self._previous
            elapsed = monotonic - previous_time
            if 0 < elapsed <= self.max_gap:
                # How far the receive time of the latest reading moved backwards.
                backwards = age - previous_age - elapsed
                if backwards > STEP_MIN + (latency + previous_latency) / 2:
                    # Measured against the age at publication before the step: a new reading
                    # that arrived with the step would otherwise hide part of it. Too large an
                    # estimate is cut back below, against the baseline.
                    size = max(backwards, age - self._raw_window_min())
                    self.clock_offset += size
                    self.clock_steps += 1
                    self.last_clock_step = (wall, size)
                    self.new_clock_step = size
                    self._samples.clear()  # the ages in the window must share one offset
        self._previous = (monotonic, age, latency)

        self._samples.append((monotonic, age))
        while self._samples and monotonic - self._samples[0][0] > self.window:
            self._samples.popleft()

        baseline = self.baseline
        if self.clock_offset > 0 and baseline is not None:
            excess = baseline - (self._raw_window_min() - self.clock_offset)
            if excess > 0:
                self.clock_offset = max(0.0, self.clock_offset - excess)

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
        return closed or self.new_clock_step is not None

    def _raw_window_min(self) -> float:
        return min(age for _, age in self._samples)

    @property
    def raw_window_min(self) -> float | None:
        """Lowest agePower in the window as the bridge reports it, in seconds."""
        return self._raw_window_min() if self._samples else None

    @property
    def window_min(self) -> float | None:
        """Lowest agePower in the window minus the clock offset: the age at publication."""
        raw = self.raw_window_min
        return None if raw is None else raw - self.clock_offset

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
            "raw_window_min": self.raw_window_min,
            "window_min": self.window_min,
            "clock_offset": self.clock_offset,
            "clock_steps": self.clock_steps,
            "last_clock_step": list(self.last_clock_step) if self.last_clock_step else None,
            "baseline": self.baseline,
            "learned_baseline": self.learned_baseline,
            "fixed_baseline": self.fixed_baseline,
            "delay": self.delay,
            "delayed": self.delayed,
            "margin": self.margin,
            "hold": self.hold,
            "history_hours": len(self._buckets),
        }
