"""
test_notifications.py — Logs all incoming DUML push types for 30s.

Usage:
    python experiments/test_notifications.py --device "Osmo Mobile 3"
    python experiments/test_notifications.py --device "Osmo Mobile 3" --duration 60

Prints a hex dump of the first example of each unique (cmdSet, cmd) pair
and flags the known-unknown packets (cs=0xEE cmd=0x02, cs=0x03 cmd=0xDA).
"""

import argparse
import asyncio
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from gimbal import Gimbal

KNOWN_PACKETS = {
    (0x04, 0x05): "Gimbal attitude push (~1Hz)",
    (0x04, 0x50): "Gimbal system status push",
    (0x04, 0x57): "Handheld stick state push",
    (0x05, 0x06): "Battery level push",
}

UNKNOWN_OF_INTEREST = {
    (0xEE, 0x02): "Unknown — state machine? (A→B flag in byte[6])",
    (0x03, 0xDA): "Unknown — stick/button event candidate",
}


def parse_args():
    parser = argparse.ArgumentParser(description="Log all notification types from gimbal")
    parser.add_argument("--device", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--duration", type=float, default=30.0, help="Listen duration in seconds (default: 30)")
    return parser.parse_args()


def hex_dump(data: bytes, width: int = 8) -> str:
    lines = []
    for i in range(0, len(data), width):
        chunk = data[i:i + width]
        hex_part = " ".join(f"{b:02x}" for b in chunk)
        lines.append(f"    {i:3d}: {hex_part}")
    return "\n".join(lines)


async def main():
    args = parse_args()
    print(f"Connecting to '{args.device}'...")

    # first_example[key] = payload bytes
    first_example: dict[tuple, bytes] = {}
    counts: dict[tuple, int] = defaultdict(int)

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        def on_notify(cs, cmd, payload, raw):
            key = (cs, cmd)
            counts[key] += 1
            if key not in first_example:
                first_example[key] = bytes(payload)

        g.subscribe_notifications(on_notify)

        print(f"Listening for {args.duration:.0f}s — trigger A→B, press buttons, etc.\n")
        await asyncio.sleep(args.duration)

        g.unsubscribe_notifications(on_notify)

    print("\n" + "=" * 60)
    print(f"Received {sum(counts.values())} packets across {len(counts)} unique types\n")

    # Sort by count descending
    for (cs, cmd), count in sorted(counts.items(), key=lambda x: -x[1]):
        key = (cs, cmd)
        label = KNOWN_PACKETS.get(key, UNKNOWN_OF_INTEREST.get(key, "Unknown"))
        flag = " <-- UNKNOWN OF INTEREST" if key in UNKNOWN_OF_INTEREST else ""
        print(f"  cmdSet=0x{cs:02x} cmd=0x{cmd:02x}  count={count:4d}  {label}{flag}")
        payload = first_example[key]
        print(f"  First payload ({len(payload)} bytes):")
        print(hex_dump(payload))
        print()

    # Assertions
    print("--- Assertions ---")
    known_received = [k for k in KNOWN_PACKETS if k in counts]
    for k in KNOWN_PACKETS:
        present = k in counts
        label = KNOWN_PACKETS[k]
        tag = "PASS" if present else "FAIL"
        print(f"  {tag}  {label}  (cs=0x{k[0]:02x} cmd=0x{k[1]:02x})")

    for k in UNKNOWN_OF_INTEREST:
        present = k in counts
        tag = "INFO" if present else "    "
        label = UNKNOWN_OF_INTEREST[k]
        status = "observed" if present else "not seen"
        print(f"  {tag}  {label}  (cs=0x{k[0]:02x} cmd=0x{k[1]:02x}) — {status}")

    print("\nDone.")


asyncio.run(main())
