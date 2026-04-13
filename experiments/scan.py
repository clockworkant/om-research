"""
scan.py — Scan for nearby BLE devices and print their name and address.

Usage:
    python experiments/scan.py
    python experiments/scan.py --duration 10
    python experiments/scan.py --filter osmo
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from bleak import BleakScanner


def parse_args():
    parser = argparse.ArgumentParser(description="Scan for nearby BLE devices")
    parser.add_argument("--duration", type=float, default=5.0, help="Scan duration in seconds (default: 5)")
    parser.add_argument("--filter", type=str, default=None, help="Case-insensitive name filter, e.g. 'osmo'")
    return parser.parse_args()


async def main():
    args = parse_args()
    print(f"Scanning for {args.duration:.0f}s...")

    devices = await BleakScanner.discover(timeout=args.duration)

    if args.filter:
        devices = [d for d in devices if d.name and args.filter.lower() in d.name.lower()]

    if not devices:
        print("No devices found.")
        return

    print(f"\nFound {len(devices)} device(s):\n")
    print(f"  {'Name':<35} {'Address (use this with --device)'}")
    print(f"  {'-'*35} {'-'*40}")
    for d in sorted(devices, key=lambda d: d.name or ""):
        name = d.name or "(no name)"
        print(f"  {name:<35} {d.address}")


asyncio.run(main())
