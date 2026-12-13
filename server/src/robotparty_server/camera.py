"""Dedicated camera capture thread, macOS device discovery, and synthetic generator."""

from __future__ import annotations

import collections
import json
import math
import subprocess
import sys
import threading
import time
from typing import Literal

import cv2
import numpy as np

from .frames import FrameStore
from .state import CameraConfig, CameraMetrics, MatchState, TagFamily
from .udp_pub import UdpStatePublisher
from .vision import TAG_FAMILY_MAP, AprilTagDetector


def decode_fourcc(val: float) -> str:
    """Convert an OpenCV numeric FourCC code into a 4-char ASCII string."""
    code = int(val)
    if code <= 0:
        return "UNKNOWN"
    chars = [chr((code >> (8 * i)) & 0xFF) for i in range(4)]
    if all(32 <= ord(c) < 127 for c in chars):
        return "".join(chars)
    return "UNKNOWN"


def list_macos_cameras() -> list[dict[str, str]]:
    """Query macOS camera names via system_profiler; returns [] on any failure."""
    if sys.platform != "darwin":
        return []
    try:
        proc = subprocess.run(
            ["system_profiler", "SPCameraDataType", "-json"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        payload = json.loads(proc.stdout)
        entries = payload.get("SPCameraDataType", [])
        devices: list[dict[str, str]] = []
        for entry in entries:
            name = str(entry.get("_name", "")).strip()
            model = str(entry.get("spcamera_model-id", "")).strip()
            unique_id = str(entry.get("spcamera_unique-id", "")).strip()
            if name or model:
                devices.append(
                    {
                        "name": name or model,
                        "model_id": model,
                        "unique_id": unique_id,
                    }
                )
        return devices
    except Exception:
        return []


def _draw_synthetic_tag(
    img: np.ndarray,
    dictionary: cv2.aruco.Dictionary,
    tag_id: int,
    center_x: int,
    center_y: int,
    tag_px: int,
) -> None:
    """Stamp an AprilTag with a bright quiet-zone border onto a synthetic frame."""
    quiet = max(8, tag_px // 5)
    box_px = tag_px + 2 * quiet
    bx0 = max(0, center_x - box_px // 2)
    by0 = max(0, center_y - box_px // 2)
    bx1 = min(img.shape[1], bx0 + box_px)
    by1 = min(img.shape[0], by0 + box_px)
    img[by0:by1, bx0:bx1] = (242, 245, 248)

    marker = cv2.aruco.generateImageMarker(dictionary, tag_id, tag_px)
    marker_bgr = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
    tx0 = bx0 + quiet
    ty0 = by0 + quiet
    tx1 = min(img.shape[1], tx0 + tag_px)
    ty1 = min(img.shape[0], ty0 + tag_px)
    img[ty0:ty1, tx0:tx1] = marker_bgr[: ty1 - ty0, : tx1 - tx0]


def generate_synthetic_frame(
    width: int,
    height: int,
    frame_idx: int,
    t: float,
    tag_family: TagFamily = "36h11",
) -> np.ndarray:
    """Render a synthetic 3x3 m arena grid with corner AprilTags (1 & 3) and an orbiting target."""
    img = np.full((height, width, 3), (18, 22, 28), dtype=np.uint8)

    # Arena square bounds centered in the frame
    margin = max(24, min(width, height) // 12)
    arena_size = min(width, height) - 2 * margin
    x0 = (width - arena_size) // 2
    y0 = (height - arena_size) // 2
    x1 = x0 + arena_size
    y1 = y0 + arena_size

    # Subtle 3x3 meter grid (0.5 m step)
    cells = 6
    for i in range(cells + 1):
        gx = x0 + int(round(i * arena_size / cells))
        gy = y0 + int(round(i * arena_size / cells))
        is_major = i % 2 == 0
        color = (58, 68, 82) if is_major else (32, 38, 46)
        cv2.line(img, (gx, y0), (gx, y1), color, 1)
        cv2.line(img, (x0, gy), (x1, gy), color, 1)

    # Outer arena border
    cv2.rectangle(img, (x0, y0), (x1, y1), (80, 180, 255), 2)

    # Opposite corner AprilTags: ID 1 = lower-left (0, 0), ID 3 = upper-right (1, 1)
    tag_px = max(44, min(96, arena_size // 7))
    dictionary = cv2.aruco.getPredefinedDictionary(TAG_FAMILY_MAP[tag_family])
    _draw_synthetic_tag(img, dictionary, 1, x0, y1, tag_px)
    _draw_synthetic_tag(img, dictionary, 3, x1, y0, tag_px)

    # Orbiting synthetic robot carrying AprilTag ID 10 inside the arena
    cx = width // 2 + int(math.cos(t * 1.4) * arena_size * 0.24)
    cy = height // 2 + int(math.sin(t * 1.4) * arena_size * 0.24)
    _draw_synthetic_tag(img, dictionary, 10, cx, cy, tag_px)

    # HUD stamp burned into synthetic frame
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.5, width / 1600.0)
    cv2.putText(
        img,
        f"SYNTHETIC ARENA  {width}x{height}  frame={frame_idx}",
        (24, max(36, int(40 * scale))),
        font,
        scale,
        (220, 230, 240),
        2,
        cv2.LINE_AA,
    )
    return img


class CameraCapture:
    """Manages a single background capture thread feeding a FrameStore."""

    def __init__(
        self,
        frame_store: FrameStore,
        config: CameraConfig,
        udp_publisher: UdpStatePublisher | None = None,
        udp_port: int = 5000,
    ) -> None:
        self._store = frame_store
        self._config = config.model_copy()
        self._udp = udp_publisher
        self._udp_port = udp_port
        self._lifecycle_lock = threading.Lock()
        self._metrics_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._status: Literal["starting", "running", "error"] = "starting"
        self._error: str | None = None
        self._actual_width: int = 0
        self._actual_height: int = 0
        self._fourcc: str = "UNKNOWN"
        self._timestamps: collections.deque[float] = collections.deque(maxlen=30)
        self._last_encode_ms: float = 0.0
        self._last_vision_ms: float = 0.0
        self._detector = AprilTagDetector(family=self._config.tag_family)

    def start(self) -> None:
        """Start the background capture thread."""
        with self._lifecycle_lock:
            self._start_locked()

    def _start_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        with self._metrics_lock:
            self._status = "starting"
            self._error = None
            self._timestamps.clear()
            self._actual_width = 0
            self._actual_height = 0
            self._fourcc = "SYNTH" if self._config.source == "synthetic" else "UNKNOWN"
        self._thread = threading.Thread(
            target=self._run,
            name="robotparty-camera-capture",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Signal the capture thread to stop and wait briefly for cleanup."""
        with self._lifecycle_lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        self._thread = None

    def reconfigure(self, new_config: CameraConfig) -> CameraConfig:
        """Update camera config, restarting capture only when capture parameters change."""
        with self._lifecycle_lock:
            old = self._config
            needs_restart = (
                old.source != new_config.source
                or old.width != new_config.width
                or old.height != new_config.height
                or old.fps != new_config.fps
            )
            if old.tag_family != new_config.tag_family:
                with self._metrics_lock:
                    self._detector = AprilTagDetector(family=new_config.tag_family)
            elif needs_restart:
                with self._metrics_lock:
                    self._detector.reset_calibration()
            self._config = new_config.model_copy()
            if needs_restart:
                self._stop_locked()
                self._start_locked()
            return self._config.model_copy()

    def record_encode_ms(self, encode_ms: float) -> None:
        """Record latest JPEG encoding duration for diagnostics."""
        with self._metrics_lock:
            self._last_encode_ms = encode_ms

    def get_config(self) -> CameraConfig:
        with self._lifecycle_lock:
            return self._config.model_copy()

    def get_metrics(self) -> CameraMetrics:
        with self._metrics_lock:
            cfg = self._config
            fps = 0.0
            if len(self._timestamps) >= 2:
                span = self._timestamps[-1] - self._timestamps[0]
                if span > 0:
                    fps = (len(self._timestamps) - 1) / span
            return CameraMetrics(
                source=cfg.source,
                status=self._status,
                error=self._error,
                width=self._actual_width,
                height=self._actual_height,
                fps=round(fps, 1),
                target_fps=cfg.fps,
                fourcc=self._fourcc,
                encode_ms=round(self._last_encode_ms, 2),
                vision_ms=round(self._last_vision_ms, 2),
                mjpeg_viewers=self._store.mjpeg_viewers,
                stream_max_width=cfg.stream_max_width,
                jpeg_quality=cfg.jpeg_quality,
                tag_family=cfg.tag_family,
                udp_port=self._udp_port,
            )

    def _record_frame(
        self,
        width: int,
        height: int,
        fourcc: str | None = None,
        vision_ms: float = 0.0,
    ) -> None:
        now = time.monotonic()
        with self._metrics_lock:
            self._timestamps.append(now)
            self._status = "running"
            self._error = None
            self._actual_width = width
            self._actual_height = height
            self._last_vision_ms = vision_ms
            if fourcc is not None:
                self._fourcc = fourcc

    def _get_detector(self) -> AprilTagDetector:
        with self._metrics_lock:
            return self._detector

    def _set_error(self, message: str) -> None:
        with self._metrics_lock:
            self._status = "error"
            self._error = message

    def _run(self) -> None:
        cfg = self.get_config()
        if cfg.source == "synthetic":
            self._run_synthetic(cfg)
        else:
            self._run_opencv(cfg, int(cfg.source))

    def _run_synthetic(self, cfg: CameraConfig) -> None:
        interval = 1.0 / max(1, cfg.fps)
        frame_idx = 0
        next_tick = time.monotonic()
        while not self._stop_event.is_set():
            now_wall = time.time()
            detector = self._get_detector()
            bgr = generate_synthetic_frame(
                cfg.width, cfg.height, frame_idx, now_wall, tag_family=detector.family
            )
            vision = detector.detect(bgr)
            frame_idx += 1
            self._record_frame(
                cfg.width, cfg.height, fourcc="SYNTH", vision_ms=vision.vision_ms
            )
            frame = self._store.publish(
                bgr,
                t_capture=now_wall,
                tags=vision.tags,
                arena_box=vision.arena_box,
                bots=vision.bots,
                board=vision.board,
                vision_ms=vision.vision_ms,
            )
            if self._udp is not None:
                self._udp.publish_state(
                    frame_id=frame.frame_id,
                    t=now_wall,
                    match=MatchState(state="idle", clock=0.0),
                    board=vision.board,
                    bots=vision.bots,
                )

            next_tick += interval
            sleep_for = next_tick - time.monotonic()
            if sleep_for > 0:
                self._stop_event.wait(sleep_for)
            else:
                next_tick = time.monotonic()

    def _run_opencv(self, cfg: CameraConfig, index: int) -> None:
        if sys.platform == "darwin":
            cap = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
        else:
            cap = cv2.VideoCapture(index)

        if not cap.isOpened():
            cap.release()
            self._set_error(
                f"Could not open camera {index}. Check USB connection, camera index, "
                "or macOS System Settings -> Privacy & Security -> Camera permission."
            )
            return

        try:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.height)
            cap.set(cv2.CAP_PROP_FPS, cfg.fps)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            negotiated_fourcc = decode_fourcc(cap.get(cv2.CAP_PROP_FOURCC))
            consecutive_failures = 0

            while not self._stop_event.is_set():
                ok, bgr = cap.read()
                if not ok or bgr is None:
                    consecutive_failures += 1
                    if consecutive_failures >= 30:
                        self._set_error(
                            f"Camera {index} stopped returning frames (30 consecutive read failures)."
                        )
                        break
                    self._stop_event.wait(0.01)
                    continue

                consecutive_failures = 0
                h, w = bgr.shape[:2]
                fourcc_now = decode_fourcc(cap.get(cv2.CAP_PROP_FOURCC))
                if fourcc_now == "UNKNOWN":
                    fourcc_now = negotiated_fourcc
                vision = self._get_detector().detect(bgr)
                t_now = time.time()
                self._record_frame(w, h, fourcc=fourcc_now, vision_ms=vision.vision_ms)
                frame = self._store.publish(
                    bgr,
                    t_capture=t_now,
                    tags=vision.tags,
                    arena_box=vision.arena_box,
                    bots=vision.bots,
                    board=vision.board,
                    vision_ms=vision.vision_ms,
                )
                if self._udp is not None:
                    self._udp.publish_state(
                        frame_id=frame.frame_id,
                        t=t_now,
                        match=MatchState(state="idle", clock=0.0),
                        board=vision.board,
                        bots=vision.bots,
                    )
        finally:
            cap.release()
