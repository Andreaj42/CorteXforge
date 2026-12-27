import shutil
from logging import getLogger
from pathlib import Path

from gnuradio import uhd

from cortexforge.forge.radio.rx_recorder import RxRecorder
from cortexforge.forge.utils.compute_baseline import check_parseval, compute_baseline
from cortexforge.forge.utils.load_timeline import load_timeline
from cortexforge.forge.utils.node_identity import get_node_name
from cortexforge.forge.utils.sigmf.sigmf_annotations import (
    timeline_to_sigmf_annotations,
)
from cortexforge.forge.utils.sigmf_writer import write_sigmf
from cortexforge.forge.utils.sync_barrier.sync_barrier_client import SyncBarrierClient
from cortexforge.forge.utils.sync_barrier.sync_config import SyncConfig
from cortexforge.forge.utils.uhd_time import (
    CAPTURE_START_UHD_S,
    arm_time_reset_next_pps,
)

logger = getLogger(__name__)


def main(args) -> None:
    node_name = get_node_name()

    local_dir = Path("/capture")
    local_dir.mkdir(parents=True, exist_ok=True)

    raw_path = local_dir / "temp.ci16"

    logger.info("Local capture directory: %s", local_dir)
    free_size = shutil.disk_usage(local_dir).free

    logger.info("Available local disk space: %.2f GB", free_size / 1e9)

    logger.info("Starting receiver on node %s", node_name)

    final_out_dir = args.output_path

    timeline = load_timeline(args.timeline)

    tb = RxRecorder(
        usrp_args="ignore-cal-file=1",
        freq=args.frequency,
        rate=args.sample_rate,
        gain=args.gain,
        out_path=str(raw_path),
        sample_count=args.sample_count,
        dc_offset_mode=args.dc_offset_mode,
    )

    cfg = SyncConfig(
        server_host=args.sync_node,
        port_reg=5555,
        port_pub=5556,
    )

    client = SyncBarrierClient(
        cfg,
        node_name=node_name,
        role="rx",
    )

    logger.info(
        "Receiver initialized. Registering to synchronization node %s",
        args.sync_node,
    )

    client.register()

    logger.info("Waiting for synchronization GO...")
    client.wait_go()

    logger.info("GO received. Arming UHD time synchronization.")

    # Reset UHD time to zero on the next PPS edge.
    arm_time_reset_next_pps(tb.src)

    capture_start_uhd = CAPTURE_START_UHD_S

    if hasattr(tb.src, "set_start_time"):
        tb.src.set_start_time(uhd.time_spec(capture_start_uhd))
        logger.info(
            "RX stream scheduled at UHD t=%.3f s",
            capture_start_uhd,
        )

    else:
        logger.warning("RX source has no set_start_time(); RX will start immediately")

    if args.dc_offset_mode == "freeze" and not hasattr(tb.src, "set_start_time"):
        raise RuntimeError("DC freeze requires a scheduled RX start")

    logger.info("Recording %d IQ samples", args.sample_count)
    tb.start()

    try:
        if args.dc_offset_mode == "freeze":
            tb.schedule_dc_freeze(capture_start_uhd + 0.5)

        tb.wait()

    except BaseException:
        tb.stop()
        tb.wait()
        raise

    overflow_offsets = tb.get_overflow_offsets()

    tb.log_diagnostics(enabled=args.debug)

    logger.info("Recording completed.")

    if overflow_offsets:
        logger.error(
            "RX overflow detected at sample offsets %s. Capture discarded.",
            overflow_offsets,
        )
        shutil.rmtree(local_dir)
        return

    actual_size = raw_path.stat().st_size
    expected_size = args.sample_count * 4

    logger.info("Expected samples: %d", args.sample_count)
    logger.info("Expected size: %d bytes", expected_size)
    logger.info("Actual size: %d bytes", actual_size)

    check_parseval(
        path=str(raw_path),
        sample_start=int(0.5 * args.sample_rate),
        sample_count=100 * 16384,
        sample_rate=args.sample_rate,
        center_frequency=args.frequency,
    )

    baseline_skip = 0.5

    if args.dc_offset_mode == "freeze":
        baseline_skip += 4096 / args.sample_rate

    stats = compute_baseline(
        path=str(raw_path),
        sample_rate=args.sample_rate,
        skip=baseline_skip,
    )

    logger.info("Recording stats: %s", stats)

    local_base_path = local_dir / f"record_{node_name}"

    annotations = timeline_to_sigmf_annotations(
        events=timeline,
        rx_sample_rate=args.sample_rate,
        rx_center_frequency=args.frequency,
        rx_data_path=str(raw_path),
        baseline_stat=stats,
    )

    local_data_path, local_meta_path = write_sigmf(
        base_path=str(local_base_path),
        data_file=str(raw_path),
        stat=stats,
        sample_rate=args.sample_rate,
        center_freq=args.frequency,
        hardware=tb.src.get_usrp_info().get("mboard_id"),
        author="Andrea Joly",
        description=f"CorteXforge recording from {node_name}",
        gain=args.gain,
        annotations=annotations,
    )

    final_out_dir.mkdir(parents=True, exist_ok=True)

    local_data_path = Path(local_data_path)
    local_meta_path = Path(local_meta_path)

    final_data_path = final_out_dir / local_data_path.name
    final_meta_path = final_out_dir / local_meta_path.name

    logger.info(
        "Copying dataset to NFS: %s",
        final_data_path,
    )

    shutil.copy2(local_data_path, final_data_path)

    shutil.copy2(local_meta_path, final_meta_path)

    logger.info(
        "SigMF successfully published: %s and %s",
        final_data_path,
        final_meta_path,
    )
    shutil.rmtree(local_dir)
    logger.info(
        "Local capture data removed: %s",
        local_dir,
    )
