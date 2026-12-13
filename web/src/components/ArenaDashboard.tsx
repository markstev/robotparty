"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CameraCanvasOverlay } from "@/components/CameraCanvasOverlay";
import type {
  ArenaStateSnapshot,
  CameraConfig,
  CamerasResponse,
  CameraSource,
  TagFamily,
} from "@/lib/types";

const RESOLUTION_PRESETS = [
  { label: "1920 × 1080 (1080p)", width: 1920, height: 1080 },
  { label: "1280 × 720 (720p)", width: 1280, height: 720 },
  { label: "640 × 480 (VGA)", width: 640, height: 480 },
];

const FPS_PRESETS = [15, 30, 60];
const TAG_FAMILIES: TagFamily[] = ["36h11", "25h9", "16h5", "36h10"];

function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(s / 60);
  const secs = s % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function ArenaDashboard() {
  const [serverUrl, setServerUrl] = useState<string>("");
  const [wsConnected, setWsConnected] = useState(false);
  const [snapshot, setSnapshot] = useState<ArenaStateSnapshot | null>(null);
  const [camerasInfo, setCamerasInfo] = useState<CamerasResponse | null>(null);
  const [streamNonce, setStreamNonce] = useState<number>(1);
  const [showGrid, setShowGrid] = useState<boolean>(true);
  const [applying, setApplying] = useState<boolean>(false);
  const [configError, setConfigError] = useState<string | null>(null);
  const [copiedUrl, setCopiedUrl] = useState<boolean>(false);

  const [draftConfig, setDraftConfig] = useState<CameraConfig>({
    source: 0,
    width: 1920,
    height: 1080,
    fps: 30,
    stream_max_width: 1280,
    jpeg_quality: 80,
    tag_family: "36h11",
  });

  useEffect(() => {
    const envUrl = process.env.NEXT_PUBLIC_SERVER_URL;
    if (envUrl && envUrl.trim().length > 0) {
      setServerUrl(envUrl.replace(/\/+$/, ""));
    } else {
      setServerUrl(`http://${window.location.hostname}:8000`);
    }
  }, []);

  const refreshCameras = useCallback(async (baseUrl: string) => {
    try {
      const resp = await fetch(`${baseUrl}/api/cameras`);
      if (!resp.ok) return;
      const data = (await resp.json()) as CamerasResponse;
      setCamerasInfo(data);
      setDraftConfig(data.active);
    } catch {
      // Server may still be starting; WS reconnect will handle state
    }
  }, []);

  useEffect(() => {
    if (!serverUrl) return;
    void refreshCameras(serverUrl);
  }, [serverUrl, refreshCameras]);

  useEffect(() => {
    if (!serverUrl) return;

    const wsUrl = serverUrl.replace(/^http/i, "ws") + "/ws/state";
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let closed = false;

    const connect = () => {
      if (closed) return;
      ws = new WebSocket(wsUrl);
      ws.onopen = () => {
        setWsConnected(true);
      };
      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data) as ArenaStateSnapshot;
          setSnapshot(data);
        } catch {
          // Ignore malformed frame messages
        }
      };
      ws.onclose = () => {
        setWsConnected(false);
        if (!closed) {
          reconnectTimer = setTimeout(connect, 1000);
        }
      };
      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();

    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [serverUrl]);

  const applyConfig = useCallback(
    async (patch: Partial<CameraConfig>, restartStream: boolean) => {
      if (!serverUrl) return;
      setApplying(true);
      setConfigError(null);
      try {
        const resp = await fetch(`${serverUrl}/api/camera/config`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(patch),
        });
        if (!resp.ok) {
          throw new Error(`Server returned HTTP ${resp.status}`);
        }
        const data = await resp.json();
        setDraftConfig(data.config as CameraConfig);
        if (restartStream) {
          setStreamNonce((n) => n + 1);
        }
      } catch (err) {
        setConfigError(
          err instanceof Error ? err.message : "Failed to update camera configuration"
        );
      } finally {
        setApplying(false);
      }
    },
    [serverUrl]
  );

  const camera = snapshot?.camera;

  // Keep UI controls aligned with the server's active feed unless user is mid-edit
  useEffect(() => {
    if (!camera || applying) return;
    setDraftConfig((prev) => ({
      ...prev,
      source: camera.source,
      fps: camera.target_fps,
      jpeg_quality: camera.jpeg_quality,
      tag_family: camera.tag_family,
      stream_max_width: camera.stream_max_width,
      ...(camera.status === "running" && camera.width > 0 && camera.height > 0
        ? { width: camera.width, height: camera.height }
        : {}),
    }));
  }, [camera, applying]);
  const rawStreamUrl = serverUrl
    ? `${serverUrl}/camera/raw.mjpg?v=${streamNonce}`
    : "";
  const copyableStreamUrl = serverUrl ? `${serverUrl}/camera/raw.mjpg` : "";
  const snapshotUrl = serverUrl ? `${serverUrl}/camera/snapshot.jpg` : "";

  const fpsWarning = useMemo(() => {
    if (!camera || camera.status !== "running") return false;
    return camera.fps > 0 && camera.fps < camera.target_fps * 0.75;
  }, [camera]);

  const selectedResValue = `${draftConfig.width}x${draftConfig.height}`;

  const sourceOptions = camerasInfo?.sources ?? [
    { id: "synthetic" as CameraSource, label: "Synthetic Test Pattern" },
    { id: 0 as CameraSource, label: "Camera 0" },
    { id: 1 as CameraSource, label: "Camera 1" },
    { id: 2 as CameraSource, label: "Camera 2" },
    { id: 3 as CameraSource, label: "Camera 3" },
  ];

  const handleCopyStreamUrl = async () => {
    if (!copyableStreamUrl) return;
    try {
      await navigator.clipboard.writeText(copyableStreamUrl);
      setCopiedUrl(true);
      setTimeout(() => setCopiedUrl(false), 1500);
    } catch {
      // Clipboard API unavailable in non-HTTPS contexts
    }
  };

  return (
    <div className="min-h-screen bg-[#090d14] text-slate-100">
      {/* Header Bar */}
      <header className="border-b border-slate-800 bg-slate-950/80 px-5 py-3 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500/20 font-mono text-sm font-bold text-sky-400 ring-1 ring-sky-500/40">
              RP
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-white">
                RobotParty Arena
              </h1>
              <p className="text-xs text-slate-400">
                Overhead Camera &amp; State Monitor
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {/* WebSocket Status */}
            <div className="flex items-center gap-2 rounded-full border border-slate-800 bg-slate-900 px-3 py-1 text-xs">
              <span
                className={`h-2 w-2 rounded-full ${
                  wsConnected ? "bg-emerald-400" : "bg-rose-500"
                }`}
              />
              <span className="font-medium text-slate-200">
                {wsConnected ? "Server Connected" : "Reconnecting…"}
              </span>
            </div>

            {/* Match Clock */}
            <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1">
              <span className="font-mono text-sm font-semibold text-white">
                {formatClock(snapshot?.match.clock ?? 0)}
              </span>
              <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-slate-300">
                {snapshot?.match.state ?? "idle"}
              </span>
            </div>

            <button
              type="button"
              onClick={() => setShowGrid((v) => !v)}
              className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                showGrid
                  ? "border-sky-500/50 bg-sky-500/15 text-sky-300"
                  : "border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800"
              }`}
            >
              {showGrid ? "Grid Overlay: ON" : "Grid Overlay: OFF"}
            </button>

            {snapshotUrl && (
              <a
                href={snapshotUrl}
                target="_blank"
                rel="noreferrer"
                className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-700"
              >
                Open Snapshot
              </a>
            )}
          </div>
        </div>
      </header>

      {/* Camera Control Toolbar */}
      <section className="border-b border-slate-800/80 bg-slate-900/40 px-5 py-3">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-end gap-4">
          <div className="flex flex-col gap-1 text-xs text-slate-400">
            <span>Camera Source</span>
            <div className="flex items-center gap-1.5">
              <select
                value={String(draftConfig.source)}
                onChange={(e) => {
                  const raw = e.target.value;
                  const source: CameraSource =
                    raw === "synthetic" ? "synthetic" : Number(raw);
                  setDraftConfig((prev) => ({ ...prev, source }));
                  void applyConfig({ source }, true);
                }}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white outline-none focus:border-sky-500"
              >
                {sourceOptions.map((opt) => (
                  <option key={String(opt.id)} value={String(opt.id)}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                title="Refresh camera list"
                onClick={() => serverUrl && void refreshCameras(serverUrl)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-300 transition hover:bg-slate-800 hover:text-white"
              >
                ↺
              </button>
            </div>
          </div>

          <label className="flex flex-col gap-1 text-xs text-slate-400">
            <span>Capture Resolution</span>
            <select
              value={selectedResValue}
              onChange={(e) => {
                const [w, h] = e.target.value.split("x").map(Number);
                setDraftConfig((prev) => ({ ...prev, width: w, height: h }));
                void applyConfig({ width: w, height: h }, true);
              }}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white outline-none focus:border-sky-500"
            >
              {RESOLUTION_PRESETS.map((res) => (
                <option key={res.label} value={`${res.width}x${res.height}`}>
                  {res.label}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-slate-400">
            <span>Target FPS</span>
            <select
              value={draftConfig.fps}
              onChange={(e) => {
                const fps = Number(e.target.value);
                setDraftConfig((prev) => ({ ...prev, fps }));
                void applyConfig({ fps }, false);
              }}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white outline-none focus:border-sky-500"
            >
              {FPS_PRESETS.map((fps) => (
                <option key={fps} value={fps}>
                  {fps} fps
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-slate-400">
            <span>Tag Family</span>
            <select
              value={draftConfig.tag_family}
              onChange={(e) => {
                const tag_family = e.target.value as TagFamily;
                setDraftConfig((prev) => ({ ...prev, tag_family }));
                void applyConfig({ tag_family }, false);
              }}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white outline-none focus:border-sky-500"
            >
              {TAG_FAMILIES.map((family) => (
                <option key={family} value={family}>
                  AprilTag {family}
                </option>
              ))}
            </select>
          </label>

          <label className="flex min-w-[180px] flex-col gap-1 text-xs text-slate-400">
            <span>JPEG Quality: {draftConfig.jpeg_quality}</span>
            <input
              type="range"
              min={50}
              max={95}
              step={5}
              value={draftConfig.jpeg_quality}
              onChange={(e) => {
                const jpeg_quality = Number(e.target.value);
                setDraftConfig((prev) => ({ ...prev, jpeg_quality }));
                void applyConfig({ jpeg_quality }, false);
              }}
              className="accent-sky-400"
            />
          </label>

          <button
            type="button"
            disabled={applying}
            onClick={() => void applyConfig({ source: draftConfig.source }, true)}
            className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:opacity-50"
          >
            {applying ? "Applying…" : "Reconnect Stream"}
          </button>

          {configError && (
            <span className="text-xs text-rose-400">{configError}</span>
          )}
        </div>
      </section>

      {/* Main Content */}
      <main className="mx-auto grid max-w-[1600px] grid-cols-1 gap-5 p-5 lg:grid-cols-[1fr_360px]">
        {/* Left: Video Feed + Canvas Overlay */}
        <section className="flex flex-col gap-3">
          <div className="relative overflow-hidden rounded-xl border border-slate-800 bg-black shadow-2xl">
            {camera?.status === "error" && (
              <div className="relative z-20 flex flex-wrap items-center justify-between gap-3 border-b border-rose-500/40 bg-rose-950/90 px-4 py-3 text-sm text-rose-100">
                <div>
                  <span className="font-semibold">Camera Error: </span>
                  <span>{camera.error}</span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setDraftConfig((prev) => ({ ...prev, source: "synthetic" }));
                    void applyConfig({ source: "synthetic" }, true);
                  }}
                  className="rounded-md bg-rose-500 px-3 py-1 text-xs font-semibold text-white hover:bg-rose-400"
                >
                  Switch to Synthetic
                </button>
              </div>
            )}

            <div className="relative flex aspect-video w-full items-center justify-center bg-slate-950">
              {rawStreamUrl && camera?.status !== "error" ? (
                <>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={rawStreamUrl}
                    alt="Live overhead camera feed"
                    className="h-full w-full object-contain"
                  />
                  <CameraCanvasOverlay
                    imageWidth={camera?.width || draftConfig.width}
                    imageHeight={camera?.height || draftConfig.height}
                    showGrid={showGrid}
                    tags={snapshot?.tags ?? []}
                    arenaBox={snapshot?.arena_box ?? null}
                    bots={snapshot?.bots ?? []}
                    objects={snapshot?.objects ?? []}
                  />
                </>
              ) : (
                <div className="p-8 text-center text-sm text-slate-400">
                  {camera?.status === "error"
                    ? "Select another camera index above or switch to Synthetic Test Pattern."
                    : "Waiting for camera stream…"}
                </div>
              )}
            </div>
          </div>
        </section>

        {/* Right: Diagnostics & Text Coordinates */}
        <aside className="flex flex-col gap-4">
          {/* Camera Diagnostics */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-white">
                Camera Diagnostics
              </h2>
              <span
                className={`rounded-full px-2 py-0.5 font-mono text-[11px] uppercase ${
                  camera?.status === "running"
                    ? "bg-emerald-500/15 text-emerald-300"
                    : camera?.status === "error"
                    ? "bg-rose-500/15 text-rose-300"
                    : "bg-amber-500/15 text-amber-300"
                }`}
              >
                {camera?.status ?? "connecting"}
              </span>
            </div>

            <dl className="grid grid-cols-2 gap-y-2.5 text-xs">
              <dt className="text-slate-400">Capture FPS</dt>
              <dd
                className={`text-right font-mono font-semibold ${
                  fpsWarning ? "text-amber-400" : "text-emerald-300"
                }`}
              >
                {camera ? `${camera.fps.toFixed(1)} / ${camera.target_fps}` : "—"}
              </dd>

              <dt className="text-slate-400">Negotiated Res</dt>
              <dd className="text-right font-mono text-slate-100">
                {camera && camera.width > 0
                  ? `${camera.width} × ${camera.height}`
                  : "—"}
              </dd>

              <dt className="text-slate-400">FourCC</dt>
              <dd className="text-right font-mono text-slate-100">
                {camera?.fourcc ?? "—"}
              </dd>

              <dt className="text-slate-400">JPEG Encode</dt>
              <dd className="text-right font-mono text-slate-100">
                {camera ? `${camera.encode_ms.toFixed(2)} ms` : "—"}
              </dd>

              <dt className="text-slate-400">Vision Time</dt>
              <dd className="text-right font-mono text-slate-100">
                {camera ? `${camera.vision_ms.toFixed(1)} ms` : "—"}
              </dd>

              <dt className="text-slate-400">Frame #</dt>
              <dd className="text-right font-mono text-slate-100">
                {snapshot?.frame ?? 0}
              </dd>

              <dt className="text-slate-400">Active Feed</dt>
              <dd className="text-right font-mono text-slate-100">
                {camera
                  ? camera.source === "synthetic"
                    ? "Synthetic"
                    : `Camera ${camera.source}`
                  : "—"}
              </dd>

              <dt className="text-slate-400">UDP Broadcast</dt>
              <dd className="text-right font-mono text-slate-100">
                {camera ? `:${camera.udp_port}` : "—"}
              </dd>

              <dt className="text-slate-400">MJPEG Viewers</dt>
              <dd className="text-right font-mono text-slate-100">
                {camera?.mjpeg_viewers ?? 0}
              </dd>
            </dl>

            {fpsWarning && (
              <p className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-200">
                Capture FPS is well below target. Check USB bandwidth or whether the
                camera fell back from MJPG to uncompressed YUYV.
              </p>
            )}

            {copyableStreamUrl && (
              <div className="mt-4 border-t border-slate-800 pt-3">
                <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
                  <span>Raw MJPEG URL (OpenCV / Browser)</span>
                  <button
                    type="button"
                    onClick={() => void handleCopyStreamUrl()}
                    className="text-sky-400 hover:text-sky-300"
                  >
                    {copiedUrl ? "Copied!" : "Copy"}
                  </button>
                </div>
                <code className="block truncate rounded bg-slate-950 px-2 py-1 font-mono text-[11px] text-slate-300">
                  {copyableStreamUrl}
                </code>
              </div>
            )}
          </div>

          {/* Game State & Coordinates */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-white">
                Game State (Board)
              </h2>
              <span
                className={`rounded-full px-2 py-0.5 font-mono text-[10px] uppercase ${
                  snapshot?.board?.calibrated
                    ? snapshot.board.live
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-sky-500/15 text-sky-300"
                    : "bg-amber-500/15 text-amber-300"
                }`}
              >
                {snapshot?.board?.calibrated
                  ? snapshot.board.live
                    ? "1↔3 Live"
                    : "1↔3 Cached"
                  : "Uncalibrated"}
              </span>
            </div>

            {/* Robots on Field (Tags 10 & 11) */}
            {snapshot && snapshot.bots.length > 0 ? (
              <table className="mb-4 w-full text-left font-mono text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-1">Bot</th>
                    <th className="py-1">X (0–1)</th>
                    <th className="py-1">Y (0–1)</th>
                    <th className="py-1 text-right">θ (rad)</th>
                  </tr>
                </thead>
                <tbody>
                  {snapshot.bots.map((bot) => (
                    <tr key={bot.id} className="border-b border-slate-800/50">
                      <td className="py-1.5 font-semibold text-emerald-300">
                        #{bot.id}
                      </td>
                      <td className="py-1.5">{bot.x.toFixed(3)}</td>
                      <td className="py-1.5">{bot.y.toFixed(3)}</td>
                      <td className="py-1.5 text-right text-slate-300">
                        {bot.theta.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="mb-4 rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs text-slate-400">
                {snapshot?.board?.calibrated
                  ? "Board calibrated (1↔3). Place tag #10 or #11 on the field to track its board (x, y)."
                  : "Show corner tags #1 (lower-left) and #3 (upper-right) to calibrate board (0–1) coordinates."}
              </p>
            )}

            {/* Arena Bounds (Corner Tags 1 <-> 3) */}
            {snapshot?.arena_box ? (
              <div className="mb-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs">
                <div className="flex items-center justify-between font-semibold text-emerald-300">
                  <span>
                    Arena Bounds (1 ↔ 3{snapshot.arena_box.live ? "" : " cached"})
                  </span>
                  <span className="font-mono">
                    {Math.round(snapshot.arena_box.width_px)} ×{" "}
                    {Math.round(snapshot.arena_box.height_px)} px
                  </span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-emerald-200/80">
                  ({Math.round(snapshot.arena_box.x_min)},{" "}
                  {Math.round(snapshot.arena_box.y_min)}) → (
                  {Math.round(snapshot.arena_box.x_max)},{" "}
                  {Math.round(snapshot.arena_box.y_max)})
                </div>
              </div>
            ) : (
              <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-xs text-amber-200">
                {(() => {
                  const found = new Set((snapshot?.tags ?? []).map((t) => t.id));
                  const missing = [1, 3].filter((id) => !found.has(id));
                  return missing.length === 2
                    ? "Arena Bounds (1 ↔ 3): waiting for corner tags #1 and #3"
                    : `Arena Bounds (1 ↔ 3): waiting for corner tag #${missing[0]}`;
                })()}
              </div>
            )}

            {/* Detected AprilTags */}
            {snapshot && snapshot.tags.length > 0 ? (
              <table className="w-full text-left font-mono text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-1">Tag</th>
                    <th className="py-1">Role</th>
                    <th className="py-1">Center (px)</th>
                    <th className="py-1 text-right">Box</th>
                  </tr>
                </thead>
                <tbody>
                  {snapshot.tags.map((tag) => {
                    const wPx = Math.round(tag.bbox[2] - tag.bbox[0]);
                    const hPx = Math.round(tag.bbox[3] - tag.bbox[1]);
                    return (
                      <tr key={tag.id} className="border-b border-slate-800/50">
                        <td
                          className={`py-1.5 font-semibold ${
                            tag.role === "corner"
                              ? "text-sky-300"
                              : tag.role === "bot"
                              ? "text-emerald-300"
                              : "text-lime-300"
                          }`}
                        >
                          #{tag.id}
                        </td>
                        <td className="py-1.5 text-slate-300">{tag.role}</td>
                        <td className="py-1.5">
                          {Math.round(tag.center[0])},{" "}
                          {Math.round(tag.center[1])}
                        </td>
                        <td className="py-1.5 text-right text-slate-400">
                          {wPx}×{hPx}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              <p className="text-xs leading-relaxed text-slate-400">
                No AprilTags detected in view (looking for {draftConfig.tag_family}).
              </p>
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}
