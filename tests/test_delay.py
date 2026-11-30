"""Tests of the delay detection."""

from __future__ import annotations

from custom_components.iometer_local.delay import BUCKET, DelayTracker

HOUR = 1_800_000_000.0 - (1_800_000_000.0 % BUCKET)


def feed(tracker: DelayTracker, start: float, seconds: int, age_ms, step: float = 1.0, wall0: float = HOUR) -> float:
    t = start
    for i in range(int(seconds / step)):
        value = age_ms(i) if callable(age_ms) else age_ms
        tracker.add(t, wall0 + t, value)
        t += step
    return t


def test_unknown_until_enough_samples() -> None:
    tracker = DelayTracker(margin=4, hold=0)
    assert tracker.baseline is None and tracker.delay is None and tracker.delayed is None
    feed(tracker, 0, 5, 12000)
    assert tracker.baseline is None  # first partial hour needs 10 samples
    feed(tracker, 5, 10, 12000)
    assert tracker.baseline == 12.0
    assert tracker.delay == 0.0
    assert tracker.delayed is False


def test_backlog_detected_after_hold() -> None:
    tracker = DelayTracker(margin=4, hold=120)
    t = feed(tracker, 0, 600, 11000)  # 10 min of current readings
    t = feed(tracker, t, 61, 18000)  # backlog of 7 s, window has flushed the old values
    assert tracker.delay == 7.0
    assert tracker.delayed is False  # not yet held for 120 s
    t = feed(tracker, t, 120, 18000)
    assert tracker.delayed is True
    feed(tracker, t, 61, 11000)
    assert tracker.delay == 0.0
    assert tracker.delayed is False


def test_energy_saving_saw_tooth_is_not_a_delay() -> None:
    """In energy saving, agePower grows up to ~60 s between readings."""
    tracker = DelayTracker(margin=4, hold=0)
    feed(tracker, 0, 3600, lambda i: 12000 + (i % 60) * 1000)
    assert tracker.baseline == 12.0
    assert tracker.delay == 0.0
    assert tracker.delayed is False


def test_learned_baseline_survives_a_long_backlog() -> None:
    """A backlog over many hours of a week does not move the 10th percentile."""
    history = [[HOUR - (i + 1) * BUCKET, 11.0, 3600] for i in range(100)]
    history += [[HOUR - (i + 101) * BUCKET, 18.0, 3600] for i in range(48)]
    tracker = DelayTracker(margin=4, hold=0, history=history)
    feed(tracker, 0, 120, 18000)
    assert tracker.baseline == 11.0
    assert tracker.delay == 7.0
    assert tracker.delayed is True


def test_fixed_baseline_wins() -> None:
    tracker = DelayTracker(margin=4, hold=0, fixed_baseline=11.0)
    feed(tracker, 0, 61, 16000)
    assert tracker.baseline == 11.0
    assert tracker.delay == 5.0
    assert tracker.delayed is True


def test_export_and_restore_round_trip() -> None:
    tracker = DelayTracker(margin=4, hold=0)
    feed(tracker, 0, int(2 * BUCKET), 11000, step=10.0)
    exported = tracker.export()
    assert len(exported) == 2
    restored = DelayTracker(margin=4, hold=0, history=exported)
    assert restored.learned_baseline == 11.0


def test_garbage_is_ignored() -> None:
    tracker = DelayTracker(margin=4, hold=0, history=[["x"], [1, "nan", 1], [1, -5, 1]])
    for bad in (None, "12", True, -1):
        assert tracker.add(0, HOUR, bad) is False
    assert tracker.last_age is None
