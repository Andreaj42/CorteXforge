from logging import getLogger
from math import isclose

import pmt
from gnuradio import blocks, gr, uhd

logger = getLogger(__name__)


class RxRecorder(gr.top_block):
    """
    GNU Radio top block for recording from a USRP device.
    """

    def __init__(
        self,
        usrp_args: str,
        freq: float,
        rate: float,
        gain: float,
        out_path: str,
        sample_count: int,
        lo_offset: int = 0,
    ) -> None:
        super().__init__("Rx Recorder")

        self.rx_channel = 0

        self.src = uhd.usrp_source(
            usrp_args,
            uhd.stream_args(
                cpu_format="sc16", otw_format="sc16", channels=[self.rx_channel]
            ),
        )
        self.requested_sample_rate = rate
        self.src.set_clock_source("external", self.rx_channel)
        self.src.set_time_source("external", self.rx_channel)
        self.src.set_samp_rate(rate)
        self.sample_rate = self.src.get_samp_rate()
        if not isclose(self.sample_rate, rate, rel_tol=0.0, abs_tol=1.0):
            raise ValueError(
                f"Requested RX rate {rate} Sps, actual {self.sample_rate} Sps"
            )

        tune_request = uhd.tune_request(freq, lo_offset) if lo_offset else freq
        tune_result = self.src.set_center_freq(tune_request, self.rx_channel)
        self.center_frequency = self.src.get_center_freq(self.rx_channel)
        actual_lo_offset = tune_result.actual_rf_freq - self.center_frequency

        if not isclose(self.center_frequency, freq, rel_tol=0.0, abs_tol=1.0):
            raise ValueError(
                f"Requested RX center {freq} Hz, actual {self.center_frequency} Hz"
            )
        if lo_offset and not isclose(
            actual_lo_offset, lo_offset, rel_tol=0.01, abs_tol=10_000
        ):
            raise ValueError(
                f"Requested LO offset {lo_offset} Hz, actual {actual_lo_offset} Hz"
            )
        if abs(lo_offset) > self.sample_rate / 2 and (
            abs(actual_lo_offset) <= self.sample_rate / 2
        ):
            raise ValueError("Requested out-of-band RX LO offset was not achieved")

        self.tuning = {
            "requested_center_frequency_hz": float(freq),
            "requested_sample_rate_sps": float(rate),
            "requested_sample_count": int(sample_count),
            "requested_lo_offset_hz": float(lo_offset),
            "actual_rf_frequency_hz": float(tune_result.actual_rf_freq),
            "actual_dsp_frequency_hz": float(tune_result.actual_dsp_freq),
            "actual_lo_offset_hz": float(actual_lo_offset),
            "dc_offset_mode": "auto",
        }
        logger.info(
            "RX tuning: center=%.6f Hz, rate=%.6f Sps, %s",
            self.center_frequency,
            self.sample_rate,
            self.tuning,
        )
        self._try_set_rx_agc(False)
        self.src.set_gain(gain, self.rx_channel)
        self.src.set_antenna("TX/RX", self.rx_channel)
        self.src.set_auto_dc_offset(True, self.rx_channel)
        self.head = blocks.head(gr.sizeof_short * 2, sample_count)
        self.sink = blocks.file_sink(gr.sizeof_short * 2, out_path, False)
        self.sink.set_unbuffered(False)
        self.rx_time_tags = blocks.tag_debug(
            gr.sizeof_short * 2,
            "rx_time",
            "rx_time",
        )
        self.rx_time_tags.set_display(False)
        self.rx_time_tags.set_save_all(True)
        self.connect(self.src, self.head)
        self.connect(self.head, self.sink)
        self.connect(self.head, self.rx_time_tags)

    def _try_set_rx_agc(self, enable: bool = False) -> None:
        try:
            self.src.set_rx_agc(enable)
        except RuntimeError as e:
            logger.warning("RX AGC not supported by this radio; msg: %s", str(e))

    def get_overflow_offsets(self) -> list[int]:
        tags = list(self.rx_time_tags.current_tags())
        return [tag.offset for tag in tags[1:]]

    def log_diagnostics(self, enabled: bool = False) -> None:
        if not enabled:
            return

        logger.info(
            "RX sample rate: requested=%.6f Sps, actual=%.6f Sps",
            self.requested_sample_rate,
            self.src.get_samp_rate(),
        )

        logger.info(
            "USRP timing sources: clock=%s, time=%s",
            self.src.get_clock_source(self.rx_channel),
            self.src.get_time_source(self.rx_channel),
        )

        tags = list(self.rx_time_tags.current_tags())

        logger.info(
            "RX time tags: count=%d",
            len(tags),
        )

        for tag in tags:
            seconds = pmt.to_uint64(pmt.tuple_ref(tag.value, 0))
            fraction = pmt.to_double(pmt.tuple_ref(tag.value, 1))

            logger.info(
                "RX time: sample=%d, UHD t=%.9f s",
                tag.offset,
                seconds + fraction,
            )
