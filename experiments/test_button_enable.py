"""
test_button_enable.py — Enable stick control (cmd=0x58), then capture button events.

Hypothesis: The gimbal may require an explicit "stick control enable" command
(cmd=0x58, SET) before it includes zoom/record button data in cmd=0x57 pushes.

This script:
1. Scans all GATT services/characteristics for a HID service (0x1812)
2. Sends cmd=0x58 with enable=1 payload to subscribe to stick state
3. Monitors cmd=0x57 for button events including zoom +/- and record

Usage:
    python experiments/test_button_enable.py --device "Osmo Mobile 3"
    python experiments/test_button_enable.py --device "Osmo Mobile 3" --duration 30
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from bleak import BleakClient

from gimbal import Gimbal

STICK_CONTROL_ENABLE_PAYLOADS = [
    (b"\x01", "enable=1 (single byte)"),
    (b"\x01\x01", "enable=1, param=1 (two bytes)"),
    (b"\x01\x00\x00\x00", "enable=1 + 3 zero padding"),
    (b"\x01\x04\x00\x00\x00", "enable=1, subcmd=4 + 3 bytes"),
]

BUTTON_BYTE4 = {
    0x00: "no buttons / stick idle",
    0x01: "stick active, no buttons",
    0x02: "function/M button",
    0x03: "idle + mode button",
    0x04: "zoom wide (-)",
    0x05: "stick + zoom wide",
    0x08: "zoom telephoto (+)",
    0x09: "stick + zoom telephoto",
    0x10: "trigger",
    0x11: "trigger press",
    0x12: "trigger + function",
    0x14: "trigger + zoom wide",
    0x18: "trigger + zoom telephoto",
}

FFF4 = "0000fff4-0000-1000-8000-00805f9b34fb"
FFF5 = "0000fff5-0000-1000-8000-00805f9b34fb"

HID_SERVICE = "00001812-0000-1000-8000-00805f9b34fb"
HID_OVER_GATT = "0000181a-0000-1000-8000-00805f9b34fb"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Enable stick control and capture button events"
    )
    parser.add_argument("--device", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--duration", type=float, default=30.0, help="Listen duration (default: 30s)")
    parser.add_argument("--no-enable", action="store_true", help="Skip sending cmd=0x58 (just listen)")
    parser.add_argument("--scan-gatt", action="store_true", help="Scan all GATT services before connecting")
    return parser.parse_args()


async def scan_gatt(address: str):
    print("\n=== GATT Service Scan ===")
    async with BleakClient(address) as client:
        for service in client.services:
            svc_uuid = str(service.uuid)
            svc_name = service.description or ""
            print(f"\n  Service: {svc_uuid}  {svc_name}")
            for char in service.characteristics:
                props = ", ".join(char.properties)
                print(f"    Char: {char.uuid}  [{props}]")
                if "read" in char.properties:
                    try:
                        val = await client.read_gatt_char(char.uuid)
                        print(f"      Value: {val.hex(' ')}")
                    except Exception as e:
                        print(f"      Read failed: {e}")

    print("\n=== End GATT Scan ===\n")


async def send_stick_enable(g: Gimbal, payload: bytes, label: str):
    packet = g._build_duml_packet(0x04, 0x58, payload)
    print(f"  Sending cmd=0x58 with {label}: {payload.hex(' ')}")
    print(f"  Full packet: {packet.hex(' ')}")
    await g._write(packet)
    await asyncio.sleep(1.0)


async def main():
    args = parse_args()

    if args.scan_gatt:
        await scan_gatt(args.device)
        return

    print(f"Connecting to '{args.device}'...")

    start_time = time.monotonic()
    last_stick_payload: dict[tuple, bytes] = {}
    all_unique: dict[tuple, set[bytes]] = {}
    button_events: list[tuple[float, str, bytes]] = []

    async with Gimbal(args.device, timeout=args.timeout) as g:
        await g.start_heartbeat_loop(interval=1.0)

        if not args.no_enable:
            print("\n--- Sending stick control enable (cmd=0x58) ---")
            for payload, label in STICK_CONTROL_ENABLE_PAYLOADS:
                await send_stick_enable(g, payload, label)

            print("\n--- Sending cmd=0x1e subscribe (cmdSet=0x04, subscribe to pushes) ---")
            sub_payloads = [
                (b"\x01\x00", "subscribe type=1"),
                (b"\x01\x02", "subscribe type=2"),
                (b"\x01\x04", "subscribe type=4"),
                (b"\x01\x57", "subscribe cmd=0x57"),
            ]
            for payload, label in sub_payloads:
                packet = g._build_duml_packet(0x04, 0x1e, payload)
                print(f"  Sending cmd=0x1e {label}: {payload.hex(' ')}")
                await g._write(packet)
                await asyncio.sleep(0.5)

        def on_notify(cs, cmd, payload, raw):
            key = (cs, cmd)
            payload_bytes = bytes(payload)
            ts = time.monotonic() - start_time

            if key not in all_unique:
                all_unique[key] = set()
            all_unique[key].add(payload_bytes)

            if key == (0x04, 0x57) and len(payload_bytes) >= 5:
                b4 = payload_bytes[4]
                b0_1 = int.from_bytes(payload_bytes[0:2], "little", signed=True)
                b2_3 = int.from_bytes(payload_bytes[2:4], "little", signed=True)
                b5 = payload_bytes[5] if len(payload_bytes) > 5 else 0
                btn_label = BUTTON_BYTE4.get(b4, f"unknown(0x{b4:02x})")
                changed = last_stick_payload.get(key) != payload_bytes
                if changed:
                    print(
                        f"[{ts:7.2f}s] STICK  hx={b0_1:+5d} vx={b2_3:+5d} "
                        f"btn=0x{b4:02x}({btn_label}) flags=0x{b5:02x}  "
                        f"raw={payload_bytes.hex(' ')}"
                    )
                    last_stick_payload[key] = payload_bytes

                    if b4 != 0x01:
                        button_events.append((ts, btn_label, payload_bytes))

            elif key == (0x04, 0x58):
                print(f"[{ts:7.2f}s] STICK CONTROL ENABLE RESPONSE: {payload_bytes.hex(' ')}")

            elif cs == 0x04 and cmd in (0x19, 0x1c, 0x50, 0x54):
                if last_stick_payload.get(key) != payload_bytes:
                    print(f"[{ts:7.2f}s] cmdSet=0x{cs:02x} cmd=0x{cmd:02x}  {payload_bytes.hex(' ')}")
                    last_stick_payload[key] = payload_bytes

            elif cs == 0x03 and cmd == 0xDA:
                print(f"[{ts:7.2f}s] UNKNOWN cs=0x03 cmd=0xDA  {payload_bytes.hex(' ')}")

            elif key not in ((0x04, 0x05), (0x05, 0x06)):
                if last_stick_payload.get(key) != payload_bytes:
                    print(f"[{ts:7.2f}s] cmdSet=0x{cs:02x} cmd=0x{cmd:02x}  {payload_bytes.hex(' ')}")
                    last_stick_payload[key] = payload_bytes

        g.subscribe_notifications(on_notify)

        print(f"\nListening for {args.duration:.0f}s — press ALL buttons (trigger, M, zoom +/-, record)")
        print("Watch for btn=0x02 (function), btn=0x04 (zoom wide), btn=0x08 (zoom telephoto)")
        print()

        await asyncio.sleep(args.duration)

        g.unsubscribe_notifications(on_notify)

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)

    print(f"\n--- Unique cmd=0x57 payloads (button byte4 values) ---")
    stick_key = (0x04, 0x57)
    if stick_key in all_unique:
        payloads = sorted(all_unique[stick_key])
        byte4_vals = sorted(set(p[4] for p in payloads if len(p) > 4))
        print(f"  Total unique payloads: {len(payloads)}")
        print(f"  Unique byte4 values: {', '.join(f'0x{b:02x}' for b in byte4_vals)}")
        for b in byte4_vals:
            label = BUTTON_BYTE4.get(b, f"unknown(0x{b:02x})")
            matching = [p for p in payloads if len(p) > 4 and p[4] == b]
            print(f"    0x{b:02x} = {label}  ({len(matching)} payload(s))")
            for p in matching[:3]:
                print(f"        {p.hex(' ')}")

    if button_events:
        print(f"\n--- Button events captured ({len(button_events)}) ---")
        for ts, label, p in button_events:
            print(f"  [{ts:7.2f}s] {label}  raw={p.hex(' ')}")
    else:
        print(f"\n--- No button events found (byte4 was always 0x01 or unchanged) ---")
        print("  This may mean:")
        print("  1. Stick control enable (cmd=0x58) did not activate button reporting")
        print("  2. Zoom/record buttons use a different BLE characteristic (HID?)")
        print("  3. The payload format for cmd=0x58 needs adjustment")

    print(f"\n--- All unique packet types ---")
    for key in sorted(all_unique):
        cs, cmd = key
        n = len(all_unique[key])
        print(f"  cmdSet=0x{cs:02x} cmd=0x{cmd:02x}  ({n} unique payload(s))")

    print("\nDone.")


asyncio.run(main())