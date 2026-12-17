import pandas as pd
import pytest

from cortexforge.defaults import ISOLATION_GUARD_S, MIN_MEASUREMENT_SAMPLES
from cortexforge.planner.generators.experiment_scenario import ExperimentScenario
from cortexforge.time_frequency import (
    longest_isolated_interval,
    regions_overlap,
    time_frequency_region,
)


def make_scenario(duration=30):
    return ExperimentScenario(
        tx_nodes=["mnode1", "mnode2"],
        duration=duration,
        rx_sample_rate=5_000_000,
        modulations=["BPSK", "QPSK", "16QAM"],
        amplitudes=[0.3, 0.6, 0.9],
        symbol_rates=[500_000, 1_000_000],
        roll_offs=[0.1, 0.35],
    )


def test_arbitrary_number_of_signals():
    scenario = make_scenario()

    df = scenario.generate_table(
        n_signals=137,
        seed=42,
    )

    assert len(df) == 137


def test_only_requested_parameter_values_are_used():
    scenario = make_scenario()

    df = scenario.generate_table(
        n_signals=200,
        seed=42,
    )

    assert set(df["radio"]) <= {"mnode1", "mnode2"}
    assert set(df["modulation"]) <= {"BPSK", "QPSK", "16QAM"}
    assert set(df["amplitude"]) <= {0.3, 0.6, 0.9}
    assert set(df["symbol_rate"]) <= {500_000, 1_000_000}
    assert set(df["roll_off"]) <= {0.1, 0.35}


def test_overlapping_signals_have_isolated_intervals():
    scenario = make_scenario(duration=5)
    scenario.overlap_probability = 1.0

    df = scenario.generate_table(
        n_signals=100,
        allow_overlap=True,
        seed=42,
    )

    regions = [
        time_frequency_region(
            {
                **row,
                "start_time_s": row["start_time"],
            },
            scenario.rx_sample_rate,
        )
        for row in df.to_dict("records")
    ]

    guard = round(ISOLATION_GUARD_S * scenario.rx_sample_rate)

    for idx in range(len(regions)):
        interval = longest_isolated_interval(idx, regions, guard)

        assert interval is not None

        start, end = interval

        assert end - start >= MIN_MEASUREMENT_SAMPLES


def test_overlapping_timeline_contains_overlaps():
    scenario = make_scenario(duration=30)

    def count_overlaps(df):
        regions = [
            time_frequency_region(
                {
                    **row,
                    "start_time_s": row["start_time"],
                },
                scenario.rx_sample_rate,
            )
            for row in df.to_dict("records")
        ]

        return sum(
            regions_overlap(a, b)
            for i, a in enumerate(regions)
            for b in regions[i + 1 :]
        )

    random_df = scenario.generate_table(
        n_signals=100,
        allow_overlap=True,
        seed=42,
    )

    scenario.overlap_probability = 1.0

    intentional_df = scenario.generate_table(
        n_signals=100,
        allow_overlap=True,
        seed=42,
    )

    assert count_overlaps(intentional_df) > count_overlaps(random_df)


def test_partial_observation():
    parameters = {
        "tx_nodes": ["mnode1"],
        "duration": 30,
        "rx_sample_rate": 4_000_000,
        "modulations": ["QPSK"],
        "amplitudes": [0.6],
        "symbol_rates": [1_000_000],
        "roll_offs": [0.5],
    }

    generation = {
        "n_signals": 10,
        "tx_center_frequency": 2_450_000_000,
        "tx_frequencies": [2_452_000_000],
        "seed": 42,
    }

    scenario = ExperimentScenario(**parameters)

    with pytest.raises(ValueError, match="spectral visibility"):
        scenario.generate_table(**generation)

    scenario = ExperimentScenario(
        **parameters,
        allow_partial_observation=True,
    )

    df = scenario.generate_table(**generation)

    assert len(df) == 10
    assert (df["tx_frequency"] == 2_452_000_000).all()


def test_burst_duration_too_short():
    with pytest.raises(
        ValueError,
        match="Minimum burst duration",
    ):
        ExperimentScenario(
            tx_nodes=["mnode1"],
            duration=30,
            rx_sample_rate=5_000_000,
            modulations=["BPSK"],
            amplitudes=[0.6],
            symbol_rates=[500_000],
            roll_offs=[0.35],
            burst_duration_range_s=(0.001, 0.002),
        )


def test_overlapping_timeline_is_reproducible():
    a = make_scenario(duration=5).generate_table(
        n_signals=100,
        allow_overlap=True,
        seed=42,
    )

    b = make_scenario(duration=5).generate_table(
        n_signals=100,
        allow_overlap=True,
        seed=42,
    )

    pd.testing.assert_frame_equal(a, b)


def test_no_collision_on_same_transmitter():
    scenario = make_scenario(duration=5)
    scenario.overlap_probability = 1.0

    df = scenario.generate_table(
        n_signals=100,
        allow_overlap=True,
        seed=42,
    )

    for _, signals in df.groupby("radio"):
        signals = signals.sort_values("start_time")

        starts = signals["start_time"].to_numpy()
        ends = starts + signals["duration_s"].to_numpy()

        gaps = starts[1:] - ends[:-1]

        assert (gaps >= scenario.min_burst_gap_s - 1e-9).all()


def test_same_seed_is_reproducible():
    a = make_scenario().generate_table(
        n_signals=100,
        seed=42,
    )

    b = make_scenario().generate_table(
        n_signals=100,
        seed=42,
    )

    pd.testing.assert_frame_equal(a, b)


def test_rf_sampling_is_independent_from_timeline_placement():
    short = make_scenario(duration=20)
    long = make_scenario(duration=40)

    a = short.generate_table(
        n_signals=100,
        seed=42,
    )

    b = long.generate_table(
        n_signals=100,
        seed=42,
    )

    parameter_columns = [
        "radio",
        "duration_s",
        "modulation",
        "amplitude",
        "roll_off",
        "symbol_rate",
    ]

    a_params = (
        a[parameter_columns].sort_values(parameter_columns).reset_index(drop=True)
    )

    b_params = (
        b[parameter_columns].sort_values(parameter_columns).reset_index(drop=True)
    )

    pd.testing.assert_frame_equal(
        a_params,
        b_params,
    )


@pytest.mark.parametrize(
    "amplitude",
    [-1.0, 0.0, 1.01, 2.0],
)
def test_invalid_amplitudes_are_rejected(amplitude):
    with pytest.raises(ValueError):
        ExperimentScenario(
            tx_nodes=["mnode1"],
            duration=30,
            rx_sample_rate=5_000_000,
            modulations=["BPSK"],
            amplitudes=[amplitude],
            symbol_rates=[1_000_000],
            roll_offs=[0.35],
        )
