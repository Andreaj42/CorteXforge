def regions_overlap(a, b):
    return a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]


def observable_frequency_bounds(
    f_low,
    f_high,
    center_frequency,
    sample_rate,
):
    rx_low = center_frequency - sample_rate / 2
    rx_high = center_frequency + sample_rate / 2

    return max(f_low, rx_low), min(f_high, rx_high)


def theoretical_bandwidth_hz(ev):
    modulation = ev["modulation"].upper()
    symbol_rate = float(ev["symbol_rate"])
    rolloff = float(ev["roll_off"])

    # Default occupied RF bandwidth.
    bw = (1.0 + rolloff) * symbol_rate

    if modulation in {"AM-SSB", "AM-SSB-WC", "AM-SSB-SC"}:
        return 0.5 * bw
    # Règle de Carson
    if modulation == "FM":
        sample_rate = float(ev["sample_rate_sps"])
        freq_dev_hz = min(symbol_rate * 0.25, sample_rate * 0.20)
        message_bw = 0.5 * bw
        return 2.0 * (freq_dev_hz + message_bw)

    return bw


def frequency_bounds(ev):
    bandwidth = theoretical_bandwidth_hz(ev)
    frequency = ev["tx_frequency"]

    if ev["modulation"].upper() in {
        "AM-SSB",
        "AM-SSB-WC",
        "AM-SSB-SC",
    }:
        return frequency, frequency + bandwidth

    return (
        frequency - bandwidth / 2,
        frequency + bandwidth / 2,
    )


def fits_frequency_band(ev, center_frequency, sample_rate):
    """Check whether an emission fits within a sampling band."""
    f_low, f_high = frequency_bounds(ev)

    band_low = center_frequency - sample_rate / 2
    band_high = center_frequency + sample_rate / 2

    return band_low <= f_low and f_high <= band_high


def spectral_visibility(ev, center_frequency, sample_rate):
    """Return the observable fraction of the nominal bandwidth."""
    f_low, f_high = frequency_bounds(ev)

    obs_low, obs_high = observable_frequency_bounds(
        f_low, f_high, center_frequency, sample_rate
    )

    return max(0.0, obs_high - obs_low) / (f_high - f_low)


def isolated_intervals(
    target_idx,
    regions,
    guard_samples=0,
    *,
    temporal_only=False,
):
    start, end, f_low, f_high = regions[target_idx]

    occupied = []

    for idx, (other_start, other_end, other_low, other_high) in enumerate(regions):
        if idx == target_idx:
            continue

        if not temporal_only and (other_high <= f_low or other_low >= f_high):
            continue

        overlap_start = max(start, other_start - guard_samples)
        overlap_end = min(end, other_end + guard_samples)

        if overlap_start < overlap_end:
            occupied.append((overlap_start, overlap_end))

    intervals = []
    cursor = start

    for overlap_start, overlap_end in sorted(occupied):
        if overlap_start > cursor:
            intervals.append((cursor, overlap_start))

        cursor = max(cursor, overlap_end)

    if cursor < end:
        intervals.append((cursor, end))

    return intervals


def longest_isolated_interval(
    target_idx,
    regions,
    guard_samples=0,
    *,
    temporal_only=False,
):
    intervals = isolated_intervals(
        target_idx,
        regions,
        guard_samples,
        temporal_only=temporal_only,
    )

    return max(
        intervals,
        key=lambda interval: interval[1] - interval[0],
        default=None,
    )


def time_frequency_region(ev, sample_rate):
    start = round(ev["start_time_s"] * sample_rate)
    count = round(ev["duration_s"] * sample_rate)

    f_low, f_high = frequency_bounds(ev)

    return start, start + count, f_low, f_high


def spectral_overlap_ratio(a, b):
    """Return spectral overlap relative to the narrower band."""
    overlap = max(
        0.0,
        min(a[1], b[1]) - max(a[0], b[0]),
    )

    return overlap / min(
        a[1] - a[0],
        b[1] - b[0],
    )
