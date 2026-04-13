"""
test_mode_switch.py — Investigates cmd=0x4C mode switching (Follow → Lock mode).

Usage:
    python experiments/test_mode_switch.py --device "Osmo Mobile 3"
    python experiments/test_mode_switch.py --device "Osmo Mobile 3" --range 2  # try 2-byte payloads

The script tries different cmd=0x4C payloads and measures yaw_body spread while
the user physically pans the handle. In Follow mode the spread is ~0; in Lock
mode the yaw_body swings with the handle.

Results are saved to experiments/mode_switch_results.txt.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from gimbal import Attitude, Gimbal

RESULTS_FILE = Path(__file__).parent / "mode_switch_results.txt"


def parse_args():
    parser = argparse.ArgumentParser(description="Investigate cmd=0x4C Lock mode payloads")
    parser.add_argument("--device", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--range",
        type=int,
        choices=[1, 2],
        default=1,
        help="Payload byte width to test (1=0x00-0x0F, 2=2-byte combinations)",
    )
    parser.add_argument(
        "--candidates",
        type=str,
        default=None,
        help='Comma-separated hex payloads to test, e.g. "0002,0100,0200"',
    )
    return parser.parse_args()


def generate_candidates(byte_range: int) -> list[bytes]:
    if byte_range == 1:
        return [bytes([i]) for i in range(0x10)]
    else:
        # 2-byte: first byte 0x00-0x05, second byte 0x00-0x05 (36 combos)
        return [bytes([a, b]) for a in range(6) for b in range(6)]


async def measure_yaw_body_spread(gimbal: Gimbal, duration: float = 4.0) -> float:
    """Collect attitude for `duration` seconds and return yaw_body spread."""
    samples: list[int] = []

    def cb(att: Attitude):
        samples.append(att.yaw_body)

    gimbal.subscribe_attitude(cb)
    await asyncio.sleep(duration)
    gimbal.unsubscribe_attitude(cb)

    if len(samples) < 2:
        return 0.0
    return (max(samples) - min(samples)) / 10  # degrees


async def send_mode_switch(gimbal: Gimbal, payload: bytes):
    pkt = gimbal._build_duml_packet(0x04, 0x4C, payload)
    await gimbal._write(pkt)


async def main():
    args = parse_args()

    if args.candidates:
        candidates = [bytes.fromhex(c.strip()) for c in args.candidates.split(",")]
    else:
        candidates = generate_candidates(args.range)

    print(f"Connecting to '{args.device}'...")
    print(f"Testing {len(candidates)} cmd=0x4C payload(s)")
    print(f"Results will be saved to {RESULTS_FILE}\n")

    results = []

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)
        print("Waiting for initial attitude...")
        await g.wait_for_attitude(timeout=5.0)

        print("Baseline yaw_body spread (no mode switch, 3s):")
        print("  >>> Slowly pan the handle left and right <<<")
        baseline_spread = await measure_yaw_body_spread(g, duration=3.0)
        print(f"  Baseline spread: {baseline_spread:.1f}°\n")
        results.append(("baseline (no cmd)", b"", baseline_spread))

        for i, payload in enumerate(candidates):
            hex_str = payload.hex(" ")
            print(f"[{i+1}/{len(candidates)}] cmd=0x4C payload=[{hex_str}]")
            await send_mode_switch(g, payload)
            await asyncio.sleep(0.3)

            print("  >>> Pan the handle left and right for 4s <<<")
            spread = await measure_yaw_body_spread(g, duration=4.0)
            tag = "*** LOCK? ***" if spread > baseline_spread * 2 and spread > 5 else ""
            print(f"  yaw_body spread: {spread:.1f}°  {tag}\n")
            results.append((f"cmd=0x4C [{hex_str}]", payload, spread))

        # Return to follow mode attempt
        print("Sending 0x00 to attempt Follow mode restore...")
        await send_mode_switch(g, bytes([0x00]))

    # Write results file
    with open(RESULTS_FILE, "w") as f:
        f.write("cmd=0x4C mode switch experiment results\n")
        f.write("=" * 50 + "\n\n")
        f.write(f"Device: {args.device}\n\n")
        f.write(f"{'Label':<35} {'Payload':<20} {'yaw_body spread (deg)':>22}\n")
        f.write("-" * 80 + "\n")
        for label, payload, spread in results:
            f.write(f"{label:<35} {payload.hex(' '):<20} {spread:>22.1f}\n")

        top = sorted(results[1:], key=lambda x: x[2], reverse=True)[:5]
        f.write("\nTop candidates by yaw_body spread:\n")
        for label, payload, spread in top:
            f.write(f"  {label}  spread={spread:.1f}°\n")

    print(f"\nResults saved to {RESULTS_FILE}")
    print("\nTop candidates:")
    for label, payload, spread in sorted(results[1:], key=lambda x: x[2], reverse=True)[:5]:
        print(f"  {label}  spread={spread:.1f}°")


asyncio.run(main())
