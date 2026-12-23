/** Geozona shaklining maydoni (m²) va uzunligi / perimetri (m) — taxminiy, mahalliy tekis proyeksiya (serverdagi `_metrics` bilan bir xil). */
import type { GzDraft } from "@/types";

export function zoneSize(z: Pick<GzDraft, "kind" | "coords" | "radius">): { area: number | null; length: number } {
  if (z.kind === "circle") { const r = z.radius ?? 0; return { area: Math.PI * r * r, length: 2 * Math.PI * r }; }
  const c = z.coords as number[][];
  if (c.length < 2) return { area: null, length: 0 };
  const lat0 = c.reduce((s, p) => s + p[1], 0) / c.length;
  const kx = 111_320 * Math.cos((lat0 * Math.PI) / 180), ky = 110_540;
  const xy = c.map((p) => [(p[0] - c[0][0]) * kx, (p[1] - c[0][1]) * ky]);
  let length = 0, a = 0;
  for (let i = 1; i < xy.length; i++) length += Math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1]);
  if (z.kind === "line") return { area: null, length };
  for (let i = 0; i < xy.length; i++) { const q = xy[(i + 1) % xy.length]; a += xy[i][0] * q[1] - q[0] * xy[i][1]; }
  return { area: Math.abs(a) / 2, length };
}
export const fmtArea = (m2: number) => (m2 >= 10_000 ? `${(m2 / 10_000).toFixed(2)} ga` : `${Math.round(m2).toLocaleString("ru-RU")} m²`);
export const fmtLen = (m: number) => (m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`);
export const sizeText = (z: Pick<GzDraft, "kind" | "coords" | "radius">) => { const s = zoneSize(z); return s.area != null ? fmtArea(s.area) : fmtLen(s.length); };
