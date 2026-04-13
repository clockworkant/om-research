"""
test_waypoint_limit.py — Tests whether timelapse firmware supports >4 keyframes.

Usage:
    python experiments/test_waypoint_limit.py --device "Osmo Mobile 3"
    python experiments/test_waypoint_limit.py --device "Osmo Mobile 3" --skip-baseline

The script tests several scenarios to determine if the 4-waypoint limit is a
firmware constraint or just a Mimo app limitation:

  1. Baseline: 4 keyframes (52-byte payload) - verify current limit works
  2. Extended: 5 keyframes (62-byte payload) - test if firmware accepts larger
  3. Extended: 6 keyframes (72-byte payload) - test 6 keyframes
  4. Overflow: count=5 with only 4 actual keyframes - test count mismatch

Keyframe values are in tenths of degrees.
"""

import argparse
import asyncio
import struct
import sys
from dataclasses import dataclass
from typing import Optional

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent))

from harness import assert_true, run
from gimbal import Attitude, Gimbal


@dataclass
class TestResult:
    name: str
    payload_size: int
    keyframe_count: int
    sent_ok: bool
    ack_received: bool
    nak_received: bool
    connection_dropped: bool
    gimbal_moved: bool
    yaw_spread: float
    notes: str = ""


async def start_timelapse_extended(
    gimbal: Gimbal,
    keyframes: list[tuple[int, int, int]],
    duration_ms: int,
    count_override: Optional[int] = None,
) -> bytes:
    """
    Like start_timelapse but allows >4 keyframes with variable payload size.

    Args:
        gimbal: Connected Gimbal instance
        keyframes: List of (yaw, roll, pitch) tuples in tenths of degrees
        duration_ms: Total pan duration in milliseconds
        count_override: If set, use this value for count field instead of len(keyframes)

    Returns:
        The raw DUML packet that was sent
    """
    num_kf = len(keyframes)
    count_field = count_override if count_override is not None else num_kf
    payload_size = 8 + (num_kf * 10)  # Header + keyframes

    payload = bytearray(payload_size)
    payload[0] = 0x12  # START opcode
    payload[1] = count_field
    payload[2] = duration_ms & 0xFF
    payload[3] = (duration_ms >> 8) & 0xFF
    # bytes 4-7 reserved zeros

    offset = 8
    for yaw, roll, pitch in keyframes:
        struct.pack_into("<hhh", payload, offset, yaw, roll, pitch)
        # 4 bytes padding per keyframe (10 bytes total per KF)
        offset += 10

    packet = gimbal._build_duml_packet(0x04, 0x25, bytes(payload))
    print(f"    [DEBUG] Extended timelapse payload ({len(payload)}B): {payload.hex(' ')}")
    print(f"    [DEBUG] Full DUML packet ({len(packet)}B): {packet.hex(' ')}")
    await gimbal._write(packet)
    return packet


