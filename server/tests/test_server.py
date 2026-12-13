"""Tests for FrameStore concurrency, lazy JPEG caching, and FastAPI endpoints."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time

import cv2
from fastapi.testclient import TestClient
import numpy as np
import pytest

from robotparty_server.app import create_app
from robotparty_server.frames import Frame, FrameStore
from robotparty_server.settings import load_camera_config, save_camera_config
from robotparty_server.state import BoardInfo, BotPose, CameraConfig, MatchState
from robotparty_server.udp_pub import UdpStatePublisher
from robotparty_server.vision import AprilTagDetector


def test_frame_lazy_single_encode_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent get_jpeg calls with the same params encode only once."""
    bgr = np.zeros((480, 640, 3), dtype=np.uint8)
    frame = Frame(frame_id=1, t_capture=123.4, bgr=bgr)

    calls = 0
    real_imencode = cv2.imencode

    def counted_imencode(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_imencode(*args, **kwargs)

    monkeypatch.setattr(cv2, "imencode", counted_imencode)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: frame.get_jpeg(quality=80, max_width=320), range(8)))

    assert calls == 1
    first_bytes, _ = results[0]
    assert first_bytes.startswith(b"\xff\xd8")
    assert all(b == first_bytes for b, _ in results)


def test_framestore_parallel_fast_and_slow_readers() -> None:
    """Slow reader skips intermediate frames and jumps to latest without blocking fast reader."""

    async def scenario() -> None:
        store = FrameStore()
        store.attach_loop(asyncio.get_running_loop())

        fast_ids: list[int] = []
        slow_ids: list[int] = []

        async def fast_reader() -> None:
            last_id = 0
            while last_id < 10:
                frame = await store.wait_next(after_id=last_id, timeout=1.0)
                assert frame is not None
                assert frame.frame_id > last_id
                last_id = frame.frame_id
                fast_ids.append(last_id)

        async def slow_reader() -> None:
            last_id = 0
            while last_id < 10:
                frame = await store.wait_next(after_id=last_id, timeout=1.0)
                assert frame is not None
                assert frame.frame_id > last_id
                last_id = frame.frame_id
                slow_ids.append(last_id)
                await asyncio.sleep(0.035)

        async def producer() -> None:
            img = np.zeros((60, 80, 3), dtype=np.uint8)
            for _ in range(10):
                store.publish(img)
                await asyncio.sleep(0.01)

        await asyncio.gather(fast_reader(), slow_reader(), producer())

        assert fast_ids == sorted(fast_ids)
        assert slow_ids == sorted(slow_ids)
        assert slow_ids[-1] == 10
        assert len(slow_ids) < len(fast_ids)

    asyncio.run(scenario())


def test_fastapi_health_snapshot_ws_and_config() -> None:
    """Verify health, snapshot, WebSocket state, and config updates with synthetic camera."""
    cfg = CameraConfig(source="synthetic", width=640, height=360, fps=30)
    app = create_app(cfg, persist_settings=False)

    with TestClient(app) as client:
        # Wait briefly for synthetic capture thread to publish at least one frame
        deadline = time.monotonic() + 2.0
        health_data = None
        while time.monotonic() < deadline:
            resp = client.get("/api/health")
            assert resp.status_code == 200
            health_data = resp.json()
            if health_data["frame"] > 0 and health_data["camera"]["status"] == "running":
                break
            time.sleep(0.05)

        assert health_data is not None
        assert health_data["ok"] is True
        assert health_data["camera"]["status"] == "running"
        assert health_data["camera"]["fourcc"] == "SYNTH"
        assert health_data["frame"] > 0

        # Snapshot returns valid JPEG
        snap = client.get("/camera/snapshot.jpg")
        assert snap.status_code == 200
        assert snap.headers["content-type"].startswith("image/jpeg")
        assert snap.content.startswith(b"\xff\xd8")

        # WebSocket streams snapshots with incrementing frame_ids and detected AprilTags + Bot #10
        with client.websocket_connect("/ws/state") as ws:
            msg1 = json.loads(ws.receive_text())
            msg2 = json.loads(ws.receive_text())
            assert msg1["camera"]["status"] == "running"
            assert msg1["camera"]["vision_ms"] >= 0
            assert msg1["camera"]["udp_port"] == 5000
            assert msg2["frame"] >= msg1["frame"]
            assert msg2["board"]["calibrated"] is True
            assert "match" in msg2
            assert "bots" in msg2
            assert "objects" in msg2
            tag_ids = {tag["id"] for tag in msg2["tags"]}
            assert {1, 3, 10}.issubset(tag_ids)
            assert msg2["arena_box"] is not None
            assert msg2["arena_box"]["width_px"] > 0
            assert msg2["arena_box"]["height_px"] > 0
            bot_ids = [b["id"] for b in msg2["bots"]]
            assert 10 in bot_ids
            bot10 = next(b for b in msg2["bots"] if b["id"] == 10)
            assert 0.0 <= bot10["x"] <= 1.0
            assert 0.0 <= bot10["y"] <= 1.0

        # GET /api/state mirrors snapshot
        state_resp = client.get("/api/state")
        assert state_resp.status_code == 200
        assert state_resp.json()["board"]["calibrated"] is True

        # Reconfiguring keeps frame_id monotonically increasing
        before_frame = client.get("/api/health").json()["frame"]
        upd = client.post(
            "/api/camera/config",
            json={"width": 1280, "height": 720, "jpeg_quality": 75},
        )
        assert upd.status_code == 200
        upd_json = upd.json()
        assert upd_json["config"]["width"] == 1280
        assert upd_json["config"]["jpeg_quality"] == 75

        time.sleep(0.15)
        after_health = client.get("/api/health").json()
        assert after_health["frame"] > before_frame
        assert after_health["camera"]["width"] == 1280


