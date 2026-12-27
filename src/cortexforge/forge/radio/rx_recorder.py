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
                cpu_format="sc16",
                otw_format="sc16",
                channels=[self.rx_channel],
            ),
        )
        self.src.set_clock_source("external", self.rx_channel)
        self.src.set_time_source("external", self.rx_channel)
        self._configure_tuning(freq, rate, lo_offset)
        self._try_set_rx_agc(False)
        self.src.set_gain(gain, self.rx_channel)
        self.src.set_antenna("TX/RX", self.rx_channel)
        self.rx_tuning["requested_sample_count"] = sample_count
        self._build_flowgraph(out_path, sample_count)

    def _configure_tuning(
        self,
        freq: float,
        rate: float,
        lo_offset: int,
    ) -> None:
        self.src.set_samp_rate(rate)
        self.sample_rate = self.src.get_samp_rate()
        tune_request = uhd.tune_request(freq, lo_offset)
        tune_result = self.src.set_center_freq(tune_request, self.rx_channel)
        self.center_frequency = self.src.get_center_freq(self.rx_channel)
        actual_lo_offset = tune_result.actual_rf_freq - self.center_frequency
        self.rx_tuning = {
            "requested_sample_rate_sps": rate,
            "actual_sample_rate_sps": self.sample_rate,
            "requested_center_frequency_hz": freq,
            "actual_center_frequency_hz": self.center_frequency,
            "requested_lo_offset_hz": lo_offset,
            "actual_lo_offset_hz": actual_lo_offset,
            "actual_rf_frequency_hz": tune_result.actual_rf_freq,
            "actual_dsp_frequency_hz": tune_result.actual_dsp_freq,
        }
        if not isclose(self.sample_rate, rate, rel_tol=0.0, abs_tol=1.0):
            logger.warning(
                "RX sample rate mismatch: requested=%s, actual=%s",
                rate,
                self.sample_rate,
            )
        if not isclose(self.center_frequency, freq, rel_tol=0.0, abs_tol=1.0):
            logger.warning(
                "RX center frequency mismatch: requested=%s, actual=%s",
                freq,
                self.center_frequency,
            )
        if not isclose(actual_lo_offset, lo_offset, rel_tol=0.0, abs_tol=10_000):
            logger.warning(
                "RX LO offset mismatch: requested=%s, actual=%s",
                lo_offset,
                actual_lo_offset,
            )

    def _try_set_rx_agc(self, enable: bool = False) -> None:
        try:
            self.src.set_rx_agc(enable)
        except RuntimeError as e:
            logger.warning("RX AGC not supported by this radio; msg: %s", str(e))

    def _build_flowgraph(
        self,
        out_path: str,
        sample_count: int,
    ) -> None:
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

    def get_overflow_offsets(self) -> list[int]:
        tags = list(self.rx_time_tags.current_tags())
        return [tag.offset for tag in tags[1:]]

    def log_diagnostics(self, enabled: bool = False) -> None:
        if not enabled:
            return
        logger.info("RX tuning:")
        for key, value in self.rx_tuning.items():
            logger.info("  %s: %s", key, value)
        logger.info(
            "USRP timing sources: clock=%s, time=%s",
            self.src.get_clock_source(self.rx_channel),
            self.src.get_time_source(self.rx_channel),
        )
        tags = list(self.rx_time_tags.current_tags())
        logger.info("RX time tags: count=%d", len(tags))
        for tag in tags:
            seconds = pmt.to_uint64(pmt.tuple_ref(tag.value, 0))
            fraction = pmt.to_double(pmt.tuple_ref(tag.value, 1))
            logger.info(
                "RX time: sample=%d, UHD t=%.9f s",
                tag.offset,
                seconds + fraction,
            )
