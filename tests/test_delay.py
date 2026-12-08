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
    # The bridge stalls for 7 s: no new reading, agePower grows second by second ...
    t = feed(tracker, t, 7, lambda i: 12000 + i * 1000)
    # ... and afterwards every reading comes 7 s late.
    t = feed(tracker, t, 61, 18000)
    assert tracker.clock_steps == 0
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


def current(i: int) -> int:
    """agePower of current readings on the real-time setting: 1-3 s, a new reading every second."""
    return 1000 + (i % 3) * 1000


def test_clock_step_is_not_a_delay() -> None:
    """08.12.2026 13:05:33: agePower went from 2 s to 32 s from one poll to the next."""
    tracker = DelayTracker(margin=4, hold=120)
    t = feed(tracker, 0, 3600, current)
    assert tracker.baseline == 1.0
    t = feed(tracker, t, 600, lambda i: 30000 + current(i))
    assert tracker.clock_steps == 1
    assert tracker.last_clock_step is not None and tracker.last_clock_step[1] > 25
    assert tracker.clock_offset == 30.0  # lowered to fit the baseline exactly
    assert tracker.delay == 0.0
    assert tracker.delayed is False
    assert tracker.raw_window_min == 31.0
    assert tracker.window_min == 1.0


def test_clock_step_with_a_baseline_above_the_age() -> None:
    """A fixed baseline above the real age: the offset is cut so the corrected age meets it."""
    tracker = DelayTracker(margin=4, hold=0, fixed_baseline=11.0)
    t = feed(tracker, 0, 120, current)
    t = feed(tracker, t, 120, lambda i: 30000 + current(i))
    assert tracker.clock_steps == 1
    assert tracker.clock_offset == 20.0
    assert tracker.delay == 0.0
    assert tracker.delayed is False


def test_backlog_after_a_clock_step_is_detected() -> None:
    tracker = DelayTracker(margin=4, hold=0)
    t = feed(tracker, 0, 3600, current)
    t = feed(tracker, t, 120, lambda i: 30000 + current(i))
    t = feed(tracker, t, 10, lambda i: 33000 + i * 1000)  # stall of 10 s
    feed(tracker, t, 61, lambda i: 40000 + current(i))
    assert tracker.clock_steps == 1
    assert tracker.delay == 10.0
    assert tracker.delayed is True


def test_clock_step_back_removes_the_offset() -> None:
    tracker = DelayTracker(margin=4, hold=0)
    t = feed(tracker, 0, 3600, current)
    t = feed(tracker, t, 120, lambda i: 30000 + current(i))
    assert tracker.clock_offset == 30.0
    feed(tracker, t, 120, current)
    assert tracker.clock_offset == 0.0
    assert tracker.delay == 0.0
    assert tracker.clock_steps == 1  # only steps forward are counted


def test_step_across_a_gap_counts_as_delay() -> None:
    """Without polls in between, a higher agePower may be a real backlog."""
    tracker = DelayTracker(margin=4, hold=0)
    t = feed(tracker, 0, 3600, current)
    feed(tracker, t + 64, 61, lambda i: 10000 + current(i))  # 64 s without a reply
    assert tracker.clock_steps == 0
    assert tracker.delay == 10.0
    assert tracker.delayed is True


def test_slow_reply_widens_the_tolerance() -> None:
    tracker = DelayTracker(margin=4, hold=0)
    tracker.add(0.0, HOUR, 2000, latency=0.05)
    tracker.add(1.0, HOUR + 1, 6000, latency=4.0)  # 3 s backwards, but the reply took 4 s
    assert tracker.clock_steps == 0
    tracker.add(2.0, HOUR + 2, 10000, latency=0.05)  # 3 s backwards, but the last reply took 4 s
    assert tracker.clock_steps == 0
    tracker.add(3.0, HOUR + 3, 14000, latency=0.05)  # 3 s backwards with fast replies
    assert tracker.clock_steps == 1


def test_saw_tooth_and_new_readings_are_no_clock_step() -> None:
    tracker = DelayTracker(margin=4, hold=0)
    feed(tracker, 0, 3600, lambda i: 12000 + (i % 60) * 1000)
    feed(tracker, 3600, 600, lambda i: 12000 + (i % 7) * 1000, step=0.5)
    assert tracker.clock_steps == 0
    assert tracker.clock_offset == 0.0


def test_restored_offset_that_still_fits_is_kept() -> None:
    history = [[HOUR - (i + 1) * BUCKET, 1.0, 3600] for i in range(24)]
    tracker = DelayTracker(margin=4, hold=0, history=history, clock_offset=30.0)
    feed(tracker, 0, 61, lambda i: 30000 + current(i))
    assert tracker.clock_offset == 30.0
    assert tracker.delay == 0.0


def test_restored_offset_that_no_longer_fits_is_dropped() -> None:
    """The clock was set right while Home Assistant was down."""
    history = [[HOUR - (i + 1) * BUCKET, 1.0, 3600] for i in range(24)]
    tracker = DelayTracker(margin=4, hold=0, history=history, clock_offset=30.0)
    tracker.add(0, HOUR, 1000)
    assert tracker.clock_offset == 0.0
    assert tracker.delay == 0.0


def test_restored_offset_does_not_hide_a_backlog() -> None:
    history = [[HOUR - (i + 1) * BUCKET, 1.0, 3600] for i in range(24)]
    tracker = DelayTracker(margin=4, hold=0, history=history, clock_offset=30.0)
    feed(tracker, 0, 61, lambda i: 41000 + current(i))
    assert tracker.delay == 11.0
    assert tracker.delayed is True


def test_bad_stored_offset_is_ignored() -> None:
    for bad in (None, "30", True, -5, float("nan"), float("inf")):
        assert DelayTracker(margin=4, hold=0, clock_offset=bad).clock_offset == 0.0
