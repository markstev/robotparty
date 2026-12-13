"""Bidirectional UDP test client to control the ESP32 LED blink frequency and measure RTT."""

import argparse
import json
import socket
import sys
import time


def send_and_recv(
    sock: socket.socket,
    addr: tuple[str, int],
    seq: int,
    hz: float | None,
) -> tuple[dict, float]:
    """Send a JSON command over UDP and return (decoded_reply, rtt_ms)."""
    payload: dict[str, int | float] = {"seq": seq}
    if hz is not None:
        payload["hz"] = hz

    raw = json.dumps(payload).encode("utf-8")
    t0 = time.perf_counter()
    sock.sendto(raw, addr)
    data, _ = sock.recvfrom(1024)
    rtt_ms = (time.perf_counter() - t0) * 1000.0
    return json.loads(data.decode("utf-8")), rtt_ms


def main() -> int:
    parser = argparse.ArgumentParser(description="Control ESP32 LED blink frequency over bidirectional UDP.")
    parser.add_argument("host", help="ESP32 IP address (printed by provision.py)")
    parser.add_argument("hz", nargs="?", type=float, help="Target blink Hz (0=off, -1=solid on); omit for interactive mode")
    parser.add_argument("--port", type=int, default=4210, help="ESP32 UDP port (default: 4210)")
    parser.add_argument("--timeout", type=float, default=1.0, help="Reply timeout in seconds (default: 1.0)")
    args = parser.parse_args()

    host = args.host
    port = args.port
    if ":" in host:
        h, port_str = host.rsplit(":", 1)
        if port_str.isdigit():
            host = h
            port = int(port_str)

    addr = (host, port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(args.timeout)

    seq = 1
    try:
        if args.hz is not None:
            reply, rtt_ms = send_and_recv(sock, addr, seq, args.hz)
            print(f"reply={json.dumps(reply)} rtt={rtt_ms:.2f} ms")
            return 0

        print(f"Interactive UDP control -> {host}:{port}")
        print("Enter Hz (0.2..30, 0=off, -1=solid on), 'p' to ping, or 'q' to quit.")
        while True:
            try:
                user_in = input("hz (0=off, -1=on, p=ping, q=quit)> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not user_in:
                continue
            if user_in.lower() in {"q", "quit", "exit"}:
                break

            hz: float | None
            if user_in.lower() == "p":
                hz = None
            else:
                try:
                    hz = float(user_in)
                except ValueError:
                    print("Invalid number; enter a float (e.g. 5, 0, -1), 'p', or 'q'.")
                    continue

            try:
                reply, rtt_ms = send_and_recv(sock, addr, seq, hz)
                print(f"reply={json.dumps(reply)} rtt={rtt_ms:.2f} ms")
            except TimeoutError:
                print(f"timeout after {args.timeout:.1f}s waiting for reply (seq={seq})")
            seq += 1
    except TimeoutError:
        print(f"Error: timed out waiting for UDP reply from {host}:{port}", file=sys.stderr)
        return 1
    finally:
        sock.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
