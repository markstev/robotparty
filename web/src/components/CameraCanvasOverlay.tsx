"use client";

import { useEffect, useRef } from "react";
import type { ArenaBox, BotPose, ObjectDetection, TagDetection } from "@/lib/types";

interface CameraCanvasOverlayProps {
  imageWidth: number;
  imageHeight: number;
  showGrid: boolean;
  tags: TagDetection[];
  arenaBox: ArenaBox | null;
  bots: BotPose[];
  objects: ObjectDetection[];
}

function clamp(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val));
}

export function CameraCanvasOverlay({
  imageWidth,
  imageHeight,
  showGrid,
  tags,
  arenaBox,
  bots,
  objects,
}: CameraCanvasOverlayProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const redraw = () => {
      const rect = canvas.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) return;

      const dpr = window.devicePixelRatio || 1;
      const targetW = Math.round(rect.width * dpr);
      const targetH = Math.round(rect.height * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }

      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, rect.width, rect.height);

      const w = rect.width;
      const h = rect.height;
      const srcW = imageWidth > 0 ? imageWidth : w;
      const srcH = imageHeight > 0 ? imageHeight : h;

      // Exact object-contain letterbox mapping
      const scale = Math.min(w / srcW, h / srcH);
      const drawW = srcW * scale;
      const drawH = srcH * scale;
      const offsetX = (w - drawW) / 2;
      const offsetY = (h - drawH) / 2;
      const toX = (px: number) => offsetX + px * scale;
      const toY = (py: number) => offsetY + py * scale;

      if (showGrid) {
        ctx.strokeStyle = "rgba(56, 189, 248, 0.25)";
        ctx.lineWidth = 1;
        for (let i = 1; i < 3; i++) {
          const x = offsetX + (drawW * i) / 3;
          const y = offsetY + (drawH * i) / 3;
          ctx.beginPath();
          ctx.moveTo(x, offsetY);
          ctx.lineTo(x, offsetY + drawH);
          ctx.stroke();

          ctx.beginPath();
          ctx.moveTo(offsetX, y);
          ctx.lineTo(offsetX + drawW, y);
          ctx.stroke();
        }

        const midX = offsetX + drawW / 2;
        const midY = offsetY + drawH / 2;
        ctx.strokeStyle = "rgba(250, 204, 21, 0.55)";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(midX - 18, midY);
        ctx.lineTo(midX + 18, midY);
        ctx.moveTo(midX, midY - 18);
        ctx.lineTo(midX, midY + 18);
        ctx.stroke();
      }

      // Arena bounding box spanning opposite corner tags 1 and 3
      if (arenaBox) {
        const ax = toX(arenaBox.x_min);
        const ay = toY(arenaBox.y_min);
        const aw = arenaBox.width_px * scale;
        const ah = arenaBox.height_px * scale;

        ctx.fillStyle = "rgba(16, 185, 129, 0.09)";
        ctx.fillRect(ax, ay, aw, ah);

        ctx.save();
        ctx.strokeStyle = "#34d399";
        ctx.lineWidth = 2.5;
        ctx.setLineDash([8, 6]);
        ctx.strokeRect(ax, ay, aw, ah);
        ctx.restore();

        const arenaLabel = `ARENA (1 ↔ 3${arenaBox.live ? "" : " cached"})  ${Math.round(arenaBox.width_px)}×${Math.round(arenaBox.height_px)} px`;
        ctx.font = "600 12px ui-monospace, monospace";
        const padX = 8;
        const pillW = ctx.measureText(arenaLabel).width + padX * 2;
        const pillX = clamp(ax, 4, Math.max(4, w - pillW - 4));
        const pillY = clamp(ay - 22, 4, Math.max(4, h - 22));
        ctx.fillStyle = "rgba(6, 78, 59, 0.9)";
        ctx.fillRect(pillX, pillY, pillW, 20);
        ctx.strokeStyle = "rgba(52, 211, 153, 0.7)";
        ctx.lineWidth = 1;
        ctx.strokeRect(pillX, pillY, pillW, 20);
        ctx.fillStyle = "#d1fae5";
        ctx.fillText(arenaLabel, pillX + padX, pillY + 14);

        // Origin (0, 0) at lower-left (Tag 1) and (1, 1) at upper-right (Tag 3)
        ctx.font = "600 10px ui-monospace, monospace";
        ctx.fillStyle = "#6ee7b7";
        ctx.fillText("(0, 0)", clamp(ax + 4, 4, w - 40), clamp(ay + ah - 6, 14, h - 4));
        ctx.fillText("(1, 1)", clamp(ax + aw - 38, 4, w - 40), clamp(ay + 14, 14, h - 4));
      }

      // Detected AprilTags
      for (const tag of tags) {
        const isCorner = tag.role === "corner";
        const isBot = tag.role === "bot";
        const boxColor = isCorner ? "#38bdf8" : isBot ? "#34d399" : "#a3e635";
        const textColor = isCorner ? "#bae6fd" : isBot ? "#d1fae5" : "#ecfccb";

        // Axis-aligned bounding box
        if (tag.bbox.length === 4) {
          const [bx0, by0, bx1, by1] = tag.bbox;
          const rx = toX(bx0);
          const ry = toY(by0);
          const rw = (bx1 - bx0) * scale;
          const rh = (by1 - by0) * scale;
          ctx.save();
          ctx.strokeStyle = boxColor;
          ctx.lineWidth = 1.5;
          ctx.setLineDash([4, 4]);
          ctx.strokeRect(rx, ry, rw, rh);
          ctx.restore();
        }

        // Exact 4-corner polygon
        if (tag.corners.length === 4) {
          ctx.strokeStyle = boxColor;
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          tag.corners.forEach(([px, py], idx) => {
            const cx = toX(px);
            const cy = toY(py);
            if (idx === 0) ctx.moveTo(cx, cy);
            else ctx.lineTo(cx, cy);
          });
          ctx.closePath();
          ctx.stroke();

          // Highlight corner 0 (tag orientation reference)
          const [c0x, c0y] = tag.corners[0];
          ctx.fillStyle = "#facc15";
          ctx.beginPath();
          ctx.arc(toX(c0x), toY(c0y), 3.5, 0, Math.PI * 2);
          ctx.fill();
        }

        // Center dot + clamped coordinate pill
        if (tag.center.length === 2 && tag.bbox.length === 4) {
          const [cxRaw, cyRaw] = tag.center;
          const cx = toX(cxRaw);
          const cy = toY(cyRaw);

          ctx.fillStyle = boxColor;
          ctx.beginPath();
          ctx.arc(cx, cy, 3.5, 0, Math.PI * 2);
          ctx.fill();

          const prefix = isCorner ? "Corner" : isBot ? "Bot" : "Tag";
          const label = `${prefix} #${tag.id} (${Math.round(cxRaw)}, ${Math.round(cyRaw)})`;
          ctx.font = "600 11px ui-monospace, monospace";
          const padX = 6;
          const pillW = ctx.measureText(label).width + padX * 2;
          const pillX = clamp(toX(tag.bbox[0]), 4, Math.max(4, w - pillW - 4));
          const preferredY = toY(tag.bbox[3]) + 4;
          const fallbackY = toY(tag.bbox[1]) - 22;
          const pillY =
            preferredY + 18 <= h - 4
              ? preferredY
              : clamp(fallbackY, 4, Math.max(4, h - 22));

          ctx.fillStyle = "rgba(9, 13, 20, 0.88)";
          ctx.fillRect(pillX, pillY, pillW, 18);
          ctx.strokeStyle = boxColor;
          ctx.lineWidth = 1;
          ctx.strokeRect(pillX, pillY, pillW, 18);
          ctx.fillStyle = textColor;
          ctx.fillText(label, pillX + padX, pillY + 13);
        }
      }

      for (const obj of objects) {
        if (obj.px === null || obj.py === null) continue;
        const cx = toX(obj.px);
        const cy = toY(obj.py);

        ctx.fillStyle = "rgba(251, 146, 60, 0.9)";
        ctx.beginPath();
        ctx.arc(cx, cy, 6, 0, Math.PI * 2);
        ctx.fill();

        ctx.font = "11px ui-monospace, monospace";
        ctx.fillStyle = "#fed7aa";
        ctx.fillText(
          `${obj.cls} (${obj.x.toFixed(2)}, ${obj.y.toFixed(2)})`,
          cx + 9,
          cy + 4
        );
      }

      for (const bot of bots) {
        if (bot.px === null || bot.py === null) continue;
        const cx = toX(bot.px);
        const cy = toY(bot.py);

        ctx.strokeStyle = "#34d399";
        ctx.fillStyle = "rgba(16, 185, 129, 0.22)";
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.arc(cx, cy, 20, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();

        // Heading vector (arena +Y points upward on screen)
        const hx = cx + Math.cos(bot.theta) * 28;
        const hy = cy - Math.sin(bot.theta) * 28;
        ctx.strokeStyle = "#facc15";
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(hx, hy);
        ctx.stroke();

        const label = `Bot #${bot.id}  (${bot.x.toFixed(2)}, ${bot.y.toFixed(2)})`;
        ctx.font = "700 12px ui-monospace, monospace";
        const padX = 7;
        const pillW = ctx.measureText(label).width + padX * 2;
        const pillX = clamp(cx + 22, 4, Math.max(4, w - pillW - 4));
        const pillY = clamp(cy - 24, 4, Math.max(4, h - 22));
        ctx.fillStyle = "rgba(6, 78, 59, 0.92)";
        ctx.fillRect(pillX, pillY, pillW, 20);
        ctx.strokeStyle = "#34d399";
        ctx.lineWidth = 1;
        ctx.strokeRect(pillX, pillY, pillW, 20);
        ctx.fillStyle = "#ecfdf5";
        ctx.fillText(label, pillX + padX, pillY + 14);
      }

      ctx.restore();
    };

    redraw();
    const observer = new ResizeObserver(redraw);
    observer.observe(canvas);
    return () => observer.disconnect();
  }, [imageWidth, imageHeight, showGrid, tags, arenaBox, bots, objects]);

  return (
    <canvas
      ref={canvasRef}
      className="pointer-events-none absolute inset-0 h-full w-full"
    />
  );
}
