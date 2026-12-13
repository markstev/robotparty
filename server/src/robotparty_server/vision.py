"""OpenCV AprilTag detection, cached 1<->3 corner calibration, and normalized board poses."""

from __future__ import annotations

from dataclasses import dataclass
import math
import time

import cv2
import numpy as np

from .state import ArenaBox, BoardInfo, BotPose, TagDetection, TagFamily

CORNER_TAG_IDS: tuple[int, int] = (1, 3)
ROBOT_TAG_IDS: tuple[int, int] = (10, 11)

TAG_FAMILY_MAP: dict[TagFamily, int] = {
    "36h11": cv2.aruco.DICT_APRILTAG_36h11,
    "25h9": cv2.aruco.DICT_APRILTAG_25h9,
    "16h5": cv2.aruco.DICT_APRILTAG_16h5,
    "36h10": cv2.aruco.DICT_APRILTAG_36h10,
}


@dataclass
class VisionResult:
    """Output of running AprilTag detection and board projection on a single frame."""

    tags: list[TagDetection]
    arena_box: ArenaBox | None
    bots: list[BotPose]
    board: BoardInfo
    vision_ms: float


class AprilTagDetector:
    """Detects AprilTags and projects robot tags (10, 11) into normalized [0, 1] board coords."""

    def __init__(
        self,
        family: TagFamily = "36h11",
        corner_ids: tuple[int, int] = CORNER_TAG_IDS,
        robot_ids: tuple[int, int] = ROBOT_TAG_IDS,
    ) -> None:
        self.family: TagFamily = family
        self.corner_ids = corner_ids
        self.robot_ids = robot_ids
        self._cached_corners: dict[int, list[float]] = {}

        dictionary = cv2.aruco.getPredefinedDictionary(TAG_FAMILY_MAP[family])
        params = cv2.aruco.DetectorParameters()
        params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        params.minMarkerPerimeterRate = 0.015
        params.adaptiveThreshWinSizeStep = 10
        self._detector = cv2.aruco.ArucoDetector(dictionary, params)

    def reset_calibration(self) -> None:
        """Clear cached corner locations (e.g. on camera or resolution change)."""
        self._cached_corners.clear()

    def _tag_role(self, tag_id: int) -> str:
        if tag_id in self.corner_ids:
            return "corner"
        if tag_id in self.robot_ids:
            return "bot"
        return "tag"

    def detect(self, bgr: np.ndarray) -> VisionResult:
        """Detect AprilTags in a BGR frame and compute board coordinates using corners 1 (LL) & 3 (UR)."""
        t0 = time.perf_counter()
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
        corners_list, ids, _ = self._detector.detectMarkers(gray)

        tags: list[TagDetection] = []
        by_id: dict[int, TagDetection] = {}

        if ids is not None and len(ids) > 0:
            for marker_corners, raw_id in zip(corners_list, ids.flatten().tolist()):
                tag_id = int(raw_id)
                pts = marker_corners.reshape(4, 2)
                corners_xy = [[round(float(x), 1), round(float(y), 1)] for x, y in pts]
                cx = float(pts[:, 0].mean())
                cy = float(pts[:, 1].mean())
                x_min = float(pts[:, 0].min())
                y_min = float(pts[:, 1].min())
                x_max = float(pts[:, 0].max())
                y_max = float(pts[:, 1].max())

                det = TagDetection(
                    id=tag_id,
                    role=self._tag_role(tag_id),  # type: ignore[arg-type]
                    corners=corners_xy,
                    center=[round(cx, 1), round(cy, 1)],
                    bbox=[round(x_min, 1), round(y_min, 1), round(x_max, 1), round(y_max, 1)],
                )
                tags.append(det)
                by_id[tag_id] = det

                if tag_id in self.corner_ids:
                    self._cached_corners[tag_id] = [cx, cy]

        tags.sort(key=lambda t: t.id)

        c_ll_id, c_ur_id = self.corner_ids
        live = (c_ll_id in by_id) and (c_ur_id in by_id)
        c_ll = self._cached_corners.get(c_ll_id)
        c_ur = self._cached_corners.get(c_ur_id)

        arena_box: ArenaBox | None = None
        bots: list[BotPose] = []

        if c_ll is not None and c_ur is not None:
            dx = c_ur[0] - c_ll[0]
            dy = c_ll[1] - c_ur[1]  # Corner 1 (lower-left) has larger image Y than corner 3 (upper-right)
            if abs(dx) >= 10.0 and abs(dy) >= 10.0:
                ax_min = round(min(c_ll[0], c_ur[0]), 1)
                ay_min = round(min(c_ll[1], c_ur[1]), 1)
                ax_max = round(max(c_ll[0], c_ur[0]), 1)
                ay_max = round(max(c_ll[1], c_ur[1]), 1)
                arena_box = ArenaBox(
                    corner_ids=[c_ll_id, c_ur_id],
                    x_min=ax_min,
                    y_min=ay_min,
                    x_max=ax_max,
                    y_max=ay_max,
                    width_px=round(ax_max - ax_min, 1),
                    height_px=round(ay_max - ay_min, 1),
                    live=live,
                )

                for tag in tags:
                    if tag.role != "bot":
                        continue
                    bx = (tag.center[0] - c_ll[0]) / dx
                    by = (c_ll[1] - tag.center[1]) / dy
                    vx = (tag.corners[1][0] - tag.corners[0][0]) / dx
                    vy = (tag.corners[0][1] - tag.corners[1][1]) / dy
                    theta = math.atan2(vy, vx)
                    bots.append(
                        BotPose(
                            id=tag.id,
                            x=round(bx, 4),
                            y=round(by, 4),
                            theta=round(theta, 3),
                            conf=1.0,
                            px=tag.center[0],
                            py=tag.center[1],
                        )
                    )

        board = BoardInfo(
            calibrated=arena_box is not None,
            live=live if arena_box is not None else False,
            corner_ids=[c_ll_id, c_ur_id],
        )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return VisionResult(
            tags=tags,
            arena_box=arena_box,
            bots=bots,
            board=board,
            vision_ms=round(elapsed_ms, 2),
        )
