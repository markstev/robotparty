"""UDP publisher broadcasting compact board and robot state to local and LAN clients."""

from __future__ import annotations

import json
import socket

from .state import BoardInfo, BotPose, MatchState, ObjectDetection


class UdpStatePublisher:
    """Publishes canonical arena state JSON over UDP on each captured frame."""

    def __init__(self, port: int = 5000, enabled: bool = True) -> None:
        self.port = port
        self.enabled = enabled
        self._sock: socket.socket | None = None
        if enabled:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.setblocking(False)
            self._sock = sock

    def build_payload(
        self,
        frame_id: int,
        t: float,
        match: MatchState,
        board: BoardInfo,
        bots: list[BotPose],
        objects: list[ObjectDetection] | None = None,
        zones: list[dict] | None = None,
    ) -> bytes:
        """Serialize compact board state JSON suitable for a single UDP datagram."""
        msg = {
            "t": round(t, 3),
            "frame": frame_id,
            "match": match.model_dump(),
            "board": board.model_dump(),
            "bots": [b.model_dump() for b in bots],
            "objects": [o.model_dump() for o in (objects or [])],
            "zones": zones or [],
        }
        return json.dumps(msg, separators=(",", ":")).encode("utf-8")

    def publish_state(
        self,
        frame_id: int,
        t: float,
        match: MatchState,
        board: BoardInfo,
        bots: list[BotPose],
        objects: list[ObjectDetection] | None = None,
        zones: list[dict] | None = None,
    ) -> None:
        """Send board state to localhost and LAN broadcast; never raises on transient OS errors."""
        if not self.enabled or self._sock is None:
            return
        payload = self.build_payload(
            frame_id=frame_id,
            t=t,
            match=match,
            board=board,
            bots=bots,
            objects=objects,
            zones=zones,
        )
        for target in (("127.0.0.1", self.port), ("255.255.255.255", self.port)):
            try:
                self._sock.sendto(payload, target)
            except OSError:
                pass

    def close(self) -> None:
        """Close the underlying UDP socket."""
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None