async def run_test(
    gimbal: Gimbal,
    name: str,
    keyframes: list[tuple[int, int, int]],
    duration_ms: int,
    count_override: Optional[int] = None,
) -> TestResult:
    """
    Run a single timelapse test and capture the result.
    """
    print(f"\n{'='*60}")
    print(f"TEST: {name}")
    print(f"  Keyframes: {len(keyframes)}")
    print(f"  Count field: {count_override if count_override is not None else len(keyframes)}")
    print(f"  Expected payload size: {8 + len(keyframes) * 10} bytes")
    print(f"{'='*60}")

    result = TestResult(
        name=name,
        payload_size=8 + len(keyframes) * 10,
        keyframe_count=len(keyframes),
        sent_ok=False,
        ack_received=False,
        nak_received=False,
        connection_dropped=False,
        gimbal_moved=False,
        yaw_spread=0.0,
    )

    # Track responses
    responses: list[tuple[int, int, bytes]] = []

    def on_packet(cmd_set, cmd, payload, raw):
        # Log timelapse-related responses
        if cmd in (0x25, 0x27, 0x38):
            print(f"    [RECV] cs={cmd_set:#04x} cmd={cmd:#04x} payload={payload.hex()}")
            responses.append((cmd_set, cmd, bytes(payload)))

    gimbal.subscribe_notifications(on_packet)

    # Collect attitude samples
    samples: list[Attitude] = []

    def on_attitude(att):
        samples.append(att)

    gimbal.subscribe_attitude(on_attitude)

    try:
        # Check connection before
        if not gimbal._ble_client.is_connected:
            result.connection_dropped = True
            result.notes = "Connection lost before test"
            return result

        # Send feature control
        await gimbal.send_feature_control()
        await asyncio.sleep(0.2)

        # Send the extended timelapse command
        print(f"\n  Sending timelapse command...")
        try:
            await start_timelapse_extended(gimbal, keyframes, duration_ms, count_override)
            result.sent_ok = True
        except Exception as e:
            result.notes = f"Send failed: {e}"
            return result

        # Wait a bit for initial response
        await asyncio.sleep(0.5)

        # Check for ACK/NAK in responses
        for cs, cmd, payload in responses:
            if cmd == 0x25:
                # Check payload for ACK (0x00) or NAK pattern
                if len(payload) >= 1:
                    if payload[0] == 0x00:
                        result.ack_received = True
                        print(f"    [ACK] Received ACK response")
                    elif payload[0] in (0x01, 0xFF):
                        result.nak_received = True
                        print(f"    [NAK] Received NAK response: {payload.hex()}")

        # Monitor for the test duration (shortened for testing)
        test_duration = min(duration_ms / 1000, 10)  # Cap at 10 seconds for testing
        print(f"\n  Monitoring gimbal for {test_duration:.1f}s...")

        elapsed = 0.0
        interval = 1.0
        while elapsed < test_duration:
            await asyncio.sleep(interval)
            elapsed += interval

            # Check connection
            if not gimbal._ble_client.is_connected:
                result.connection_dropped = True
                result.notes = f"Connection dropped at {elapsed:.1f}s"
                print(f"    [WARN] Connection dropped!")
                break

            # Send periodic feature control
            await gimbal.send_feature_control()

            # Log current attitude
            if gimbal.attitude:
                print(f"    [{elapsed:.0f}s] Attitude: {gimbal.attitude}")

        # Stop timelapse
        if gimbal._ble_client.is_connected:
            print(f"\n  Sending STOP...")
            await gimbal.stop_timelapse()
            await asyncio.sleep(0.5)

    finally:
        gimbal.unsubscribe_notifications(on_packet)
        gimbal.unsubscribe_attitude(on_attitude)

    # Analyze attitude samples
    if samples and len(samples) >= 2:
        yaw_spread = max(s.yaw for s in samples) - min(s.yaw for s in samples)
        result.yaw_spread = yaw_spread / 10  # Convert to degrees
        result.gimbal_moved = yaw_spread > 50  # More than 5 degrees of movement
        print(f"\n  Movement detected: yaw spread = {result.yaw_spread:.1f} degrees")

    return result


def generate_keyframes(
    start_yaw: int,
    start_roll: int,
    count: int,
    yaw_step: int = 100,
) -> list[tuple[int, int, int]]:
    """
    Generate evenly spaced keyframes for testing.

    Args:
        start_yaw: Starting yaw in tenths of degrees
        start_roll: Starting roll in tenths of degrees
        count: Number of keyframes to generate
        yaw_step: Yaw increment per keyframe in tenths of degrees

    Returns:
        List of (yaw, roll, pitch) tuples
    """
    keyframes = []
    for i in range(count):
        yaw = start_yaw + (i * yaw_step)
        keyframes.append((yaw, start_roll, 500 if i == 0 else 0))
    return keyframes


