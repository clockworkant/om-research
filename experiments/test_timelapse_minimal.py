"""
test_timelapse_minimal.py — Test which timelapse setup commands are required.

Hypothesis: Some timelapse setup commands may be optional (cmd=0x2b, cmdSet=0xEE:0x02).

Usage:
    python experiments/test_timelapse_minimal.py --device "Osmo Mobile 3"
    python experiments/test_timelapse_minimal.py --device "Osmo Mobile 3" --skip-enable
    python experiments/test_timelapse_minimal.py --device "Osmo Mobile 3" --skip-mode-cmd
    python experiments/test_timelapse_minimal.py --device "Osmo Mobile 3" --skip-enable --skip-mode-cmd

Runs a 60s timelapse with 30 deg yaw sweep. PASS if gimbal moves >= 20 deg.

Flags:
    --skip-enable:   Skip cmd=0x2b (timelapse enable) before starting
    --skip-mode-cmd: Skip cmdSet=0xEE cmd=0x02 during timelapse execution
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from harness import assert_true, run
from gimbal import Attitude, Gimbal


def parse_args():
    parser = argparse.ArgumentParser(description="Test minimal timelapse command set")
    parser.add_argument("--device", required=True, help='BLE device name or MAC')
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--skip-enable",
        action="store_true",
        help="Skip cmd=0x2b (timelapse enable) before timelapse",
    )
    parser.add_argument(
        "--skip-mode-cmd",
        action="store_true",
        help="Skip cmdSet=0xEE cmd=0x02 during timelapse",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=60,
        help="Timelapse duration in seconds (default: 60, min: 60)",
    )
    parser.add_argument(
        "--yaw-delta",
        type=int,
        default=300,
        help="Yaw sweep in tenths of degrees (default: 300 = 30 deg)",
    )
    return parser.parse_args()


async def main():
    args = parse_args()
    duration_s = max(args.duration, 60)
    duration_ms = duration_s * 1000

    skip_list = []
    if args.skip_enable:
        skip_list.append("cmd=0x2b")
    if args.skip_mode_cmd:
        skip_list.append("cmdSet=0xEE:0x02")

    skip_desc = ", ".join(skip_list) if skip_list else "none"
    print(f"=== Minimal Timelapse Test ===")
    print(f"Device: {args.device}")
    print(f"Duration: {duration_s}s, Yaw sweep: {args.yaw_delta / 10:.1f} deg")
    print(f"Skipping: {skip_desc}\n")

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        print("Waiting for initial attitude...")
        point_a = await g.wait_for_attitude(timeout=5.0)
        print(f"  Point A: yaw={point_a.yaw / 10:.1f} deg, pitch={point_a.pitch / 10:.1f} deg")

        # Build keyframes using axis swap convention (notification pitch -> timelapse yaw)
        tl_yaw_a = point_a.pitch
        tl_roll_a = point_a.yaw
        tl_yaw_b = point_a.pitch
        tl_roll_b = point_a.yaw + args.yaw_delta

        print(f"\n--- Pre-timelapse setup ---")

        # Always send feature control (cmd=0x54)
        print("  Sending cmd=0x54 (feature control)")
        await g.send_feature_control()
        await asyncio.sleep(0.2)

        if not args.skip_mode_cmd:
            print("  Sending cmdSet=0xEE cmd=0x02 (mode ready)")
            await g.send_mode_command(executing=False)
            await asyncio.sleep(0.2)
        else:
            print("  [SKIPPED] cmdSet=0xEE cmd=0x02 (mode ready)")

        if not args.skip_enable:
            print("  Sending cmd=0x2b (timelapse enable)")
            await g.send_timelapse_enable()
            await asyncio.sleep(0.2)
        else:
            print("  [SKIPPED] cmd=0x2b (timelapse enable)")

        # Collect attitude samples
        samples: list[Attitude] = []

        def on_attitude(att):
            samples.append(att)

        g.subscribe_attitude(on_attitude)

        print(f"\n--- Starting timelapse ({duration_s}s) ---")
        keyframes = [
            (tl_yaw_a, tl_roll_a, 500),  # KF1: start position
            (tl_yaw_b, tl_roll_b, 0),    # KF2: end position
        ]
        print(f"  Keyframes: {keyframes}")
        await g.start_timelapse(keyframes, duration_ms)

        if not args.skip_mode_cmd:
            await asyncio.sleep(0.05)
            await g.send_mode_command(executing=True)

        # Periodic updates during timelapse
        elapsed = 0.0
        interval = 1.0
        while elapsed < duration_s:
            await asyncio.sleep(interval)
            elapsed += interval

            if not args.skip_mode_cmd:
                await g.send_mode_command(executing=True)
            await g.send_feature_control()

            # Progress indicator every 10s
            if int(elapsed) % 10 == 0:
                current = g.attitude
                if current:
                    print(f"    [{elapsed:.0f}s] yaw={current.yaw / 10:.1f} deg")

        await asyncio.sleep(1.5)
        g.unsubscribe_attitude(on_attitude)

        print(f"\n--- Sending STOP ---")
        await g.stop_timelapse()
        await asyncio.sleep(0.5)

        # Analyze results
        print(f"\n--- Results ---")
        print(f"  Attitude samples collected: {len(samples)}")

        if samples and len(samples) >= 2:
            yaw_min = min(s.yaw for s in samples)
            yaw_max = max(s.yaw for s in samples)
            yaw_spread = (yaw_max - yaw_min) / 10

            print(f"  Yaw range: {yaw_min / 10:.1f} deg -> {yaw_max / 10:.1f} deg")
            print(f"  Yaw spread: {yaw_spread:.1f} deg (expected ~{args.yaw_delta / 10:.1f} deg)")

            threshold = 20.0  # At least 20 deg movement for 30 deg sweep
            passed = yaw_spread >= threshold
            assert_true(passed, f"Gimbal moved >= {threshold} deg")

            if passed:
                skip_msg = f"even with skipped: {skip_desc}" if skip_list else "with full command set"
                print(f"\n*** PASS *** Timelapse works {skip_msg}")
            else:
                print(f"\n*** FAIL *** Gimbal did not move sufficiently")
                if skip_list:
                    print(f"           Skipped commands may be REQUIRED: {skip_desc}")
        else:
            print("  FAIL: Not enough attitude samples to analyze")

        print("\nDisconnecting...")

    print("Done.")


run(main())
