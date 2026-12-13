export type CameraSource = number | "synthetic";
export type TagFamily = "36h11" | "25h9" | "16h5" | "36h10";

export interface CameraConfig {
  source: CameraSource;
  width: number;
  height: number;
  fps: number;
  stream_max_width: number | null;
  jpeg_quality: number;
  tag_family: TagFamily;
}

export interface CameraMetrics {
  source: CameraSource;
  status: "starting" | "running" | "error";
  error: string | null;
  width: number;
  height: number;
  fps: number;
  target_fps: number;
  fourcc: string;
  encode_ms: number;
  vision_ms: number;
  mjpeg_viewers: number;
  stream_max_width: number | null;
  jpeg_quality: number;
  tag_family: TagFamily;
  udp_port: number;
}

export interface TagDetection {
  id: number;
  role: "corner" | "bot" | "tag";
  corners: number[][];
  center: number[];
  bbox: number[];
}

export interface ArenaBox {
  corner_ids: number[];
  x_min: number;
  y_min: number;
  x_max: number;
  y_max: number;
  width_px: number;
  height_px: number;
  live: boolean;
}

export interface BoardInfo {
  calibrated: boolean;
  live: boolean;
  corner_ids: number[];
}

export interface MatchState {
  state: "idle" | "running" | "paused" | "finished";
  clock: number;
}

export interface BotPose {
  id: number;
  x: number;
  y: number;
  theta: number;
  conf: number;
  px: number | null;
  py: number | null;
}

export interface ObjectDetection {
  cls: string;
  x: number;
  y: number;
  pts: number;
  px: number | null;
  py: number | null;
}

export interface ArenaStateSnapshot {
  frame: number;
  t: number;
  camera: CameraMetrics;
  match: MatchState;
  board: BoardInfo;
  tags: TagDetection[];
  arena_box: ArenaBox | null;
  bots: BotPose[];
  objects: ObjectDetection[];
  zones: Array<Record<string, unknown>>;
}

export interface CameraSourceOption {
  id: CameraSource;
  label: string;
}

export interface CamerasResponse {
  active: CameraConfig;
  detected_macos: Array<{
    name: string;
    model_id: string;
    unique_id: string;
  }>;
  sources: CameraSourceOption[];
}
