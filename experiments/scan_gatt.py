"""
scan_gatt.py — Full GATT service/characteristic scan for the gimbal.

Scans all BLE services to check if the gimbal exposes a HID service
(UUID 0x1812) or other services besides the DJI FFF0 service.

Usage:
    python experiments/scan_gatt.py --device "Osmo Mobile 3"
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from bleak import BleakClient

KNOWN_SERVICES = {
    "0000fff0-0000-1000-8000-00805f9b34fb": "DJI Vendor Service",
    "00001812-0000-1000-8000-00805f9b34fb": "HID Service (BLE HID)",
    "0000181a-0000-1000-8000-00805f9b34fb": "HID over GATT",
    "00001800-0000-1000-8000-00805f9b34fb": "Generic Access",
    "00001801-0000-1000-8000-00805f9b34fb": "Generic Attribute",
    "0000180a-0000-1000-8000-00805f9b34fb": "Device Information",
    "0000180f-0000-1000-8000-00805f9b34fb": "Battery Service",
    "00001803-0000-1000-8000-00805f9b34fb": "Link Loss",
    "00001819-0000-1000-8000-00805f9b34fb": "Location and Navigation",
    "00001818-0000-1000-8000-00805f9b34fb": "Internet Support",
}

KNOWN_CHARS = {
    "0000fff4-0000-1000-8000-00805f9b34fb": "DJI Notify",
    "0000fff5-0000-1000-8000-00805f9b34fb": "DJI Write",
    "00002a4d-0000-1000-8000-00805f9b34fb": "HID Report",
    "00002a4e-0000-1000-8000-00805f9b34fb": "HID Protocol Mode",
    "00002a4a-0000-1000-8000-00805f9b34fb": "HID Information",
    "00002a4c-0000-1000-8000-00805f9b34fb": "HID Control Point",
    "00002a4b-0000-1000-8000-00805f9b34fb": "Report Map (HID descriptor)",
    "00002a19-0000-1000-8000-00805f9b34fb": "Battery Level",
    "00002a29-0000-1000-8000-00805f9b34fb": "Manufacturer Name",
    "00002a24-0000-1000-8000-00805f9b34fb": "Model Number",
    "00002a25-0000-1000-8000-00805f9b34fb": "Serial Number",
    "00002a26-0000-1000-8000-00805f9b34fb": "Firmware Revision",
    "00002a27-0000-1000-8000-00805f9b34fb": "Hardware Revision",
}


def parse_args():
    parser = argparse.ArgumentParser(description="Full GATT scan of gimbal BLE services")
    parser.add_argument("--device", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    return parser.parse_args()


async def main():
    args = parse_args()
    print(f"Connecting to '{args.device}'...")

    async with BleakClient(args.device, timeout=args.timeout) as client:
        print(f"Connected. MTU: {client.mtu_size}\n")
        print("=" * 70)
        print("GATT Services & Characteristics")
        print("=" * 70)

        hid_found = False

        for service in client.services:
            svc_uuid = str(service.uuid).lower()
            svc_name = KNOWN_SERVICES.get(svc_uuid, service.description or "")
            print(f"\n  Service: {svc_uuid}")
            if svc_name:
                print(f"           {svc_name}")

            if svc_uuid == "00001812-0000-1000-8000-00805f9b34fb":
                hid_found = True
                print("           *** HID SERVICE FOUND - zoom/record may use HID ***")

            for char in service.characteristics:
                char_uuid = str(char.uuid).lower()
                props = ", ".join(char.properties)
                char_name = KNOWN_CHARS.get(char_uuid, "")
                label = f"  —  {char_name}" if char_name else ""
                print(f"    {char_uuid}  [{props}]{label}")

                if "notify" in char.properties:
                    print(f"      → Subscribable (notify)")
                if "read" in char.properties:
                    try:
                        val = await client.read_gatt_char(char.uuid)
                        max_show = 64
                        if len(val) <= max_show:
                            print(f"      Value: {val.hex(' ')}")
                        else:
                            print(f"      Value ({len(val)}B): {val[:32].hex(' ')}...")
                    except Exception as e:
                        print(f"      Read error: {e}")

        print("\n" + "=" * 70)
        if hid_found:
            print("RESULT: HID service (0x1812) found on the gimbal!")
            print("Zoom/record buttons likely use BLE HID, not DUML cmd=0x57.")
            print("The Mimo app probably uses Android's HID event system to receive")
            print("camera shutter (record) and volume key (zoom) presses.")
        else:
            print("RESULT: No HID service found.")
            print("Zoom/record buttons MUST be in DUML cmd=0x57 if they use BLE at all.")
            print("Try running test_button_enable.py with --enable-stick to activate reporting.")
        print("=" * 70)

    print("\nDone.")


asyncio.run(main())