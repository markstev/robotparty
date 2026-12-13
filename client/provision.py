"""Provision 2.4 GHz WiFi credentials to the ESP32 over USB serial (stored in NVS)."""

import argparse
import getpass
import glob
import json
import sys
import time

import serial


def find_serial_port() -> str | None:
    """Return the first matching macOS USB-serial device for the ESP32."""
    candidates = sorted(glob.glob("/dev/cu.usbserial-*") + glob.glob("/dev/cu.wchusbserial*"))
    return candidates[0] if candidates else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision WiFi credentials to ESP32 over serial.")
    parser.add_argument("--port", help="Serial port (auto-detected if omitted)")
    parser.add_argument("--baud", type=int, default=115200, help="Baud rate (default: 115200)")
    parser.add_argument("--timeout", type=float, default=20.0, help="Seconds to wait for WiFi connect")
    args = parser.parse_args()

    port = args.port or find_serial_port()
    if not port:
        print("Error: no /dev/cu.usbserial-* or /dev/cu.wchusbserial* port found. Pass --port.", file=sys.stderr)
        return 1

    ssid = input("2.4 GHz WiFi SSID: ").strip()
    if not ssid:
        print("Error: SSID cannot be empty.", file=sys.stderr)
        return 1
    password = getpass.getpass("WiFi Password: ")

    print(f"Connecting to {port} at {args.baud} baud...")
    with serial.Serial(port, args.baud, timeout=0.25) as ser:
        # Opening the port toggles DTR/RTS on CH340 and resets the ESP32; let it boot first.
        time.sleep(1.5)
        ser.reset_input_buffer()

        payload = json.dumps({"cmd": "wifi", "ssid": ssid, "pass": password}) + "\n"
        ser.write(payload.encode("utf-8"))
        ser.flush()

        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            raw = ser.readline()
            if not raw:
                continue
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            print(f"[esp32] {line}")
            if line.startswith("WIFI_CONNECTED "):
                print("\nSuccess! Use the IP above with led_udp.py.")
                return 0
            if line.startswith("SERIAL_ERR"):
                return 1

    print(
        "\nTimed out waiting for WIFI_CONNECTED.\n"
        "Common causes:\n"
        "  1. The SSID is 5 GHz only (ESP32 only supports 2.4 GHz WiFi).\n"
        "  2. Incorrect WiFi password or WPA3-only network.\n"
        "  3. Router AP/client isolation blocking local access.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
