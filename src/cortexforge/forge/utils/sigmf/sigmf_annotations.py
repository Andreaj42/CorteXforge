import math

from cortexforge.defaults import (
    ISOLATION_GUARD_S,
    MIN_MEASUREMENT_SAMPLES,
)
from cortexforge.forge.utils.compute_baseline import (
    compute_signal_metrics,
    measure_band_power,
)
from cortexforge.forge.utils.node_identity import get_node_name
from cortexforge.forge.utils.node_layout import distance
from cortexforge.time_frequency import (
    longest_isolated_interval,
    observable_frequency_bounds,
    time_frequency_region,
)


def make_sigmf_annotations(annotations):
    return sorted(annotations, key=lambda a: a["core:sample_start"])


def timeline_to_sigmf_annotations(
    events,
    rx_sample_rate,
    rx_center_frequency,
    rx_data_path=None,
    baseline_stat=None,
):
    ann = []

    for ev in events:
        start, end, f_low, f_high = time_frequency_region(ev, rx_sample_rate)

        count = end - start

        annotation = {
            "core:sample_start": start,
            "core:sample_count": count,
            "core:freq_lower_edge": f_low,
            "core:freq_upper_edge": f_high,
            "core:label": ev["modulation"],
            "cortexforge:transmitter": ev["radio"],
            "cortexforge:distance_m": distance(
                ev["radio"],
                get_node_name(),
            ),
            "cortexforge:tx_gain_db": ev["tx_gain"],
            "cortexforge:amplitude": ev["amplitude"],
            "cortexforge:symbol_rate": ev["symbol_rate"],
            "cortexforge:roll_off": ev["roll_off"],
        }

        ann.append(annotation)

    if rx_data_path is None:
        return make_sigmf_annotations(ann)

    if baseline_stat is None:
        raise ValueError("A noise baseline is required for power estimation")

    regions = [
        (
            a["core:sample_start"],
            a["core:sample_start"] + a["core:sample_count"],
            a["core:freq_lower_edge"],
            a["core:freq_upper_edge"],
        )
        for a in ann
    ]

    baseline_start = baseline_stat["skip_samples"]
    baseline_count = baseline_stat["win_samples"]

    baseline_cache = {}
    guard_samples = round(ISOLATION_GUARD_S * rx_sample_rate)

    for idx, annotation in enumerate(ann):
        start, end, f_low, f_high = regions[idx]
        count = end - start

        if start < 0 or count <= 0:
            annotation["cortexforge:power_estimation_status"] = "invalid_interval"
            continue

        try:
            band_key = observable_frequency_bounds(
                f_low,
                f_high,
                rx_center_frequency,
                rx_sample_rate,
            )
            if band_key not in baseline_cache:
                baseline_cache[band_key] = measure_band_power(
                    rx_data_path,
                    sample_start=baseline_start,
                    sample_count=baseline_count,
                    sample_rate=rx_sample_rate,
                    center_frequency=rx_center_frequency,
                    freq_low=f_low,
                    freq_high=f_high,
                )

            noise_stats = baseline_cache[band_key]

            burst_stats = measure_band_power(
                rx_data_path,
                sample_start=start,
                sample_count=count,
                sample_rate=rx_sample_rate,
                center_frequency=rx_center_frequency,
                freq_low=f_low,
                freq_high=f_high,
            )

            annotation["cortexforge:rx_noise_power_dbfs"] = noise_stats["power_dbfs"]

            annotation["cortexforge:rx_total_power_dbfs"] = burst_stats["power_dbfs"]
            annotation["cortexforge:measurement_sample_count"] = burst_stats[
                "sample_count"
            ]

            annotation["cortexforge:measurement_bandwidth_hz"] = burst_stats[
                "bandwidth_hz"
            ]

            annotation["cortexforge:measurement_freq_lower_edge"] = burst_stats[
                "freq_low"
            ]

            annotation["cortexforge:measurement_freq_upper_edge"] = burst_stats[
                "freq_high"
            ]

            clean_interval = longest_isolated_interval(
                idx, regions, guard_samples, temporal_only=True
            )

            if clean_interval is None:
                annotation["cortexforge:power_estimation_status"] = (
                    "no_isolated_interval"
                )
                continue

            clean_start, clean_end = clean_interval
            clean_count = clean_end - clean_start

            if clean_count < MIN_MEASUREMENT_SAMPLES:
                annotation["cortexforge:power_estimation_status"] = (
                    "insufficient_isolated_samples"
                )
                continue

            if clean_interval == (start, end):
                clean_stats = burst_stats
            else:
                clean_stats = measure_band_power(
                    rx_data_path,
                    sample_start=clean_start,
                    sample_count=clean_count,
                    sample_rate=rx_sample_rate,
                    center_frequency=rx_center_frequency,
                    freq_low=f_low,
                    freq_high=f_high,
                )

            if clean_stats["sample_count"] < MIN_MEASUREMENT_SAMPLES:
                annotation["cortexforge:power_estimation_status"] = (
                    "insufficient_isolated_samples"
                )
                continue

            metrics = compute_signal_metrics(
                noise_power=noise_stats["mean_power"],
                clean_power=clean_stats["mean_power"],
                total_power=burst_stats["mean_power"],
            )

            annotation["cortexforge:clean_sample_start"] = clean_stats["sample_start"]

            annotation["cortexforge:clean_sample_count"] = clean_stats["sample_count"]
            annotation["cortexforge:rx_clean_power_dbfs"] = clean_stats["power_dbfs"]

            annotation["cortexforge:snr_db"] = metrics["snr_db"]
            annotation["cortexforge:sinr_db"] = metrics["sinr_db"]

            signal_power = metrics["signal_power"]
            interference_power = metrics["interference_power"]

            if signal_power > 0:
                annotation["cortexforge:rx_signal_power_dbfs"] = 10.0 * math.log10(
                    signal_power / 2.0
                )

            if interference_power > 0:
                annotation["cortexforge:rx_interference_power_dbfs"] = (
                    10.0 * math.log10(interference_power / 2.0)
                )

            if metrics["snr_db"] is None:
                status = "invalid_signal_power"
            elif metrics["sinr_db"] is None:
                status = "invalid_interference_power"
            else:
                status = "valid"

            annotation["cortexforge:power_estimation_status"] = status

        except ValueError as exc:
            annotation["cortexforge:power_estimation_status"] = "measurement_failed"
            annotation["cortexforge:power_estimation_error"] = str(exc)

    return make_sigmf_annotations(ann)
