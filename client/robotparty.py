"""Reusable Python client library for RobotParty arena state, camera feeds, and ESP32 LED control."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import socket
import threading
import time
from typing import Any, Callable, Iterator
import urllib.request


@dataclass(frozen=True)
class BotState:
    """Normalized [0, 1] board pose and optional pixel location of a tracked robot tag."""

    id: int
    x: float
    y: float
    theta: float
    conf: float = 1.0
    px: float | None = None
    py: float | None = None

    def distance_to(self, tx: float, ty: float) -> float:
        """Euclidean distance in normalized board units to (tx, ty)."""
        return math.hypot(self.x - tx, self.y - ty)


@dataclass(frozen=True)
class BoardState:
    """Latest board state published by the Arena Server."""

    frame: int
    t: float
    calibrated: bool
    live: bool
    match: dict[str, Any] = field(default_factory=dict)
    bots: dict[int, BotState] = field(default_factory=dict)
    objects: list[dict[str, Any]] = field(default_factory=list)
    zones: list[dict[str, Any]] = field(default_factory=list)

    def bot(self, bot_id: int | None = None) -> BotState | None:
        """Return the requested bot, or the first visible bot when bot_id is None."""
        if bot_id is not None:
            return self.bots.get(bot_id)
        if not self.bots:
            return None
        first_id = min(self.bots)
        return self.bots[first_id]


class ArenaClient:
    """Subscribes to 30 Hz UDP board state and optionally fetches camera frames over HTTP."""

    def __init__(
        self,
        udp_port: int = 5000,
        server_url: str = "http://127.0.0.1:8000",
        start: bool = True,
    ) -> None:
        self.udp_port = udp_port
        self.server_url = server_url.rstrip("/")
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._callbacks: list[Callable[[BoardState], None]] = []
        self._latest: BoardState | None = None
        self._last_frame: int = -1
        self._last_waited_frame: int = -1
        self._stop_event = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

        if start:
            self.start()

    def start(self) -> None:
        """Bind UDP socket and launch background listener thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.bind(("", self.udp_port))
        sock.settimeout(0.25)
        self._sock = sock
        self._thread = threading.Thread(
            target=self._listen_loop,
            name="robotparty-arena-client",
            daemon=True,
        )
        self._thread.start()

    def _listen_loop(self) -> None:
        while not self._stop_event.is_set() and self._sock is not None:
            try:
                data, _ = self._sock.recvfrom(8192)
            except TimeoutError:
                continue
            except OSError:
                break
            self._handle_packet(data)

    def _handle_packet(self, raw: bytes) -> BoardState | None:
        """Decode one UDP state datagram, ignore stale frames, and notify waiters."""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            return None

        frame = int(payload.get("frame", -1))
        board_raw = payload.get("board") or {}
        bots: dict[int, BotState] = {}
        for item in payload.get("bots") or []:
            bot = BotState(
                id=int(item["id"]),
                x=float(item["x"]),
                y=float(item["y"]),
                theta=float(item.get("theta", 0.0)),
                conf=float(item.get("conf", 1.0)),
                px=item.get("px"),
                py=item.get("py"),
            )
            bots[bot.id] = bot

        state = BoardState(
            frame=frame,
            t=float(payload.get("t", 0.0)),
            calibrated=bool(board_raw.get("calibrated", False)),
            live=bool(board_raw.get("live", False)),
            match=dict(payload.get("match") or {}),
            bots=bots,
            objects=list(payload.get("objects") or []),
            zones=list(payload.get("zones") or []),
        )

        with self._cond:
            if frame <= self._last_frame:
                return None
            self._last_frame = frame
            self._latest = state
            callbacks = list(self._callbacks)
            self._cond.notify_all()

        for cb in callbacks:
            cb(state)
        return state

    def on_state(self, callback: Callable[[BoardState], None]) -> Callable[[BoardState], None]:
        """Register a hook invoked whenever a newer BoardState arrives."""
        with self._lock:
            self._callbacks.append(callback)
        return callback

    def latest_state(self) -> BoardState | None:
        """Return the newest BoardState seen so far without blocking."""
        with self._lock:
            return self._latest

    def wait_state(self, timeout: float = 1.0) -> BoardState | None:
        """Block until a newer frame arrives (or timeout expires)."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._latest is None or self._latest.frame <= self._last_waited_frame:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(timeout=remaining)
            self._last_waited_frame = self._latest.frame
            return self._latest

    def bot(self, bot_id: int | None = None) -> BotState | None:
        """Convenience accessor for the latest bot pose."""
        state = self.latest_state()
        return state.bot(bot_id) if state is not None else None

    def snapshot_jpeg(self, timeout: float = 3.0) -> bytes:
        """Fetch a single JPEG image from the Arena Server."""
        with urllib.request.urlopen(f"{self.server_url}/camera/snapshot.jpg", timeout=timeout) as resp:
            return resp.read()

    def camera_frames(self, timeout: float = 5.0) -> Iterator[bytes]:
        """Yield live JPEG images from the Arena Server's MJPEG stream."""
        with urllib.request.urlopen(f"{self.server_url}/camera/raw.mjpg", timeout=timeout) as resp:
            buf = bytearray()
            while True:
                chunk = resp.read(8192)
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    start = buf.find(b"\xff\xd8")
                    if start == -1:
                        if len(buf) > 4096:
                            del buf[:-2]
                        break
                    end = buf.find(b"\xff\xd9", start + 2)
                    if end == -1:
                        if start > 0:
                            del buf[:start]
                        break
                    jpg = bytes(buf[start : end + 2])
                    del buf[: end + 2]
                    yield jpg

    def close(self) -> None:
        """Stop the UDP listener thread and close the socket."""
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

    def __enter__(self) -> ArenaClient:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class Esp32Led:
    """Rate-limited UDP controller for the ESP32 LED firmware on port 4210."""

    def __init__(
        self,
        host: str,
        port: int = 4210,
        min_hz_delta: float = 0.25,
        min_interval: float = 0.15,
    ) -> None:
        self.host = host
        self.port = port
        self.dry_run = host.strip().lower() == "dry-run"
        self.min_hz_delta = min_hz_delta
        self.min_interval = min_interval

        self._sock = None if self.dry_run else socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._seq: int = 0
        self._last_hz: float | None = None
        self._last_send_t: float = 0.0
        self.send_count: int = 0

    @staticmethod
    def _mode(hz: float) -> str:
        if hz == 0.0:
            return "off"
        if hz < 0.0:
            return "solid"
        return "blink"

    def _send(self, hz: float, *, force: bool = False) -> bool:
        if hz > 0.0:
            hz = max(0.2, min(30.0, float(hz)))
        elif hz < 0.0:
            hz = -1.0
        else:
            hz = 0.0

        now = time.monotonic()
        if not force and self._last_hz is not None:
            same_mode = self._mode(hz) == self._mode(self._last_hz)
            if same_mode:
                if self._mode(hz) != "blink":
                    return False
                if abs(hz - self._last_hz) < self.min_hz_delta:
                    return False
                if (now - self._last_send_t) < self.min_interval:
                    return False

        self._seq += 1
        self._last_hz = hz
        self._last_send_t = now
        self.send_count += 1

        if self._sock is not None:
            payload = json.dumps({"seq": self._seq, "hz": round(hz, 2)}).encode("utf-8")
            self._sock.sendto(payload, (self.host, self.port))
        return True

    def blink(self, hz: float, *, force: bool = False) -> bool:
        """Blink LED at hz (0.2..30 Hz); deduplicates/throttles to avoid resetting ESP32 timer."""
        return self._send(hz, force=force)

    def off(self) -> bool:
        """Turn LED off."""
        return self._send(0.0)

    def solid(self) -> bool:
        """Turn LED solid on."""
        return self._send(-1.0)

    def flash(self, duration: float = 0.35) -> None:
        """Briefly light the LED solid to celebrate finding a target."""
        self._send(-1.0, force=True)
        time.sleep(duration)
        self._send(0.0, force=True)

    def blink_for_distance(
        self,
        dist: float,
        min_hz: float = 0.5,
        max_hz: float = 18.0,
        max_dist: float = 1.0,
    ) -> float:
        """Map normalized distance to blink rate (faster when closer) and update the LED."""
        closeness = max(0.0, min(1.0, 1.0 - dist / max_dist))
        hz = min_hz + (max_hz - min_hz) * (closeness ** 2)
        self.blink(hz)
        return hz

    def close(self) -> None:
        """Turn LED off and close the UDP socket."""
        try:
            self.off()
        except OSError:
            pass
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def __enter__(self) -> Esp32Led:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()
