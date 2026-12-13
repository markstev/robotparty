"""Pydantic state and configuration models for the arena server."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TagFamily = Literal["36h11", "25h9", "16h5", "36h10"]


class CameraConfig(BaseModel):
    """Active camera capture and stream encoding configuration."""

    source: int | Literal["synthetic"] = 0
    width: int = Field(default=1920, ge=160, le=3840)
    height: int = Field(default=1080, ge=120, le=2160)
    fps: int = Field(default=30, ge=1, le=120)
    stream_max_width: int | None = Field(default=1280, ge=160, le=3840)
    jpeg_quality: int = Field(default=80, ge=10, le=100)
    tag_family: TagFamily = "36h11"


class CameraConfigUpdate(BaseModel):
    """Partial update payload for POST /api/camera/config."""

    source: int | Literal["synthetic"] | None = None
    width: int | None = Field(default=None, ge=160, le=3840)
    height: int | None = Field(default=None, ge=120, le=2160)
    fps: int | None = Field(default=None, ge=1, le=120)
    stream_max_width: int | None = Field(default=None, ge=160, le=3840)
    jpeg_quality: int | None = Field(default=None, ge=10, le=100)
    tag_family: TagFamily | None = None


class CameraMetrics(BaseModel):
    """Live camera health, negotiated settings, and encoding metrics."""

    source: int | str
    status: Literal["starting", "running", "error"]
    error: str | None = None
    width: int = 0
    height: int = 0
    fps: float = 0.0
    target_fps: int = 30
    fourcc: str = "UNKNOWN"
    encode_ms: float = 0.0
    vision_ms: float = 0.0
    mjpeg_viewers: int = 0
    stream_max_width: int | None = 1280
    jpeg_quality: int = 80
    tag_family: TagFamily = "36h11"
    udp_port: int = 5000


class TagDetection(BaseModel):
    """Detected AprilTag in image pixel coordinates."""

    id: int
    role: Literal["corner", "bot", "tag"]
    corners: list[list[float]]
    center: list[float]
    bbox: list[float]


class ArenaBox(BaseModel):
    """Axis-aligned arena bounds derived from opposite corner tags 1 and 3."""

    corner_ids: list[int]
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    width_px: float
    height_px: float
    live: bool = True


class BoardInfo(BaseModel):
    """Board calibration status for normalized [0, 1] x [0, 1] coordinates."""

    calibrated: bool = False
    live: bool = False
    corner_ids: list[int] = Field(default_factory=lambda: [1, 3])


class MatchState(BaseModel):
    """Arena match clock and phase."""

    state: Literal["idle", "running", "paused", "finished"] = "idle"
    clock: float = 0.0


class BotPose(BaseModel):
    """Detected robot pose in arena meters and optional image pixels."""

    id: int
    x: float
    y: float
    theta: float
    conf: float = 1.0
    px: float | None = None
    py: float | None = None


class ObjectDetection(BaseModel):
    """Detected arena object in arena meters and optional image pixels."""

    cls: str
    x: float
    y: float
    pts: int = 1
    px: float | None = None
    py: float | None = None


class ArenaStateSnapshot(BaseModel):
    """Canonical arena state snapshot streamed over WebSocket."""

    frame: int
    t: float
    camera: CameraMetrics
    match: MatchState = Field(default_factory=MatchState)
    board: BoardInfo = Field(default_factory=BoardInfo)
    tags: list[TagDetection] = Field(default_factory=list)
    arena_box: ArenaBox | None = None
    bots: list[BotPose] = Field(default_factory=list)
    objects: list[ObjectDetection] = Field(default_factory=list)
    zones: list[dict] = Field(default_factory=list)
