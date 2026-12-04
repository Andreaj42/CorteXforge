import numpy as np
import pytest

from cortexforge.forge.utils.compute_baseline import (
    measure_band_power,
)


@pytest.mark.parametrize(
    "low, high, expected_low, expected_high",
    [
        (-2e6, 2e6, -2e6, 2e6),
        (3e6, 7e6, 3e6, 5e6),
        (-7e6, -3e6, -5e6, -3e6),
        (-8e6, 8e6, -5e6, 5e6),
    ],
)
def test_partial_band_power(
    tmp_path,
    low,
    high,
    expected_low,
    expected_high,
):
    fs = 10e6
    fc = 2.45e9
    n = 16384

    rng = np.random.default_rng(42)
    iq = rng.integers(-1000, 1000, size=2 * n, dtype=np.int16)

    path = tmp_path / "test.sigmf-data"
    iq.astype("<i2").tofile(path)

    stats = measure_band_power(
        path=path,
        sample_start=0,
        sample_count=n,
        sample_rate=fs,
        center_frequency=fc,
        freq_low=fc + low,
        freq_high=fc + high,
    )

    reference = measure_band_power(
        path=path,
        sample_start=0,
        sample_count=n,
        sample_rate=fs,
        center_frequency=fc,
        freq_low=fc + expected_low,
        freq_high=fc + expected_high,
    )

    assert stats["freq_low"] == fc + expected_low
    assert stats["freq_high"] == fc + expected_high

    assert stats["bandwidth_hz"] == (expected_high - expected_low)

    assert stats["mean_power"] == pytest.approx(reference["mean_power"])


@pytest.mark.parametrize(
    "low, high",
    [
        (6e6, 8e6),
        (-8e6, -6e6),
        (5e6, 7e6),
        (-7e6, -5e6),
    ],
)
def test_band_outside_rx(low, high):
    with pytest.raises(ValueError, match="outside RX bandwidth"):
        measure_band_power(
            path="unused.sigmf-data",
            sample_start=0,
            sample_count=16384,
            sample_rate=10e6,
            center_frequency=2.45e9,
            freq_low=2.45e9 + low,
            freq_high=2.45e9 + high,
        )
