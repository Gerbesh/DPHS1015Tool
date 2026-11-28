from __future__ import annotations

import argparse
from contextlib import ExitStack
import math
import time

import hid


VID, PID = 0x10D6, 0xB011


def classify(descriptor: bytes):
    has_input = b"\x81\x02" in descriptor or b"\x82\x02\x01" in descriptor
    has_output = b"\x91\x02" in descriptor
    return has_input, has_output


def main():
    parser = argparse.ArgumentParser(description="Passive DP-HS-1015 USB/HID capability probe")
    parser.add_argument("--seconds", type=float, default=30.0, help="capture duration (default: 30)")
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < 0:
        parser.error("--seconds must be finite and non-negative")

    devices = hid.enumerate(VID, PID)
    opened = []
    vendor_output = False
    vendor_input = False
    print(f"DP-HS-1015 VID={VID:04X} PID={PID:04X}: {len(devices)} HID collections")
    with ExitStack() as handles:
        for info in devices:
            page = int(info.get("usage_page") or 0)
            usage = int(info.get("usage") or 0)
            print(f"\nUsage page 0x{page:04X}, usage 0x{usage:04X}")
            try:
                device = hid.device()
                device.open_path(info["path"])
                handles.callback(device.close)
                device.set_nonblocking(1)
                descriptor = bytes(device.get_report_descriptor())
            except OSError as error:
                print(f"Unable to open collection ({type(error).__name__})")
                continue
            has_input, has_output = classify(descriptor)
            print(f"Report descriptor: {descriptor.hex(' ')}")
            print(f"Declared input: {has_input}; declared output: {has_output}")
            vendor_output |= page >= 0xFF00 and has_output
            opened.append((page, device))

        print(f"\nPassive capture for {args.seconds:g}s. Input reports are summarized by length.")
        end = time.monotonic() + args.seconds
        while opened and time.monotonic() < end:
            for page, device in opened:
                try:
                    report = device.read(64)
                except OSError:
                    continue
                if report:
                    vendor_input |= page >= 0xFF00
                    print(f"Input: usage page 0x{page:04X}, {len(report)} bytes")
            time.sleep(0.01)

    print("\nVendor input observed:", "yes" if vendor_input else "no")
    print("Vendor HID output declared:", "yes" if vendor_output else "no")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
