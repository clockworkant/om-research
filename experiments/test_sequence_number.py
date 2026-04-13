"""
test_sequence_number.py — Test whether gimbal requires incrementing seq numbers.

Hypothesis: Gimbal accepts static seq=1 (app.js behavior) vs requiring
incrementing seq (gimbal.py behavior).

Usage:
    python experiments/test_sequence_number.py --device "Osmo Mobile 3"
    python experiments/test_sequence_number.py --device "Osmo Mobile 3" --static

The test sends 5 consecutive rotate commands (+10 deg yaw each) and checks
that all 5 execute and attitude changes ~50 deg total.

PASS criteria: Yaw changes by at least 35 deg (70% of expected 50 deg)
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import argparse
from harness import assert_true, run
from gimbal import Gimbal


class StaticSeqGimbal(Gimbal):
    """Gimbal subclass that always uses seq=1 (mimics app.js behavior)."""

    def _build_duml_packet(self, cmd_set: int, cmd: int, payload: bytes) -> bytes:
        # Import CRC functions from parent module
        from gimbal import _crc8, _crc16

        total_len = 4 + 7 + len(payload) + 2
        len_lo = total_len & 0xFF
        len_hi = ((total_len >> 8) & 0x03) | 0x04
        header_pre = bytes([0x55, len_lo, len_hi])
        crc8_val = _crc8(header_pre)
        header = header_pre + bytes([crc8_val])

        # Static sequence number = 1 (app.js style)
        seq_lo = 0x01
        seq_hi = 0x00
        # Note: do NOT increment self._seq

        body = bytes([0x02, 0x04, seq_lo, seq_hi, 0x40, cmd_set, cmd])
        packet_without_crc = header + body + payload
        crc16_val = _crc16(packet_without_crc, init=0x3692)
        crc16 = crc16_val.to_bytes(2, "little")

        return packet_without_crc + crc16


def parse_args():
    parser = argparse.ArgumentParser(description="Test sequence number handling")
    parser.add_argument("--device", required=True, help='BLE device name or MAC')
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--static",
        action="store_true",
        help="Use static seq=1 (app.js style); default uses incrementing seq (gimbal.py style)",
    )
    return parser.parse_args()


async def main():
    args = parse_args()
    mode = "STATIC seq=1" if args.static else "INCREMENTING seq"
    print(f"=== Sequence Number Test: {mode} ===")
    print(f"Device: {args.device}\n")

    GimbalClass = StaticSeqGimbal if args.static else Gimbal
    async with GimbalClass(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        print("Waiting for initial attitude...")
        baseline = await g.wait_for_attitude(timeout=5.0)
        print(f"  Baseline yaw: {baseline.yaw / 10:.1f} deg")

        print(f"\n--- Sending 5 consecutive rotations (+10 deg yaw each) ---")
        for i in range(5):
            print(f"  Command {i + 1}/5: yaw +100 (10 deg)")
            await g.rotate(yaw=100, pitch=0, roll=0, time=10, mode=Gimbal.RotationMode.RELATIVE)
            await asyncio.sleep(1.5)

            current = g.attitude
            if current:
                delta = (current.yaw - baseline.yaw) / 10
                print(f"    Current yaw: {current.yaw / 10:.1f} deg (delta: {delta:+.1f} deg)")

        await asyncio.sleep(1.0)
        final = g.attitude
        if final:
            total_delta = abs((final.yaw - baseline.yaw) / 10)
        else:
            total_delta = 0

        print(f"\n--- Results ---")
        print(f"  Expected delta: ~50 deg")
        print(f"  Actual delta:   {total_delta:.1f} deg")

        # PASS if at least 70% of expected movement
        threshold = 35.0
        passed = total_delta >= threshold
        assert_true(passed, f"Yaw moved >= {threshold} deg with {mode}")

        if passed:
            print(f"\n*** PASS *** {mode} works - gimbal executed all 5 commands")
        else:
            print(f"\n*** FAIL *** {mode} failed - gimbal may have rejected commands")

        print("\nDisconnecting...")

    print("Done.")


run(main())
