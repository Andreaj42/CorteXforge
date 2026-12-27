"""CLI argument parser for CorteXforge forge."""

from argparse import ArgumentParser, Namespace
from pathlib import Path


def configure_parser(parser: ArgumentParser) -> ArgumentParser:
    """Attach forge-specific arguments to an existing parser."""
    sub = parser.add_subparsers(
        dest="role",
        required=True,
        help="Radio role for this node (rx=receiver, tx=transmitter, sync=synchronization)",
    )
    sync = sub.add_parser("sync", help="Synchronization node")
    sync.add_argument(
        "--expected-participants",
        type=int,
        required=True,
        help="Expected number of participants (rx + tx)",
    )

    rx = sub.add_parser("rx", help="Receiver mode")
    rx.add_argument(
        "--frequency", type=int, required=True, help="Receiver center frequency (Hz)"
    )
    rx.add_argument(
        "--sample-rate", type=int, required=True, help="Receiver sample rate (Sps)"
    )
    rx.add_argument("--gain", type=int, required=True, help="Receiver gain (dB)")
    rx.add_argument(
        "--sample-count", type=int, required=True, help="Number of IQ samples to record"
    )
    rx.add_argument("--timeline", type=Path, required=True, help="Path to timeline CSV")
    rx.add_argument(
        "--sync-node", type=str, required=True, help="Select the synchronization node"
    )
    rx.add_argument(
        "--output-path",
        type=Path,
        required=True,
        help=(
            "Path to output directory for results "
            "(e.g. /cortexlab/homes/<username>/out/<expriment-id>)"
        ),
    )
    rx.add_argument(
        "--lo-offset",
        type=int,
        default=0,
        help="Receiver hardware LO offset relative to the acquisition center (Hz)",
    )
    rx.add_argument(
        "--debug",
        action="store_true",
        help="Enable detailed RX diagnostics",
    )

    tx = sub.add_parser("tx", help="Transmitter")
    tx.add_argument("--timeline", type=Path, required=True, help="Path to timeline CSV")
    tx.add_argument(
        "--sync-node", type=str, required=True, help="Select the synchronization node"
    )
    tx.add_argument(
        "--frequency",
        type=int,
        required=True,
        help="Transmitter logical center frequency (Hz)",
    )
    tx.add_argument(
        "--lo-offset",
        type=int,
        default=0,
        help="Transmitter hardware LO offset relative to the logical center frequency (Hz)",
    )
    tx.add_argument("--gain", type=int, required=True, help="Transmitter gain (dB)")
    tx.add_argument(
        "--use-calibration",
        action="store_true",
        help="Allow UHD to load transmitter calibration files",
    )
    return parser


def build_parser() -> ArgumentParser:
    """Build and configure the standalone forge parser."""
    parser = ArgumentParser(prog="cortexforge forge", description="Dataset Generator")
    return configure_parser(parser)


def parse_args(argv: list[str] | None = None) -> Namespace:
    """Parse command line arguments."""
    parser = build_parser()
    return parser.parse_args(argv)
