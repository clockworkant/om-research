"""
test_attribute_byte.py — Test attribute byte 0x00 vs 0x40 effect on commands.

Hypothesis: Attribute byte 0x00 vs 0x40 may affect command processing.
- 0x40 = command requiring ACK (documented)
- 0x00 = response/ACK or no-ACK command

Usage:
    python experiments/test_attribute_byte.py --device "Osmo Mobile 3"

The test sends rotate commands with attr=0x00, then attr=0x40, and compares
whether the gimbal executes both or only one.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import argparse
from harness import assert_true, run
from gimbal import Gimbal, _crc8, _crc16


def parse_args():
    parser = argparse.ArgumentParser(description="Test attribute byte handling")
    parser.add_argument("--device", required=True, help='BLE device name or MAC')
    parser.add_argument("--timeout", type=float, default=30.0)
    return parser.parse_args()


def build_rotate_packet(
    gimbal: Gimbal,
    yaw: int,
    pitch: int = 0,
    roll: int = 0,
    time: int = 15,
    mode: int = 0x04,
    attr: int = 0x40,
) -> bytes:
    """Build a rotation packet with custom attribute byte."""
    cmd_set = 0x04
    cmd = 0x14  # Position mode

    payload = (
        yaw.to_bytes(2, "little", signed=True)
        + roll.to_bytes(2, "little", signed=True)
        + pitch.to_bytes(2, "little", signed=True)
        + bytes([mode, time])
    )

    total_len = 4 + 7 + len(payload) + 2
    len_lo = total_len & 0xFF
    len_hi = ((total_len >> 8) & 0x03) | 0x04
    header_pre = bytes([0x55, len_lo, len_hi])
    crc8_val = _crc8(header_pre)
    header = header_pre + bytes([crc8_val])

    # Use gimbal's sequence number
    seq_lo = gimbal._seq & 0xFF
    seq_hi = (gimbal._seq >> 8) & 0xFF
    gimbal._seq = (gimbal._seq + 1) & 0xFFFF

    body = bytes([0x02, 0x04, seq_lo, seq_hi, attr, cmd_set, cmd])
    packet_without_crc = header + body + payload
    crc16_val = _crc16(packet_without_crc, init=0x3692)
    crc16 = crc16_val.to_bytes(2, "little")

    return packet_without_crc + crc16


async def test_rotate_with_attr(gimbal: Gimbal, attr: int, label: str) -> float:
    """Send a rotate command with given attr and measure movement."""
    print(f"\n--- Testing {label} (attr=0x{attr:02X}) ---")

    baseline = gimbal.attitude
    if not baseline:
        baseline = await gimbal.wait_for_attitude(timeout=5.0)
    baseline_yaw = baseline.yaw

    print(f"  Baseline yaw: {baseline_yaw / 10:.1f} deg")

    # Build and send packet with custom attribute
    packet = build_rotate_packet(gimbal, yaw=200, attr=attr)  # +20 deg
    print(f"  Packet: {packet.hex(' ')}")

    # Write using gimbal's internal method
    for chunk in gimbal._chunk_msg(packet):
        await gimbal._ble_client.write_gatt_char(gimbal.FFF5, chunk)

    # Wait and collect result
    await asyncio.sleep(2.5)

    final = gimbal.attitude
    if final:
        delta = abs((final.yaw - baseline_yaw) / 10)
        print(f"  Final yaw: {final.yaw / 10:.1f} deg")
        print(f"  Delta: {delta:.1f} deg")
        return delta
    return 0.0


async def main():
    args = parse_args()
    print(f"=== Attribute Byte Test ===")
    print(f"Device: {args.device}\n")

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        print("Waiting for initial attitude...")
        await g.wait_for_attitude(timeout=5.0)

        # Track responses
        responses = {"0x00": [], "0x40": []}

        def on_packet(cmd_set, cmd, payload, raw):
            if cmd_set == 0x04 and cmd == 0x14:
                # Rotation response
                attr_byte = raw[8] if len(raw) > 8 else None
                responses.setdefault(f"0x{attr_byte:02X}" if attr_byte else "unknown", []).append(payload)
                print(f"  [RECV] Response to rotate: attr_in_response={f'{attr_byte:#04x}' if attr_byte is not None else 'N/A'}")

        g.subscribe_notifications(on_packet)

        # Test 1: attr=0x00
        delta_00 = await test_rotate_with_attr(g, attr=0x00, label="attr=0x00 (response/no-ACK)")
        result_00 = "EXECUTED" if delta_00 >= 10 else "IGNORED"
        print(f"  Result: {result_00}")

        # Return to baseline
        await asyncio.sleep(1.0)
        await g.rotate(yaw=-200, pitch=0, roll=0, time=10, mode=Gimbal.RotationMode.RELATIVE)
        await asyncio.sleep(2.0)

        # Test 2: attr=0x40
        delta_40 = await test_rotate_with_attr(g, attr=0x40, label="attr=0x40 (requires ACK)")
        result_40 = "EXECUTED" if delta_40 >= 10 else "IGNORED"
        print(f"  Result: {result_40}")

        g.unsubscribe_notifications(on_packet)

        # Summary
        print(f"\n--- Results Summary ---")
        print(f"  attr=0x00: delta={delta_00:.1f} deg -> {result_00}")
        print(f"  attr=0x40: delta={delta_40:.1f} deg -> {result_40}")

        if delta_40 >= 10 and delta_00 < 10:
            print(f"\n*** FINDING: attr=0x40 REQUIRED ***")
            print(f"    Gimbal only executes commands with attr=0x40")
        elif delta_40 >= 10 and delta_00 >= 10:
            print(f"\n*** FINDING: Both attr values work ***")
            print(f"    Gimbal executes commands regardless of attr byte")
        elif delta_40 < 10 and delta_00 >= 10:
            print(f"\n*** UNEXPECTED: attr=0x00 works but attr=0x40 doesn't ***")
            print(f"    This contradicts documentation - needs investigation")
        else:
            print(f"\n*** INCONCLUSIVE: Neither command executed ***")
            print(f"    May be a different issue (BLE, gimbal state, etc.)")

        assert_true(delta_40 >= 10, "attr=0x40 command executed")

        print("\nDisconnecting...")

    print("Done.")


run(main())
