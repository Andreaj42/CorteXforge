import random
from collections.abc import Sequence
from itertools import product

import pandas as pd

from cortexforge.defaults import ISOLATION_GUARD_S, MIN_MEASUREMENT_SAMPLES
from cortexforge.modulations import SUPPORTED_MODULATIONS, normalize_modulations
from cortexforge.planner.defaults import (
    DEFAULT_BURST_DURATION_RANGE_S,
    DEFAULT_MIN_BURST_GAP_S,
    DEFAULT_TX_SAMPLE_RATE,
    DEFAULT_WARMUP_TIME_S,
)
from cortexforge.time_frequency import (
    fits_frequency_band,
    frequency_bounds,
    longest_isolated_interval,
    observable_frequency_bounds,
    regions_overlap,
    spectral_overlap_ratio,
    spectral_visibility,
    time_frequency_region,
)


class ExperimentScenario:
    """
    Generate a pseudo-random experiment schedule.

    Constraints:
    - Signals start no earlier than warmup_time.
    - Signals end within the experiment duration.
    - Bursts from the same transmitter cannot overlap.
    - Each signal has a sufficiently long isolated interval.
    - Signal parameters are sampled independently of their placement.
    - The receiver configuration is fixed throughout the experiment.
    """

    def __init__(
        self,
        tx_nodes: list[str],
        duration: float,
        rx_sample_rate: int,
        amplitudes: Sequence[float],
        symbol_rates: Sequence[float],
        roll_offs: Sequence[float],
        modulations: list[str] | None = None,
        warmup_time: float = DEFAULT_WARMUP_TIME_S,
        tx_sample_rate: int = DEFAULT_TX_SAMPLE_RATE,
        min_burst_gap_s: float = DEFAULT_MIN_BURST_GAP_S,
        burst_duration_range_s: tuple[float, float] = (DEFAULT_BURST_DURATION_RANGE_S),
        rx_center_frequency: int = 2_450_000_000,
        allow_partial_observation: bool = False,
        min_visibility_ratio: float = 0.2,
        overlap_probability: float = 0.0,
        temporal_overlap_range: tuple[float, float] = (0.2, 0.8),
        spectral_overlap_range: tuple[float, float] | None = None,
    ):
        if not tx_nodes:
            raise ValueError("At least one transmitter node must be provided.")
        if len(set(tx_nodes)) != len(tx_nodes):
            raise ValueError("Transmitter nodes must be unique.")
        self.tx_nodes = list(tx_nodes)
        if warmup_time >= duration:
            raise ValueError("warmup_time must be strictly less than total duration.")
        if min_burst_gap_s < 0:
            raise ValueError("min_burst_gap_s must be greater than or equal to 0.")
        if rx_sample_rate <= 0:
            raise ValueError("RX sample rate must be strictly positive.")
        self.duration = duration
        self.rx_sample_rate = rx_sample_rate
        self.rx_center_frequency = rx_center_frequency
        self.warmup_time = warmup_time
        self.min_burst_gap_s = min_burst_gap_s
        selected_modulations = (
            SUPPORTED_MODULATIONS if modulations is None else modulations
        )
        self.modulations = self._validate_modulations(selected_modulations)
        self.amplitudes = list(amplitudes)
        self.symbol_rates = list(symbol_rates)
        self.roll_offs = list(roll_offs)
        if tx_sample_rate <= 0:
            raise ValueError("TX sample rate must be strictly positive.")
        self.tx_sample_rate = tx_sample_rate
        min_duration, max_duration = burst_duration_range_s
        if not 0 < min_duration <= max_duration:
            raise ValueError("Invalid burst duration range.")
        if max_duration > self.duration - self.warmup_time:
            raise ValueError("Maximum burst duration exceeds the experiment window.")
        if not 0 < min_visibility_ratio <= 1:
            raise ValueError("Minimum visibility ratio must belong to (0, 1].")
        self.allow_partial_observation = allow_partial_observation
        self.min_visibility_ratio = min_visibility_ratio
        if not 0 <= overlap_probability <= 1:
            raise ValueError("Overlap probability must belong to [0, 1].")
        min_overlap, max_overlap = temporal_overlap_range
        if not 0 < min_overlap <= max_overlap <= 1:
            raise ValueError("Invalid temporal overlap range.")
        self.overlap_probability = overlap_probability
        if spectral_overlap_range is not None:
            low, high = spectral_overlap_range
            if not 0 <= low <= high <= 1:
                raise ValueError("Invalid spectral overlap range.")
        self.spectral_overlap_range = spectral_overlap_range
        self.temporal_overlap_range = temporal_overlap_range
        if round(min_duration * self.rx_sample_rate) < MIN_MEASUREMENT_SAMPLES:
            raise ValueError(
                "Minimum burst duration is too short for received power estimation."
            )
        self.burst_duration_range_s = burst_duration_range_s
        self._validate_signal_parameters()

    def _validate_signal_parameters(self) -> None:
        if not self.amplitudes:
            raise ValueError("At least one amplitude must be provided.")
        if len(set(self.amplitudes)) != len(self.amplitudes):
            raise ValueError("Amplitude values must be unique.")
        if len(set(self.symbol_rates)) != len(self.symbol_rates):
            raise ValueError("Symbol-rate values must be unique.")
        if len(set(self.roll_offs)) != len(self.roll_offs):
            raise ValueError("Roll-off values must be unique.")

        for amplitude in self.amplitudes:
            if not 0.0 < amplitude <= 1.0:
                raise ValueError(
                    f"Invalid amplitude {amplitude}: values must belong to (0, 1]."
                )
        if not self.symbol_rates:
            raise ValueError("At least one symbol rate must be provided.")
        if not self.roll_offs:
            raise ValueError("At least one roll-off must be provided.")
        for symbol_rate in self.symbol_rates:
            if symbol_rate <= 0:
                raise ValueError("Symbol rates must be strictly positive.")

            sps = self.tx_sample_rate / symbol_rate

            if not sps.is_integer():
                raise ValueError(
                    f"Invalid symbol rate {symbol_rate}: "
                    f"tx_sample_rate / symbol_rate = {sps:.6f}. "
                    "The waveform generator requires an integer SPS."
                )

            if sps < 2:
                raise ValueError(
                    f"Symbol rate {symbol_rate} gives SPS={sps:.0f}, which is too small."
                )

            if "OQPSK" in self.modulations and int(sps) % 2 != 0:
                raise ValueError(
                    f"OQPSK requires an even SPS, but Rs={symbol_rate} gives SPS={sps}."
                )

        for roll_off in self.roll_offs:
            if not 0.0 <= roll_off <= 1.0:
                raise ValueError("Roll-off values must belong to [0, 1].")

    def _validate_frequencies(self, frequencies, tx_center_frequency):
        if not frequencies:
            raise ValueError("At least one TX frequency must be provided.")

        if len(set(frequencies)) != len(frequencies):
            raise ValueError("TX frequencies must be unique.")

        if tx_center_frequency <= 0 or any(f <= 0 for f in frequencies):
            raise ValueError("TX frequencies must be strictly positive.")

        min_visibility = (
            self.min_visibility_ratio if self.allow_partial_observation else 1.0
        )

        for modulation, symbol_rate, roll_off, frequency in product(
            self.modulations,
            self.symbol_rates,
            self.roll_offs,
            frequencies,
        ):
            ev = {
                "modulation": modulation,
                "symbol_rate": symbol_rate,
                "roll_off": roll_off,
                "tx_frequency": frequency,
                "sample_rate_sps": self.tx_sample_rate,
            }

            if not fits_frequency_band(ev, tx_center_frequency, self.tx_sample_rate):
                raise ValueError(
                    f"{modulation} at {frequency} Hz "
                    f"with Rs={symbol_rate} and alpha={roll_off} "
                    "exceeds the TX baseband."
                )

            visibility = spectral_visibility(
                ev,
                self.rx_center_frequency,
                self.rx_sample_rate,
            )

            if visibility < min_visibility:
                raise ValueError(
                    f"{modulation} at {frequency} Hz "
                    f"with Rs={symbol_rate} and alpha={roll_off} "
                    f"has insufficient spectral visibility ({visibility:.1%})."
                )

    def _sample_parameter_sequence(
        self,
        n_signals: int,
        rng: random.Random,
    ) -> list[tuple[str, str, float, float, float, float]]:
        """
        Sample signal configurations independently from discrete parameter sets.

        Returns tuples:
            (
                modulation,
                tx_node,
                amplitude,
                symbol_rate,
                roll_off,
                duration_s,
            )
        """
        if n_signals <= 0:
            raise ValueError("n_signals must be strictly positive.")

        sequence = []

        for _ in range(n_signals):
            sequence.append(
                (
                    rng.choice(self.modulations),
                    rng.choice(self.tx_nodes),
                    rng.choice(self.amplitudes),
                    rng.choice(self.symbol_rates),
                    rng.choice(self.roll_offs),
                    round(rng.uniform(*self.burst_duration_range_s), 6),
                )
            )
        return sequence

    @staticmethod
    def _validate_modulations(modulations: list[str]) -> list[str]:
        if not modulations:
            raise ValueError("At least one modulation must be provided.")

        return normalize_modulations(modulations)

    def _overlap_candidates(self, signal, scheduled_signals):
        band = observable_frequency_bounds(
            *frequency_bounds(signal),
            self.rx_center_frequency,
            self.rx_sample_rate,
        )

        min_overlap, max_overlap = self.temporal_overlap_range
        min_clean_duration = (
            MIN_MEASUREMENT_SAMPLES / self.rx_sample_rate + ISOLATION_GUARD_S
        )

        candidates = []

        for other in scheduled_signals:
            if other["radio"] == signal["radio"]:
                continue

            other_band = observable_frequency_bounds(
                *frequency_bounds(other),
                self.rx_center_frequency,
                self.rx_sample_rate,
            )

            ratio = spectral_overlap_ratio(band, other_band)

            if self.spectral_overlap_range is None:
                if ratio <= 0:
                    continue
            else:
                low, high = self.spectral_overlap_range

                if not low <= ratio <= high:
                    continue

            max_ratio = max_overlap

            if ratio > 0:
                shortest_duration = min(
                    signal["duration_s"],
                    other["duration_s"],
                )

                max_ratio = min(
                    max_overlap,
                    1.0 - min_clean_duration / shortest_duration,
                )

            if max_ratio >= min_overlap:
                candidates.append((other, max_ratio))

        return candidates

    @staticmethod
    def _intervals_overlap(
        start_a: float,
        duration_a: float,
        start_b: float,
        duration_b: float,
        min_gap_s: float = 0.0,
    ) -> bool:
        end_a = start_a + duration_a
        end_b = start_b + duration_b
        return start_a < end_b + min_gap_s and start_b < end_a + min_gap_s

    def _find_valid_start(
        self,
        signal,
        scheduled_signals,
        scheduled_regions,
        allow_overlap,
        rng,
        max_attempts=1000,
    ):
        duration = signal["duration_s"]
        latest_start = self.duration - duration

        if latest_start < self.warmup_time:
            raise ValueError("Signal duration exceeds the experiment window.")

        candidates = []

        if (
            allow_overlap
            and self.overlap_probability > 0
            and rng.random() < self.overlap_probability
        ):
            candidates = self._overlap_candidates(signal, scheduled_signals)

        overlap_attempts = min(100, max_attempts // 2)

        for attempt in range(max_attempts):
            if candidates and attempt < overlap_attempts:
                other, max_ratio = rng.choice(candidates)

                ratio = rng.uniform(
                    self.temporal_overlap_range[0],
                    max_ratio,
                )

                overlap_duration = ratio * min(
                    duration,
                    other["duration_s"],
                )

                if rng.random() < 0.5:
                    start = other["start_time"] - duration + overlap_duration
                else:
                    start = other["start_time"] + other["duration_s"] - overlap_duration

            else:
                start = rng.uniform(self.warmup_time, latest_start)

            start = round(start, 6)

            if start < self.warmup_time:
                continue

            if start + duration > self.duration:
                continue

            collision = any(
                self._intervals_overlap(
                    start,
                    duration,
                    other["start_time"],
                    other["duration_s"],
                    self.min_burst_gap_s,
                )
                for other in scheduled_signals
                if not allow_overlap or other["radio"] == signal["radio"]
            )

            if collision:
                continue

            event = {
                **signal,
                "start_time_s": start,
            }

            region = time_frequency_region(event, self.rx_sample_rate)

            regions = [*scheduled_regions, region]

            if not self._preserves_isolated_intervals(regions):
                continue

            return start, region

        raise RuntimeError(
            f"Unable to place signal {len(scheduled_signals) + 1} "
            f"after {max_attempts} attempts. "
            "Try reducing the number or duration of bursts, "
            "or increasing the experiment duration."
        )

    def _preserves_isolated_intervals(self, regions):
        """Check that inserting the last region preserves isolated intervals."""
        candidate_idx = len(regions) - 1
        start, end, low, high = regions[candidate_idx]

        guard = round(ISOLATION_GUARD_S * self.rx_sample_rate)

        candidate = (
            start - guard,
            end + guard,
            low,
            high,
        )

        affected_indices = [
            idx
            for idx, region in enumerate(regions[:-1])
            if regions_overlap(candidate, region)
        ]

        affected_indices.append(candidate_idx)

        for idx in affected_indices:
            interval = longest_isolated_interval(idx, regions, guard)

            if interval is None:
                return False

            start, end = interval

            if end - start < MIN_MEASUREMENT_SAMPLES:
                return False

        return True

    def generate_table(
        self,
        n_signals: int,
        tx_gain: int = 30,
        tx_frequency: int = 2450000000,
        allow_overlap: bool = False,
        seed: int | None = None,
        tx_center_frequency: int | None = None,
        tx_frequencies: Sequence[int] | None = None,
    ) -> pd.DataFrame:
        """
        Generate a pandas DataFrame with the experiment timeline.

        Args:
            n_signals: Number of signals to generate.
            allow_overlap: Allow overlapping bursts from different transmitters,
                provided that each signal retains a sufficiently long isolated interval.
            seed: Optional seed for reproducibility.
        """
        if self.overlap_probability > 0 and not allow_overlap:
            raise ValueError("Intentional overlaps require allow_overlap=True.")
        if tx_center_frequency is None:
            tx_center_frequency = tx_frequency

        frequencies = (
            [tx_center_frequency] if tx_frequencies is None else list(tx_frequencies)
        )

        self._validate_frequencies(frequencies, tx_center_frequency)
        parameter_rng = random.Random(seed)
        timing_rng = random.Random(None if seed is None else seed + 1)
        waveform_rng = random.Random(None if seed is None else seed + 2)
        frequency_rng = random.Random(None if seed is None else seed + 3)

        signal_parameters = self._sample_parameter_sequence(n_signals, parameter_rng)

        rows = []
        scheduled_regions = []

        for (
            signal_modulation,
            signal_node,
            signal_amplitude,
            signal_symbol_rate,
            signal_roll_off,
            signal_duration,
        ) in signal_parameters:
            signal = {
                "radio": signal_node,
                "duration_s": signal_duration,
                "modulation": signal_modulation,
                "amplitude": signal_amplitude,
                "tx_gain": tx_gain,
                "tx_frequency": frequency_rng.choice(frequencies),
                "roll_off": signal_roll_off,
                "symbol_rate": signal_symbol_rate,
                "sample_rate_sps": self.tx_sample_rate,
                "waveform_seed": waveform_rng.getrandbits(32),
            }

            start, region = self._find_valid_start(
                signal=signal,
                scheduled_signals=rows,
                scheduled_regions=scheduled_regions,
                allow_overlap=allow_overlap,
                rng=timing_rng,
            )

            signal["start_time"] = start

            rows.append(signal)
            scheduled_regions.append(region)

        df = pd.DataFrame(
            rows,
            columns=[
                "radio",
                "start_time",
                "duration_s",
                "modulation",
                "amplitude",
                "tx_gain",
                "tx_frequency",
                "roll_off",
                "symbol_rate",
                "sample_rate_sps",
                "waveform_seed",
            ],
        )

        df = df.sort_values("start_time").reset_index(drop=True)
        return df
