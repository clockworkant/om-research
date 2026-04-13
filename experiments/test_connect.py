"""
test_connect.py — Validates BLE connection, heartbeat, battery push, and attitude push.

Usage:
    python experiments/test_connect.py --device "Osmo Mobile 3"
"""

import asyncio
import sys

from harness import assert_true, parse_args, run, wait_for_notification
from gimbal import Gimbal


async def main():
    args = parse_args("Validate BLE connection and basic notification reception")
    print(f"Connecting to '{args.device}'...")

    async with Gimbal(args.device, timeout=args.timeout) as g:
        print("Connected. Starting heartbeat loop...")
        await g.start_heartbeat_loop(interval=1.0)

        print("\n--- Waiting for notifications (5s) ---")

        # Test: battery push received
        try:
            battery_payload = await wait_for_notification(g, cmd_set=0x05, cmd=0x06, timeout=5.0)
            assert_true(True, f"Battery push received: {battery_payload[0]}%")
        except asyncio.TimeoutError:
            assert_true(False, "Battery push received (timeout)")

        # Test: attitude push received
        try:
            att = await g.wait_for_attitude(timeout=5.0)
            assert_true(True, f"Attitude push received: {att}")
        except asyncio.TimeoutError:
            assert_true(False, "Attitude push received (timeout)")
            att = None

        # Print live attitude for 3 more seconds
        if att is not None:
            print("\n--- Live attitude for 3s ---")
            count = 0

            def on_attitude(a):
                nonlocal count
                d = a.in_degrees()
                print(f"  yaw={d['yaw']:7.1f}°  pitch={d['pitch']:7.1f}°  roll={d['roll']:7.1f}°  yaw_body={d['yaw_body']:7.1f}°")
                count += 1

            g.subscribe_attitude(on_attitude)
            await asyncio.sleep(3.0)
            g.unsubscribe_attitude(on_attitude)
            assert_true(count >= 2, f"Attitude pushes at ~1Hz (got {count} in 3s)")

        print("\nDisconnecting...")

    print("\nDone.")


run(main())
