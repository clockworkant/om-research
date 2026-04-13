#!/usr/bin/env python3
"""
Convert BTSnoop HCI capture files to JSON using tshark.

Outputs two files per capture:
1. {basename}_full.json   - All frames with available fields
2. {basename}_ble.json    - BLE ATT frames only with parsed values

Usage:
    python btsnoop_to_json.py captures/*.log
    python btsnoop_to_json.py captures/custom_a_b.log -o output/
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def run_tshark(capture_file: Path, display_filter: str = None, fields: list[str] = None) -> list[dict]:
    """Run tshark and return parsed JSON output."""
    cmd = ["tshark", "-r", str(capture_file), "-T", "json"]

    if display_filter:
        cmd.extend(["-Y", display_filter])

    if fields:
        cmd.append("-e")
        cmd.extend(["-e".join(fields)])

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"tshark error: {result.stderr}", file=sys.stderr)
        return []

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}", file=sys.stderr)
        return []


def extract_ble_frames(capture_file: Path) -> list[dict]:
    """Extract BLE ATT frames with specific fields for easier analysis."""
    cmd = [
        "tshark", "-r", str(capture_file),
        "-Y", "btatt",
        "-T", "fields",
        "-e", "frame.number",
        "-e", "frame.time_relative",
        "-e", "frame.time_epoch",
        "-e", "btatt.opcode",
        "-e", "btatt.handle",
        "-e", "btatt.value",
        "-e", "btatt.uuid16",
        "-e", "btatt.uuid128",
        "-e", "btatt.characteristic_uuid16",
        "-e", "btatt.characteristic_uuid128",
        "-E", "header=y",
        "-E", "separator=\t",
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"tshark error: {result.stderr}", file=sys.stderr)
        return []

    lines = result.stdout.strip().split("\n")
    if not lines:
        return []

    headers = lines[0].split("\t")
    frames = []

    for line in lines[1:]:
        if not line.strip():
            continue
        values = line.split("\t")
        frame = {}
        for i, header in enumerate(headers):
            key = header.replace(".", "_")
            val = values[i] if i < len(values) else ""
            # Convert numeric fields
            if key in ("frame_number",):
                frame[key] = int(val) if val else None
            elif key in ("frame_time_relative", "frame_time_epoch"):
                frame[key] = float(val) if val else None
            else:
                frame[key] = val if val else None
        frames.append(frame)

    return frames


def parse_duml_packet(hex_value: str) -> dict | None:
    """Parse a DUML packet from hex string, returning structured data."""
    if not hex_value or not hex_value.startswith("55"):
        return None

    try:
        data = bytes.fromhex(hex_value)
    except ValueError:
        return None

    if len(data) < 13:  # Minimum DUML packet: 4 header + 7 body + 2 CRC
        return None

    length = data[1] | ((data[2] & 0x03) << 8)
    version = (data[2] >> 2) & 0x3F
    crc8 = data[3]

    src = data[4]
    dst = data[5]
    seq = data[6] | (data[7] << 8)
    attrib = data[8]
    cmd_set = data[9]
    cmd = data[10]

    payload = data[11:-2] if len(data) > 13 else b""
    crc16 = data[-2] | (data[-1] << 8)

    return {
        "raw_hex": hex_value,
        "length": length,
        "version": version,
        "crc8": crc8,
        "src": f"0x{src:02x}",
        "dst": f"0x{dst:02x}",
        "seq": seq,
        "attrib": f"0x{attrib:02x}",
        "cmd_set": f"0x{cmd_set:02x}",
        "cmd": f"0x{cmd:02x}",
        "cmd_set_dec": cmd_set,
        "cmd_dec": cmd,
        "payload_hex": payload.hex() if payload else "",
        "payload_len": len(payload),
        "crc16": crc16,
    }


def enrich_ble_frames(frames: list[dict]) -> list[dict]:
    """Add parsed DUML data to BLE frames that contain DUML packets."""
    for frame in frames:
        if frame.get("btatt_value"):
            parsed = parse_duml_packet(frame["btatt_value"])
            if parsed:
                frame["duml"] = parsed
    return frames


ATT_OPCODES = {
    0x01: "Error Response",
    0x02: "Exchange MTU Request",
    0x03: "Exchange MTU Response",
    0x04: "Find Information Request",
    0x05: "Find Information Response",
    0x06: "Find By Type Value Request",
    0x07: "Find By Type Value Response",
    0x08: "Read By Type Request",
    0x09: "Read By Type Response",
    0x0a: "Read Request",
    0x0b: "Read Response",
    0x0c: "Read Blob Request",
    0x0d: "Read Blob Response",
    0x0e: "Read Multiple Request",
    0x0f: "Read Multiple Response",
    0x10: "Read By Group Type Request",
    0x11: "Read By Group Type Response",
    0x12: "Write Request",
    0x13: "Write Response",
    0x16: "Prepare Write Request",
    0x17: "Prepare Write Response",
    0x18: "Execute Write Request",
    0x19: "Execute Write Response",
    0x1b: "Handle Value Notification",
    0x1d: "Handle Value Indication",
    0x1e: "Handle Value Confirmation",
    0x52: "Write Command",
    0xd2: "Signed Write Command",
}


def add_opcode_names(frames: list[dict]) -> list[dict]:
    """Add human-readable ATT opcode names."""
    for frame in frames:
        opcode_str = frame.get("btatt_opcode")
        if opcode_str:
            try:
                opcode = int(opcode_str, 16)
                frame["btatt_opcode_name"] = ATT_OPCODES.get(opcode, f"Unknown (0x{opcode:02x})")
            except ValueError:
                pass
    return frames


def convert_capture(capture_file: Path, output_dir: Path) -> tuple[Path, Path]:
    """Convert a single capture file, returning paths to output files."""
    basename = capture_file.stem

    # Full JSON export with all tshark fields
    full_output = output_dir / f"{basename}_full.json"
    print(f"Extracting full frames from {capture_file.name}...")
    full_frames = run_tshark(capture_file)

    with open(full_output, "w") as f:
        json.dump(full_frames, f, indent=2)
    print(f"  -> {full_output} ({len(full_frames)} frames)")

    # BLE-specific export with parsed DUML
    ble_output = output_dir / f"{basename}_ble.json"
    print(f"Extracting BLE ATT frames...")
    ble_frames = extract_ble_frames(capture_file)
    ble_frames = add_opcode_names(ble_frames)
    ble_frames = enrich_ble_frames(ble_frames)

    with open(ble_output, "w") as f:
        json.dump(ble_frames, f, indent=2)
    print(f"  -> {ble_output} ({len(ble_frames)} BLE frames)")

    return full_output, ble_output


def main():
    parser = argparse.ArgumentParser(
        description="Convert BTSnoop HCI captures to JSON for analysis"
    )
    parser.add_argument(
        "captures",
        nargs="+",
        type=Path,
        help="BTSnoop capture files (.log)"
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=None,
        help="Output directory (default: same as capture)"
    )

    args = parser.parse_args()

    for capture in args.captures:
        if not capture.exists():
            print(f"Warning: {capture} not found, skipping", file=sys.stderr)
            continue

        output_dir = args.output if args.output else capture.parent
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            convert_capture(capture, output_dir)
        except Exception as e:
            print(f"Error processing {capture}: {e}", file=sys.stderr)

    print("\nDone. Use jq or Python to query the JSON files:")
    print('  jq \'.[] | select(.duml.cmd == "0x25")\' captures/*_ble.json')
    print('  jq \'.[] | select(.btatt_opcode == "0x52")\' captures/*_ble.json  # Write commands')


if __name__ == "__main__":
    main()