def test_mjpeg_stream_delivers_multiple_jpegs() -> None:
    """Verify /camera/raw.mjpg streams valid multipart JPEG frames."""
    cfg = CameraConfig(source="synthetic", width=640, height=360, fps=30)
    app = create_app(cfg, persist_settings=False)

    with TestClient(app) as client:
        resp = client.get("/camera/raw.mjpg?max_frames=3")
        assert resp.status_code == 200
        assert "multipart/x-mixed-replace" in resp.headers["content-type"]
        assert resp.content.count(b"--frame") == 3
        assert resp.content.count(b"Content-Type: image/jpeg") == 3
        assert resp.content.count(b"\xff\xd8") >= 3


def test_apriltag_detector_corner_ids_1_and_3() -> None:
    """Detect corner IDs 1 (lower-left) and 3 (upper-right), project tag 10, and cache corners."""
    img = np.full((720, 1280, 3), 235, dtype=np.uint8)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)

    # Tag 1 lower-left centered at (250, 570), size 100x100 -> (0, 0)
    t1 = cv2.cvtColor(cv2.aruco.generateImageMarker(dictionary, 1, 100), cv2.COLOR_GRAY2BGR)
    img[520:620, 200:300] = t1

    # Tag 3 upper-right centered at (1050, 170), size 100x100 -> (1, 1)
    t3 = cv2.cvtColor(cv2.aruco.generateImageMarker(dictionary, 3, 100), cv2.COLOR_GRAY2BGR)
    img[120:220, 1000:1100] = t3

    # Tag 10 at normalized (0.25, 0.75) -> pixel (250 + 0.25*800 = 450, 570 - 0.75*400 = 270)
    t10 = cv2.cvtColor(cv2.aruco.generateImageMarker(dictionary, 10, 90), cv2.COLOR_GRAY2BGR)
    img[225:315, 405:495] = t10

    detector = AprilTagDetector(family="36h11")
    result = detector.detect(img)

    assert [t.id for t in result.tags] == [1, 3, 10]
    roles = {t.id: t.role for t in result.tags}
    assert roles == {1: "corner", 3: "corner", 10: "bot"}

    assert result.arena_box is not None
    assert result.arena_box.live is True
    assert result.arena_box.corner_ids == [1, 3]
    assert abs(result.arena_box.width_px - 800.0) <= 4.0
    assert abs(result.arena_box.height_px - 400.0) <= 4.0

    assert len(result.bots) == 1
    bot10 = result.bots[0]
    assert bot10.id == 10
    assert abs(bot10.x - 0.25) <= 0.02
    assert abs(bot10.y - 0.75) <= 0.02

    # Occlude corner 1 temporarily: cached calibration should keep board calibrated with live=False
    occluded = img.copy()
    occluded[510:630, 190:310] = 235
    cached_res = detector.detect(occluded)
    assert cached_res.board.calibrated is True
    assert cached_res.board.live is False
    assert cached_res.arena_box is not None and cached_res.arena_box.live is False
    assert len(cached_res.bots) == 1
    assert abs(cached_res.bots[0].x - 0.25) <= 0.02


def test_camera_settings_persistence_roundtrip(tmp_path: Path) -> None:
    """Saved camera settings are restored on startup when --camera is omitted."""
    settings_file = tmp_path / "camera_settings.json"
    cfg = CameraConfig(source=2, width=1280, height=720, fps=60, tag_family="25h9")
    save_camera_config(cfg, settings_file)
    loaded = load_camera_config(settings_file)
    assert loaded == cfg

    app = create_app(cfg, persist_settings=True, settings_path=settings_file)
    with TestClient(app) as client:
        resp = client.post("/api/camera/config", json={"source": "synthetic"})
        assert resp.status_code == 200
    reloaded = load_camera_config(settings_file)
    assert reloaded is not None
    assert reloaded.source == "synthetic"
    assert reloaded.width == 1280


def test_udp_state_publisher_serialization() -> None:
    """UdpStatePublisher builds compact valid JSON and handles publish safely."""
    pub = UdpStatePublisher(port=5000, enabled=True)
    try:
        payload = pub.build_payload(
            frame_id=42,
            t=100.5,
            match=MatchState(state="idle", clock=0.0),
            board=BoardInfo(calibrated=True, live=True),
            bots=[BotPose(id=10, x=0.4, y=0.6, theta=0.1, px=500.0, py=300.0)],
        )
        decoded = json.loads(payload.decode("utf-8"))
        assert decoded["frame"] == 42
        assert decoded["board"]["calibrated"] is True
        assert decoded["bots"][0]["id"] == 10
        assert len(payload) < 1400
        pub.publish_state(
            frame_id=42,
            t=100.5,
            match=MatchState(),
            board=BoardInfo(calibrated=True, live=True),
            bots=[BotPose(id=10, x=0.4, y=0.6, theta=0.1)],
        )
    finally:
        pub.close()
