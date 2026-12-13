"""FastAPI application serving live camera streams, snapshots, config, and WebSocket state."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import time
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Query, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .camera import CameraCapture, list_macos_cameras
from .frames import FrameStore
from .settings import save_camera_config
from .state import (
    ArenaStateSnapshot,
    BoardInfo,
    CameraConfig,
    CameraConfigUpdate,
    MatchState,
)
from .udp_pub import UdpStatePublisher


def _build_snapshot(store: FrameStore, capture: CameraCapture) -> ArenaStateSnapshot:
    latest = store.latest()
    return ArenaStateSnapshot(
        frame=latest.frame_id if latest is not None else 0,
        t=latest.t_capture if latest is not None else time.time(),
        camera=capture.get_metrics(),
        match=MatchState(state="idle", clock=0.0),
        board=latest.board if latest is not None else BoardInfo(),
        tags=latest.tags if latest is not None else [],
        arena_box=latest.arena_box if latest is not None else None,
        bots=latest.bots if latest is not None else [],
        objects=[],
        zones=[],
    )


def create_app(
    initial_config: CameraConfig | None = None,
    udp_port: int = 5000,
    persist_settings: bool = True,
    settings_path: Path | None = None,
) -> FastAPI:
    """Create the RobotParty Arena Server FastAPI instance."""
    config = initial_config or CameraConfig()
    store = FrameStore()
    udp_publisher = UdpStatePublisher(port=udp_port)
    capture = CameraCapture(
        frame_store=store,
        config=config,
        udp_publisher=udp_publisher,
        udp_port=udp_port,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store.attach_loop(asyncio.get_running_loop())
        capture.start()
        try:
            yield
        finally:
            capture.stop()
            udp_publisher.close()

    app = FastAPI(title="RobotParty Arena Server", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.frame_store = store
    app.state.camera_capture = capture
    app.state.udp_publisher = udp_publisher

    @app.get("/api/health")
    async def health() -> dict:
        latest = store.latest()
        return {
            "ok": True,
            "camera": capture.get_metrics().model_dump(),
            "frame": latest.frame_id if latest is not None else 0,
        }

    @app.get("/api/state")
    async def get_state() -> dict:
        return _build_snapshot(store, capture).model_dump()

    @app.get("/api/cameras")
    async def cameras() -> dict:
        detected = await asyncio.to_thread(list_macos_cameras)
        sources: list[dict] = [
            {"id": "synthetic", "label": "Synthetic Test Pattern"}
        ]
        for idx in range(4):
            label = f"Camera {idx}"
            if idx < len(detected) and detected[idx].get("name"):
                label = f"Camera {idx} ({detected[idx]['name']})"
            sources.append({"id": idx, "label": label})

        return {
            "active": capture.get_config().model_dump(),
            "detected_macos": detected,
            "sources": sources,
        }

    @app.post("/api/camera/config")
    async def update_camera_config(update: CameraConfigUpdate) -> dict:
        current = capture.get_config()
        merged_data = current.model_dump()
        for key, value in update.model_dump(exclude_unset=True).items():
            if value is not None or key == "stream_max_width":
                merged_data[key] = value
        merged = CameraConfig(**merged_data)
        updated = await asyncio.to_thread(capture.reconfigure, merged)
        if persist_settings:
            await asyncio.to_thread(save_camera_config, updated, settings_path)
        return {
            "config": updated.model_dump(),
            "metrics": capture.get_metrics().model_dump(),
        }

    @app.get("/camera/snapshot.jpg")
    async def camera_snapshot() -> Response:
        frame = store.latest()
        if frame is None:
            frame = await store.wait_next(after_id=0, timeout=2.0)
        if frame is None:
            metrics = capture.get_metrics()
            detail = metrics.error or "No camera frame available yet."
            raise HTTPException(status_code=503, detail=detail)

        cfg = capture.get_config()
        jpg, encode_ms = await asyncio.to_thread(
            frame.get_jpeg, cfg.jpeg_quality, cfg.stream_max_width
        )
        capture.record_encode_ms(encode_ms)
        return Response(
            content=jpg,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Id": str(frame.frame_id),
            },
        )

    @app.get("/camera/raw.mjpg")
    async def camera_mjpeg(max_frames: int | None = Query(default=None, ge=1)) -> StreamingResponse:
        async def frame_generator() -> AsyncIterator[bytes]:
            last_id = -1
            sent = 0
            store.mjpeg_viewers += 1
            try:
                while max_frames is None or sent < max_frames:
                    frame = await store.wait_next(after_id=last_id, timeout=1.0)
                    if frame is None:
                        continue
                    last_id = frame.frame_id
                    cfg = capture.get_config()
                    jpg, encode_ms = await asyncio.to_thread(
                        frame.get_jpeg, cfg.jpeg_quality, cfg.stream_max_width
                    )
                    capture.record_encode_ms(encode_ms)
                    header = (
                        f"--frame\r\n"
                        f"Content-Type: image/jpeg\r\n"
                        f"Content-Length: {len(jpg)}\r\n"
                        f"X-Frame-Id: {frame.frame_id}\r\n\r\n"
                    ).encode("ascii")
                    yield header + jpg + b"\r\n"
                    sent += 1
            except asyncio.CancelledError:
                raise
            finally:
                store.mjpeg_viewers = max(0, store.mjpeg_viewers - 1)

        return StreamingResponse(
            frame_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={"Cache-Control": "no-store"},
        )

    @app.websocket("/ws/state")
    async def ws_state(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            initial = _build_snapshot(store, capture)
            await websocket.send_text(initial.model_dump_json())
            last_id = initial.frame

            while True:
                frame = await store.wait_next(after_id=last_id, timeout=0.5)
                if frame is not None:
                    last_id = frame.frame_id
                snapshot = _build_snapshot(store, capture)
                await websocket.send_text(snapshot.model_dump_json())
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass

    return app
