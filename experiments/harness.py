"""Shared CLI parsing and assertion helpers for experiment scripts."""

import argparse
import asyncio
import sys
from typing import Callable, Coroutine

# Add project root to path so `gimbal` and `duml` are importable
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent))

from gimbal import Gimbal


def parse_args(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--device",
        required=True,
        help='BLE device name or MAC address, e.g. "Osmo Mobile 3"',
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="BLE connection timeout in seconds (default: 30)",
    )
    return parser.parse_args()


def run(coro: Coroutine):
    """Entry point: run an async coroutine and exit with appropriate code."""
    try:
        asyncio.run(coro)
    except KeyboardInterrupt:
        print("\n[interrupted]")
        sys.exit(1)


def assert_true(condition: bool, label: str):
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}")


def assert_within(actual: float, expected: float, tolerance: float, label: str):
    diff = abs(actual - expected)
    ok = diff <= tolerance
    tag = "PASS" if ok else "FAIL"
    print(f"  {tag}  {label}  (got {actual:.2f}, expected {expected:.2f} ±{tolerance})")


async def wait_for_notification(
    gimbal: Gimbal,
    cmd_set: int,
    cmd: int,
    timeout: float = 5.0,
) -> bytes:
    """Wait for a specific (cmd_set, cmd) push and return its payload."""
    event = asyncio.Event()
    result: list[bytes] = []

    def cb(cs, c, payload, raw):
        if cs == cmd_set and c == cmd and not event.is_set():
            result.append(bytes(payload))
            event.set()

    gimbal.subscribe_notifications(cb)
    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
    finally:
        gimbal.unsubscribe_notifications(cb)

    return result[0]
