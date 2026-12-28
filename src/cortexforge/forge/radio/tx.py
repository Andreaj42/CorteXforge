import time
from logging import getLogger

import numpy as np

from cortexforge.forge.radio.tx_burst import TxTimeline
from cortexforge.forge.radio.waveforms import make_burst
from cortexforge.forge.utils.load_timeline import load_timeline
from cortexforge.forge.utils.node_identity import get_node_name
from cortexforge.forge.utils.sync_barrier.sync_barrier_client import SyncBarrierClient
from cortexforge.forge.utils.sync_barrier.sync_config import SyncConfig
from cortexforge.forge.utils.uhd_time import (
    CAPTURE_START_UHD_S,
    arm_time_reset_next_pps,
)
from cortexforge.time_frequency import fits_frequency_band

logger = getLogger(__name__)


def main(args):
    node_name = get_node_name()
    timeline_all = load_timeline(args.timeline)
    timeline = [ev for ev in timeline_all if ev.get("radio") == node_name]

    if not timeline:
        logger.warning("No TX events found for node %s.", node_name)
        return

    sample_rates = {ev["sample_rate_sps"] for ev in timeline}

    if len(sample_rates) != 1:
        raise ValueError("All bursts on a transmitter must use the same sample rate.")

    sample_rate = sample_rates.pop()
    center_frequency = args.frequency

    # Prepare I/Q bursts
    events_with_iq = []

    for ev in timeline:
        if not fits_frequency_band(ev, center_frequency, sample_rate):
            raise ValueError(
                f"Emission at {ev['tx_frequency']} Hz exceeds the TX baseband."
            )

        iq = make_burst(
            modulation=ev["modulation"],
            sample_rate=sample_rate,
            symbol_rate=ev["symbol_rate"],
            duration_s=ev["duration_s"],
            rolloff=ev["roll_off"],
            amplitude=ev["amplitude"],
            seed=ev["waveform_seed"],
        ).astype(np.complex64)

        frequency_offset = ev["tx_frequency"] - center_frequency

        if frequency_offset != 0:
            t = np.arange(len(iq)) / sample_rate

            iq *= np.exp(2j * np.pi * frequency_offset * t).astype(np.complex64)

        ev2 = dict(ev)
        ev2["iq"] = iq
        events_with_iq.append(ev2)

        peak = np.max(np.maximum(np.abs(iq.real), np.abs(iq.imag)))

        if not np.isfinite(peak) or peak > 1.0:
            logger.warning(
                "Invalid TX I/Q peak: %.6f | modulation=%s | "
                "amplitude=%s | frequency=%s | start_time=%s",
                peak,
                ev["modulation"],
                ev["amplitude"],
                ev["tx_frequency"],
                ev["start_time_s"],
            )

        logger.info(
            f"event start={ev['start_time_s']} dur={ev['duration_s']} "
            f"modulation={ev['modulation']} symbol_rate={ev['symbol_rate']} "
            f"roll_off={ev['roll_off']} amplitude={ev['amplitude']} "
            f"frequency={ev['tx_frequency']} offset={frequency_offset}"
        )

    usrp_args = "" if args.use_calibration else "ignore-cal-file=1"

    logger.info(
        "TX calibration files: %s",
        "allowed" if args.use_calibration else "ignored",
    )

    tb = TxTimeline(
        usrp_args=usrp_args,
        rate=sample_rate,
        center_freq=center_frequency,
        gain=args.gain,
        events_with_iq=events_with_iq,
        time_offset_s=CAPTURE_START_UHD_S,
        lo_offset=args.lo_offset,
    )

    logger.info(
        "TX tuning: requested_rate=%.6f actual_rate=%.6f "
        "requested_frequency=%.6f actual_frequency=%.6f",
        sample_rate,
        tb.sink.get_samp_rate(),
        center_frequency,
        tb.sink.get_center_freq(0),
    )

    tune_result = tb.tune_result

    actual_center_frequency = tb.sink.get_center_freq(0)
    actual_rf_frequency = tune_result.actual_rf_freq
    actual_lo_offset = actual_rf_frequency - actual_center_frequency

    logger.info(
        "TX LO tuning: requested_offset=%.6f "
        "actual_offset=%.6f "
        "target_rf=%.6f actual_rf=%.6f "
        "target_dsp=%.6f actual_dsp=%.6f",
        args.lo_offset,
        actual_lo_offset,
        tune_result.target_rf_freq,
        tune_result.actual_rf_freq,
        tune_result.target_dsp_freq,
        tune_result.actual_dsp_freq,
    )

    if not np.isclose(
        tb.sink.get_samp_rate(),
        sample_rate,
        rtol=0,
        atol=1,
    ):
        raise RuntimeError("TX sample rate differs from requested rate.")

    if not np.isclose(
        actual_center_frequency,
        center_frequency,
        rtol=0,
        atol=1,
    ):
        raise RuntimeError("TX center frequency differs from requested frequency.")

    cfg = SyncConfig(
        server_host=args.sync_node,
        port_reg=5555,
        port_pub=5556,
    )

    client = SyncBarrierClient(
        cfg,
        node_name=node_name,
        role="tx",
    )

    client.register()
    client.wait_go()

    arm_time_reset_next_pps(tb.sink)

    tb.start()
    # logger.info(f"UHD time at start: {tb.sink.get_time_now().get_real_secs():.6f} s")

    last_ev = max(events_with_iq, key=lambda e: e["start_time_s"] + e["duration_s"])
    t_end = (
        CAPTURE_START_UHD_S
        + 1.0
        + float(last_ev["start_time_s"])
        + float(last_ev["duration_s"])
    )

    while tb.sink.get_time_now().get_real_secs() < t_end:
        time.sleep(0.001)

    tb.stop()
    tb.wait()
    logger.info("Timeline complete.")
