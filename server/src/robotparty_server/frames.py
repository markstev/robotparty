"""In-memory 1-slot FrameStore with lazy encode-once JPEG caching."""

from __future__ import annotations

import asyncio
import threading
import time

import cv2
import numpy as np

from .state import ArenaBox, BoardInfo, BotPose, TagDetection


class Frame:
    """Immutable captured frame with thread-safe lazy JPEG encoding."""

    def __init__(
        self,
        frame_id: int,
        t_capture: float,
        bgr: np.ndarray,
        tags: list[TagDetection] | None = None,
        arena_box: ArenaBox | None = None,
        bots: list[BotPose] | None = None,
        board: BoardInfo | None = None,
        vision_ms: float = 0.0,
    ) -> None:
        self.frame_id = frame_id
        self.t_capture = t_capture
        self.bgr = bgr
        self.height, self.width = bgr.shape[:2]
        self.tags: list[TagDetection] = tags or []
        self.arena_box: ArenaBox | None = arena_box
        self.bots: list[BotPose] = bots or []
        self.board: BoardInfo = board or BoardInfo()
        self.vision_ms: float = vision_ms
        self._jpeg_cache: dict[tuple[int, int | None], tuple[bytes, float]] = {}
        self._encode_lock = threading.Lock()

    def get_jpeg(self, quality: int = 80, max_width: int | None = 1280) -> tuple[bytes, float]:
        """Encode frame to JPEG at most once per (quality, max_width) key."""
        key = (quality, max_width)
        cached = self._jpeg_cache.get(key)
        if cached is not None:
            return cached

        with self._encode_lock:
            cached = self._jpeg_cache.get(key)
            if cached is not None:
                return cached

            t0 = time.perf_counter()
            img = self.bgr
            if max_width is not None and self.width > max_width:
                scale = max_width / self.width
                target_h = max(1, int(round(self.height * scale)))
                img = cv2.resize(img, (max_width, target_h), interpolation=cv2.INTER_AREA)

            ok, buf = cv2.imencode(
                ".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
            )
            if not ok:
                raise RuntimeError("JPEG encoding failed")

            encode_ms = (time.perf_counter() - t0) * 1000.0
            result = (buf.tobytes(), encode_ms)
            self._jpeg_cache[key] = result
            return result


class FrameStore:
    """Single-slot latest-frame hub supporting concurrent async readers."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._latest: Frame | None = None
        self._next_event: asyncio.Event | None = None
        self._next_id: int = 0
        self._id_lock = threading.Lock()
        self.mjpeg_viewers: int = 0

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind the server's asyncio event loop for cross-thread wakeups."""
        self._loop = loop
        self._next_event = asyncio.Event()

    def publish(
        self,
        bgr: np.ndarray,
        t_capture: float | None = None,
        tags: list[TagDetection] | None = None,
        arena_box: ArenaBox | None = None,
        bots: list[BotPose] | None = None,
        board: BoardInfo | None = None,
        vision_ms: float = 0.0,
    ) -> Frame:
        """Publish a new frame from the capture thread and wake async readers."""
        with self._id_lock:
            self._next_id += 1
            frame_id = self._next_id

        frame = Frame(
            frame_id=frame_id,
            t_capture=t_capture if t_capture is not None else time.time(),
            bgr=bgr,
            tags=tags,
            arena_box=arena_box,
            bots=bots,
            board=board,
            vision_ms=vision_ms,
        )
        self._latest = frame

        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._notify_loop, frame)
            except RuntimeError:
                pass
        return frame

    def _notify_loop(self, frame: Frame) -> None:
        self._latest = frame
        old_event = self._next_event
        self._next_event = asyncio.Event()
        if old_event is not None:
            old_event.set()

    def latest(self) -> Frame | None:
        """Return the newest published frame, if any."""
        return self._latest

    async def wait_next(self, after_id: int, timeout: float | None = None) -> Frame | None:
        """Wait until a frame newer than after_id arrives, or timeout expires."""
        latest = self._latest
        if latest is not None and latest.frame_id > after_id:
            return latest

        event = self._next_event
        if event is None:
            return None

        try:
            if timeout is None:
                await event.wait()
            else:
                await asyncio.wait_for(event.wait(), timeout=timeout)
        except TimeoutError:
            return None

        return self._latest
