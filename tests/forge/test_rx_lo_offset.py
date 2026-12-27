import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from cortexforge.cli.forge import parse_args as parse_forge_args
from cortexforge.cli.planner import parse_args as parse_planner_args
from cortexforge.forge.utils.sigmf_writer import write_sigmf


class TestRxLoOffset(TestCase):
    def test_cli(self):
        rx = [
            "rx",
            "--frequency",
            "2450000000",
            "--sample-rate",
            "16666667",
            "--gain",
            "1",
            "--sample-count",
            "250000005",
            "--timeline",
            "timeline.csv",
            "--sync-node",
            "mnode13",
            "--output-path",
            "out",
        ]
        self.assertEqual(parse_forge_args(rx).lo_offset, 0)
        self.assertEqual(
            parse_forge_args(rx + ["--lo-offset", "10833333"]).lo_offset,
            10_833_333,
        )
        self.assertEqual(
            parse_forge_args(rx + ["--lo-offset", "-10833333"]).lo_offset,
            -10_833_333,
        )

        planner = [
            "--username",
            "test",
            "--rx-nodes",
            "mnode7",
            "--tx-nodes",
            "mnode9",
            "--sync-node",
            "mnode13",
        ]
        self.assertEqual(parse_planner_args(planner).rx_lo_offset, 0)
        self.assertEqual(
            parse_planner_args(planner + ["--rx-lo-offset", "10833333"]).rx_lo_offset,
            10_833_333,
        )

    def test_sigmf_keeps_acquisition_center(self):
        with TemporaryDirectory() as root:
            data = Path(root) / "raw.ci16"
            data.write_bytes(bytes(16))
            tuning = {
                "requested_lo_offset_hz": 10_833_333,
                "actual_lo_offset_hz": 10_830_000,
                "requested_sample_count": 4,
            }
            _, metadata = write_sigmf(
                base_path=str(Path(root) / "record"),
                data_file=str(data),
                sample_rate=100_000_000 / 6,
                center_freq=2_450_000_000,
                gain=1,
                stat={
                    "skip_samples": 0,
                    "win_samples": 4,
                    "power_dbfs": -77.0,
                },
                annotations=[],
                hardware="N210",
                rx_tuning=tuning,
            )
            meta = json.loads(Path(metadata).read_text())
            self.assertEqual(meta["global"]["core:sample_rate"], 100_000_000 / 6)
            self.assertEqual(meta["captures"][0]["core:frequency"], 2_450_000_000)
            self.assertEqual(meta["captures"][0]["cortexforge:rx_tuning"], tuning)
