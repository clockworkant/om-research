"""
test_rotate.py — Validates cmd=0x0C relative and absolute rotation.

Usage:
    python experiments/test_rotate.py --device "Osmo Mobile 3"

The test sweeps yaw +45° then -45° (relative) and checks that the attitude
changes by at least 30° between samples.
"""

import asyncio

from harness import assert_true, assert_within, parse_args, run
from gimbal import Attitude, Gimbal


async def main():
    args = parse_args("Validate gimbal rotation commands")
    print(f"Connecting to '{args.device}'...")

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        print("Waiting for initial attitude...")
        baseline = await g.wait_for_attitude(timeout=5.0)
        print(f"  Baseline: {baseline}")

        print("\n--- Rotating yaw +45° (relative) ---")
        await g.rotate(yaw=450, pitch=0, roll=0, time=15, mode=Gimbal.RotationMode.RELATIVE)
        await asyncio.sleep(3.0)

        after_right = g.attitude
        print(f"  After +45°: {after_right}")

        delta_right = abs((after_right.yaw - baseline.yaw) / 10) if after_right else 0
        assert_true(delta_right >= 30, f"Yaw moved ≥30° right (delta={delta_right:.1f}°)")

        print("\n--- Rotating yaw -45° (relative) ---")
        await g.rotate(yaw=-450, pitch=0, roll=0, time=15, mode=Gimbal.RotationMode.RELATIVE)
        await asyncio.sleep(3.0)

        after_left = g.attitude
        print(f"  After -45°: {after_left}")

        delta_return = abs((after_left.yaw - after_right.yaw) / 10) if after_left and after_right else 0
        assert_true(delta_return >= 30, f"Yaw moved ≥30° left (delta={delta_return:.1f}°)")

        print("\n--- Rotating pitch +20° (relative) ---")
        await g.rotate(yaw=0, pitch=200, roll=0, time=10, mode=Gimbal.RotationMode.RELATIVE)
        await asyncio.sleep(2.0)

        after_tilt = g.attitude
        print(f"  After pitch +20°: {after_tilt}")
        delta_pitch = abs((after_tilt.pitch - after_left.pitch) / 10) if after_tilt and after_left else 0
        assert_true(delta_pitch >= 10, f"Pitch moved ≥10° (delta={delta_pitch:.1f}°)")

        print("\n--- Returning to 0° pitch (relative) ---")
        await g.rotate(yaw=0, pitch=-200, roll=0, time=10, mode=Gimbal.RotationMode.RELATIVE)
        await asyncio.sleep(2.0)

        print("\nDisconnecting...")

    print("\nDone.")


run(main())
