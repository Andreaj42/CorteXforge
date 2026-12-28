import numpy as np


def rrc_taps(beta: float, sps: int, span: int) -> np.ndarray:
    """
    Generate Root Raised Cosine filter taps.

    Args:
        beta: Roll-off factor.
        sps: Samples per symbol.
        span: Filter span in symbols.

    Returns:
        Unit-energy RRC filter taps.
    """
    n = span * sps
    t = np.arange(-n / 2, n / 2 + 1) / sps
    taps = np.zeros_like(t, dtype=np.float64)

    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            taps[i] = 1.0 - beta + (4 * beta / np.pi)

        elif beta > 0 and abs(abs(4 * beta * ti) - 1.0) < 1e-12:
            taps[i] = (beta / np.sqrt(2)) * (
                (1 + 2 / np.pi) * np.sin(np.pi / (4 * beta))
                + (1 - 2 / np.pi) * np.cos(np.pi / (4 * beta))
            )

        else:
            num = np.sin(np.pi * ti * (1 - beta)) + 4 * beta * ti * np.cos(
                np.pi * ti * (1 + beta)
            )

            den = np.pi * ti * (1 - (4 * beta * ti) ** 2)

            taps[i] = num / den

    taps /= np.sqrt(np.sum(taps**2) + 1e-12)

    return taps.astype(np.float32)


def normalize_burst_rms(
    burst: np.ndarray,
    sps: int,
    span_symbols: int,
) -> np.ndarray:
    """
    Normalize the steady-state part of a shaped burst to unit RMS.

    The transient region induced by the finite RRC filter is excluded from
    the RMS estimate when the burst is long enough.
    """
    trim = int(np.ceil(span_symbols * sps / 2))
    if trim > 0 and len(burst) > 2 * trim:
        reference = burst[trim:-trim]
    else:
        reference = burst
    power = np.mean(np.abs(reference) ** 2)
    if not np.isfinite(power) or power < 1e-12:
        raise ValueError(f"Invalid burst power for RMS normalization: {power}")
    return (burst / np.sqrt(power)).astype(np.complex64)
