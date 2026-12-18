from cortexforge.time_frequency import (
    isolated_intervals,
    longest_isolated_interval,
)


def test_no_overlap():
    regions = [
        (0, 100, -1, 1),
        (0, 100, 2, 4),
    ]

    assert isolated_intervals(0, regions) == [(0, 100)]


def test_partial_overlap():
    regions = [
        (0, 100, -1, 1),
        (50, 150, -1, 1),
    ]

    assert isolated_intervals(0, regions) == [(0, 50)]
    assert isolated_intervals(1, regions) == [(100, 150)]


def test_full_overlap():
    regions = [
        (0, 100, -1, 1),
        (0, 100, -1, 1),
    ]

    assert isolated_intervals(0, regions) == []
    assert longest_isolated_interval(0, regions) is None


def test_multiple_interferers():
    regions = [
        (0, 100, -1, 1),
        (20, 40, -1, 1),
        (30, 60, -1, 1),
        (75, 85, -1, 1),
    ]

    assert isolated_intervals(0, regions) == [
        (0, 20),
        (60, 75),
        (85, 100),
    ]

    assert longest_isolated_interval(0, regions) == (0, 20)


def test_touching_boundaries():
    regions = [
        (0, 100, -1, 1),
        (100, 200, -1, 1),
        (0, 100, 1, 2),
    ]

    assert isolated_intervals(0, regions) == [(0, 100)]


def test_longest_isolated_interval():
    regions = [
        (0, 100, -1, 1),
        (10, 30, -1, 1),
        (70, 90, -1, 1),
    ]

    assert longest_isolated_interval(0, regions) == (30, 70)


def test_isolation_with_guard():
    regions = [
        (0, 100, -1, 1),
        (50, 150, -1, 1),
    ]

    assert isolated_intervals(0, regions, 5) == [(0, 45)]
    assert isolated_intervals(1, regions, 5) == [(105, 150)]


def test_temporal_isolation():
    regions = [
        (0, 100, -1, 1),
        (50, 150, 2, 4),
    ]

    assert isolated_intervals(0, regions) == [(0, 100)]

    assert isolated_intervals(0, regions, temporal_only=True) == [(0, 50)]
