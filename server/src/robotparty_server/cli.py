"""CLI entrypoint for launching the RobotParty Arena Server."""

from __future__ import annotations

import argparse

import uvicorn

from .app import create_app
from .settings import load_camera_config
from .state import CameraConfig


def parse_camera_source(raw: str) -> int | str:
    """Parse --camera as integer device index or 'synthetic'."""
    value = raw.strip()
    if value.lower() == "synthetic":
        return "synthetic"
    try:
        return int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid --camera value '{raw}'. Use an integer index (e.g. 0) or 'synthetic'."
        ) from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="RobotParty Arena Camera & State Server")
    parser.add_argument(
        "--camera",
        type=parse_camera_source,
        default=None,
        help="Camera index (0, 1, ...) or 'synthetic' (default: last UI selection, or 0)",
    )
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP/WS bind port (default: 8000)")
    parser.add_argument("--udp-port", type=int, default=5000, help="UDP state broadcast port (default: 5000)")
    parser.add_argument("--width", type=int, default=1920, help="Capture width (default: 1920)")
    parser.add_argument("--height", type=int, default=1080, help="Capture height (default: 1080)")
    parser.add_argument("--fps", type=int, default=30, help="Target FPS (default: 30)")
    parser.add_argument(
        "--stream-max-width",
        type=int,
        default=1280,
        help="Max JPEG stream width in px (default: 1280, 0 for native)",
    )
    parser.add_argument(
        "--jpeg-quality",
        type=int,
        default=80,
        help="JPEG quality 10-100 (default: 80)",
    )

    args = parser.parse_args()
    stream_max_width = None if args.stream_max_width <= 0 else args.stream_max_width

    saved = load_camera_config() if args.camera is None else None
    if saved is not None:
        config = saved
    else:
        config = CameraConfig(
            source=0 if args.camera is None else args.camera,  # type: ignore[arg-type]
            width=args.width,
            height=args.height,
            fps=args.fps,
            stream_max_width=stream_max_width,
            jpeg_quality=args.jpeg_quality,
        )

    app = create_app(initial_config=config, udp_port=args.udp_port)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
