"""
capture_buttons.py — Capture button-press events from the gimbal.

Connects to the gimbal and monitors notification packets, filtering out
high-frequency noise (attitude, battery, heartbeat). When a payload
changes from the last-seen value for a given (cmdSet, cmd) key, prints
a byte-level diff showing what changed.

Press buttons on the gimbal and note which button you pressed.
The output can be used to map button events to protocol packet fields.

Usage:
    python experiments/capture_buttons.py --device "Osmo Mobile 3"
    python experiments/capture_buttons.py --device "Osmo Mobile 3" --duration 60
"""

import argparse
import asyncio
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from gimbal import Gimbal

FILTERED = {
    (0x04, 0x05): "Gimbal attitude push (filtered)",
    (0x05, 0x06): "Battery level push (filtered)",
    (0x04, 0x50): "Gimbal system status push (filtered)",
}

IGNORE_BYTES = {
    (0x04, 0x57): [5],
}

BUTTON_BYTE4 = {
    0x01: "idle",
    0x03: "mode button",
    0x11: "trigger press",
}

STATE_BYTE0 = {
    0x10: "trigger held",
    0x14: "trigger released",
}

LABELS = {
    (0x04, 0x57): "Stick state",
    (0x04, 0x19): "State push (periodic)",
    (0x04, 0x1c): "Trigger event (one-shot)",
    (0xEE, 0x02): "State flags",
    (0x03, 0xDA): "Sporadic unknown",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Capture button-press events from gimbal"
    )
    parser.add_argument("--device", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--duration",
        type=float,
        default=0,
        help="Listen duration in seconds (0 = run until Ctrl+C, default)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Show all packets including filtered ones (noisy, for debugging)",
    )
    return parser.parse_args()


def hex_dump(data: bytes, width: int = 16) -> str:
    lines = []
    for i in range(0, len(data), width):
        chunk = data[i : i + width]
        hex_part = " ".join(f"{b:02x}" for b in chunk)
        ascii_part = "".join(
            chr(b) if 32 <= b < 127 else "." for b in chunk
        )
        lines.append(f"    {i:4d}: {hex_part:<{width * 3}}  {ascii_part}")
    return "\n".join(lines)


def payload_diff(old: bytes, new: bytes, mask_bytes: list[int] | None = None) -> str:
    if mask_bytes is None:
        mask_bytes = []
    max_len = max(len(old), len(new))
    diffs = []
    for i in range(max_len):
        ob = old[i] if i < len(old) else None
        nb = new[i] if i < len(new) else None
        if i in mask_bytes:
            continue
        if ob != nb:
            old_str = f"{ob:02x}" if ob is not None else "--"
            new_str = f"{nb:02x}" if nb is not None else "--"
            diffs.append(f"  [{i:3d}] {old_str} -> {new_str}")
    return "\n".join(diffs)


async def main():
    args = parse_args()
    print(f"Connecting to '{args.device}'...")

    last_seen: dict[tuple, bytes] = {}
    all_payloads: dict[tuple, set[bytes]] = defaultdict(set)
    event_log: list[tuple[float, tuple, str, bytes]] = []
    start_time = time.monotonic()
    show_all = args.all

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        def on_notify(cs, cmd, payload, raw):
            key = (cs, cmd)

            if key in FILTERED and not show_all:
                return

            label = LABELS.get(key, f"cmdSet=0x{cs:02x} cmd=0x{cmd:02x}")
            payload_bytes = bytes(payload)
            all_payloads[key].add(payload_bytes)

            ts = time.monotonic() - start_time

            mask_bytes = IGNORE_BYTES.get(key, [])

            if key not in last_seen:
                print(
                    f"\n[{ts:7.2f}s] FIRST  {label}  ({len(payload_bytes)}B)"
                )
                print(hex_dump(payload_bytes))
                if key == (0x04, 0x57) and len(payload_bytes) > 4:
                    b4 = payload_bytes[4]
                    btn = BUTTON_BYTE4.get(b4, f"unknown (0x{b4:02x})")
                    print(f"           >> {btn}")
                if key == (0x04, 0x19) and len(payload_bytes) > 0:
                    b0 = payload_bytes[0]
                    state = STATE_BYTE0.get(b0, f"unknown (0x{b0:02x})")
                    print(f"           >> {state}")
            else:
                old = last_seen[key]
                masked_set = set(mask_bytes)
                old_masked = bytes(
                    0 if i in masked_set else (old[i] if i < len(old) else 0)
                    for i in range(max(len(old), len(payload_bytes)))
                )
                new_masked = bytes(
                    0 if i in masked_set else (payload_bytes[i] if i < len(payload_bytes) else 0)
                    for i in range(max(len(old), len(payload_bytes)))
                )
                if old_masked != new_masked:
                    diff = payload_diff(old, payload_bytes, mask_bytes)
                    print(
                        f"\n[{ts:7.2f}s] CHANGE {label}  ({len(payload_bytes)}B)"
                    )
                    print(diff)
                    if key == (0x04, 0x57) and len(payload_bytes) > 4:
                        b4 = payload_bytes[4]
                        btn = BUTTON_BYTE4.get(b4, f"unknown (0x{b4:02x})")
                        print(f"           >> {btn}")
                    if key == (0x04, 0x19) and len(payload_bytes) > 0:
                        b0 = payload_bytes[0]
                        state = STATE_BYTE0.get(b0, f"unknown (0x{b0:02x})")
                        print(f"           >> {state}")

            if key in last_seen or key not in FILTERED:
                event_log.append((ts, key, label, payload_bytes))

            last_seen[key] = payload_bytes

        g.subscribe_notifications(on_notify)

        if args.duration > 0:
            print(f"\nListening for {args.duration:.0f}s — press buttons on the gimbal...\n")
            await asyncio.sleep(args.duration)
        else:
            print("\nListening until Ctrl+C — press buttons on the gimbal...\n")
            try:
                while True:
                    await asyncio.sleep(1)
            except KeyboardInterrupt:
                print("\n\n[stopped]")

        g.unsubscribe_notifications(on_notify)

    print("\n" + "=" * 60)
    print("SUMMARY: Unique payloads per packet type")
    print("=" * 60)

    for key in sorted(all_payloads):
        label = LABELS.get(key, f"cmdSet=0x{key[0]:02x} cmd=0x{key[1]:02x}")
        payloads = all_payloads[key]
        print(f"\n  {label}  ({len(payloads)} unique payload(s))")
        for i, p in enumerate(sorted(payloads)):
            print(f"    #{i + 1}: {p.hex(' ')}")
            if len(p) <= 16:
                print(f"         {hex_dump(p)}")
            else:
                print(f"{hex_dump(p)}")

    print("\nDone.")


asyncio.run(main())