"""
test_timelapse.py — Validates the full A→B timelapse sequence (cmd=0x25).

Usage:
    python experiments/test_timelapse.py --device "Osmo Mobile 3"
    python experiments/test_timelapse.py --device "Osmo Mobile 3" --yaw 300 --pitch 100 --duration 8

The script captures the current gimbal position as point A, adds the given
yaw/pitch offsets to derive point B, then executes a timelapse between them.
It monitors attitude pushes to verify the gimbal actually moves.

Keyframe values are in tenths of degrees (e.g. --yaw 300 = 30°).
"""

import argparse
import asyncio
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent))

from harness import assert_true, parse_args, run
from gimbal import Attitude, Gimbal


def parse_timelapse_args():
    parser = argparse.ArgumentParser(description="Validate A→B timelapse sequence")
    parser.add_argument("--device", required=True, help='BLE device name or MAC')
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--yaw", type=int, default=300, help="Yaw delta in tenths of degrees (default: 300 = 30°)")
    parser.add_argument("--pitch", type=int, default=0, help="Pitch delta in tenths of degrees (default: 0)")
    parser.add_argument("--duration", type=int, default=60, help="Timelapse duration in seconds (default: 60, min: 60)")
    return parser.parse_args()


async def main():
    args = parse_timelapse_args()
    # # Mimo app minimum is 60 seconds; gimbal may reject shorter durations
    # duration_s = max(args.duration, 60)
    # if args.duration < 60:
    #     print(f"Note: Duration increased to 60s (minimum supported)")
    duration_ms = args.duration * 1000
    print(f"Connecting to '{args.device}'...")

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        print("Waiting for initial attitude (point A)...")
        point_a = await g.wait_for_attitude(timeout=5.0)
        print(f"  Point A: {point_a}")

        # Use notification values with axis swap (pitch→yaw, yaw→roll)
        # Based on evidence: notification.pitch appears in timelapse.yaw
        # Third angle (pitch in timelapse) is constant 500 per Mimo captures
        tl_yaw_a = point_a.pitch  # Notification pitch → timelapse yaw
        tl_roll_a = point_a.yaw   # Notification yaw → timelapse roll

        tl_yaw_b = point_a.pitch + args.pitch  # Add pitch delta
        tl_roll_b = point_a.yaw + args.yaw     # Add yaw delta (pan)

        print(f"  Timelapse A: yaw={tl_yaw_a/10:.1f}° roll={tl_roll_a/10:.1f}° pitch=50.0°")
        print(f"  Timelapse B: yaw={tl_yaw_b/10:.1f}° roll={tl_roll_b/10:.1f}° pitch=0.0°")
        print(f"  Duration: {duration_ms}ms")

        # Log all incoming packets briefly
        seen_cmds = set()
        def on_packet(cmd_set, cmd, payload, raw):
            key = (cmd_set, cmd)
            # Always log cmd=0x25/0x27/0x38 responses with full payload (timelapse related)
            if cmd in (0x25, 0x27, 0x38):
                print(f"  [RECV] cs={cmd_set:#04x} cmd={cmd:#04x} payload={payload.hex()} raw={raw[:30].hex()}...")
            elif key not in seen_cmds:
                seen_cmds.add(key)
                print(f"  [RECV] cs={cmd_set:#04x} cmd={cmd:#04x}")
        g.subscribe_notifications(on_packet)

        print("\n--- Pre-timelapse setup ---")
        # Send feature control (cmd=0x54) before timelapse
        await g.send_feature_control()
        await asyncio.sleep(0.2)

        # Collect attitude samples during timelapse to verify movement
        samples: list[Attitude] = []

        def on_attitude(att):
            samples.append(att)

        g.subscribe_attitude(on_attitude)

        print(f"\n--- Starting timelapse ({args.duration}s) ---")
        # Use 2 keyframes (A→B) as observed in Mimo captures
        # KF1 pitch = 500 (50.0°), KF2 pitch = 0 (per Mimo capture pattern)
        keyframes = [
            (tl_yaw_a, tl_roll_a, 500),  # KF1: start position, pitch=500
            (tl_yaw_b, tl_roll_b, 0),    # KF2: end position, pitch=0
        ]
        print(f"  Raw keyframes (tenths): {keyframes}")
        await g.start_timelapse(keyframes, duration_ms)

        # Send feature control (cmd=0x54) every ~1 second during timelapse
        print("  Sending periodic cmd=0x54 during timelapse...")
        elapsed = 0.0
        interval = 1.0
        total_time = duration_ms / 1000
        while elapsed < total_time:
            await asyncio.sleep(interval)
            elapsed += interval
            await g.send_feature_control()  # cmd=0x54
            print(f"    [{elapsed:.0f}s] Sent cmd=0x54")

        await asyncio.sleep(1.5)  # Extra buffer after timelapse ends

        g.unsubscribe_attitude(on_attitude)

        print(f"\n--- Sending STOP ---")
        await g.stop_timelapse()
        await asyncio.sleep(0.5)

        final = g.attitude
        print(f"  Final attitude: {final}")

        # Assertions
        print("\n--- Results ---")
        assert_true(len(samples) >= 3, f"Received attitude pushes during timelapse (got {len(samples)})")

        if samples and len(samples) >= 2:
            yaw_spread = max(s.yaw for s in samples) - min(s.yaw for s in samples)
            pitch_spread = max(s.pitch for s in samples) - min(s.pitch for s in samples)
            expected_yaw_move = abs(args.yaw)
            expected_pitch_move = abs(args.pitch)

            if expected_yaw_move > 0:
                assert_true(
                    yaw_spread / 10 >= expected_yaw_move / 10 * 0.5,
                    f"Yaw moved ≥50% of commanded {args.yaw/10:.1f}° (spread={yaw_spread/10:.1f}°)",
                )
            if expected_pitch_move > 0:
                assert_true(
                    pitch_spread / 10 >= expected_pitch_move / 10 * 0.5,
                    f"Pitch moved ≥50% of commanded {args.pitch/10:.1f}° (spread={pitch_spread/10:.1f}°)",
                )

            print(f"\n  Attitude range during timelapse:")
            print(f"    Yaw:   {min(s.yaw for s in samples)/10:.1f}° → {max(s.yaw for s in samples)/10:.1f}°  (spread={yaw_spread/10:.1f}°)")
            print(f"    Pitch: {min(s.pitch for s in samples)/10:.1f}° → {max(s.pitch for s in samples)/10:.1f}°  (spread={pitch_spread/10:.1f}°)")

        print("\nDisconnecting...")

    print("\nDone.")


run(main())