async def main():
    parser = argparse.ArgumentParser(description="Test timelapse waypoint limit")
    parser.add_argument("--device", required=True, help='BLE device name or MAC')
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--skip-baseline", action="store_true", help="Skip 4-keyframe baseline test")
    parser.add_argument("--duration", type=int, default=10000, help="Test duration in ms (default: 10000)")
    args = parser.parse_args()

    results: list[TestResult] = []

    print(f"Connecting to '{args.device}'...")

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        print("Waiting for initial attitude...")
        point_a = await g.wait_for_attitude(timeout=5.0)
        print(f"  Initial attitude: {point_a}")

        # Use notification values for starting position
        start_yaw = point_a.pitch
        start_roll = point_a.yaw

        # Test 1: Baseline - 4 keyframes (standard 52-byte payload)
        if not args.skip_baseline:
            kf4 = generate_keyframes(start_yaw, start_roll, count=4, yaw_step=100)
            result = await run_test(g, "Baseline: 4 keyframes (52B)", kf4, args.duration)
            results.append(result)
            await asyncio.sleep(2)  # Cooldown between tests

        # Test 2: Extended - 5 keyframes (62-byte payload)
        kf5 = generate_keyframes(start_yaw, start_roll, count=5, yaw_step=80)
        result = await run_test(g, "Extended: 5 keyframes (62B)", kf5, args.duration)
        results.append(result)
        await asyncio.sleep(2)

        # Test 3: Extended - 6 keyframes (72-byte payload)
        if g._ble_client.is_connected:
            kf6 = generate_keyframes(start_yaw, start_roll, count=6, yaw_step=70)
            result = await run_test(g, "Extended: 6 keyframes (72B)", kf6, args.duration)
            results.append(result)
            await asyncio.sleep(2)

        # Test 4: Overflow - count=5 but only 4 keyframes
        if g._ble_client.is_connected:
            kf4_overflow = generate_keyframes(start_yaw, start_roll, count=4, yaw_step=100)
            result = await run_test(
                g, "Overflow: count=5, actual=4 keyframes", kf4_overflow, args.duration, count_override=5
            )
            results.append(result)

        print("\nDisconnecting...")

    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print(f"{'Test':<40} {'Size':>6} {'KF':>4} {'ACK':>5} {'NAK':>5} {'Move':>6} {'Drop':>5}")
    print("-" * 70)
    for r in results:
        ack = "Y" if r.ack_received else "N"
        nak = "Y" if r.nak_received else "N"
        move = f"{r.yaw_spread:.1f}" if r.gimbal_moved else "N"
        drop = "Y" if r.connection_dropped else "N"
        print(f"{r.name:<40} {r.payload_size:>5}B {r.keyframe_count:>4} {ack:>5} {nak:>5} {move:>6} {drop:>5}")
        if r.notes:
            print(f"  Notes: {r.notes}")

    print("\n" + "=" * 70)
    print("ANALYSIS")
    print("=" * 70)

    # Analyze results
    baseline_ok = any(r.keyframe_count == 4 and r.gimbal_moved and not r.nak_received for r in results)
    extended_ok = any(r.keyframe_count > 4 and r.gimbal_moved and not r.nak_received for r in results)
    extended_nak = any(r.keyframe_count > 4 and r.nak_received for r in results)
    extended_drop = any(r.keyframe_count > 4 and r.connection_dropped for r in results)

    if extended_ok:
        print("FINDING: Firmware ACCEPTS >4 keyframes! The 4-waypoint limit is a Mimo app limitation.")
    elif extended_nak:
        print("FINDING: Firmware REJECTS >4 keyframes with NAK. The 4-waypoint limit is a firmware constraint.")
    elif extended_drop:
        print("FINDING: Connection drops with >4 keyframes. Firmware may not support larger payloads.")
    else:
        print("FINDING: Inconclusive - gimbal did not move in extended tests. May need further investigation.")

    if baseline_ok:
        print("Baseline (4 keyframes) confirmed working.")

    print("\nDone.")


run(main())
