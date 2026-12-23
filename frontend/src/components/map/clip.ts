/** Xarita faqat hudud ichida (M, 2026-12-23): tuman chegaralari va «kesilgan» plitka qatlami.
 *
 * Plitka (bo'lak) uch xil: tashqarida — umuman so'ralmaydi; to'liq ichida — oddiy rasm; chegaraga (BUFFER_M zaxira bilan) tegadi —
 * canvas'da chiziladi: chegaradan BUFFER_M gacha asta so'nadi (fade), undan narisi bo'sh. Hisob — normallashgan Merkator [0..1] koordinatalarida (bir marta), har zumda bir xil. */
import { useEffect, useState } from "react";
import L from "leaflet";
import { api } from "@/api/client";

export const BUFFER_M = 500;
const EARTH = 40075016.686;
type Pt = [number, number];
export interface Area { district_id: number; name: string | null; source: "shape" | "mahalla"; rings: Pt[][] }
interface Boundaries { items: Area[]; missing: { id: number; name: string }[] }
/** missing — chegarasi ham, mahallasi ham yo'q tumanlar nomi (ular joyida xarita bo'sh) */
export interface Clip { key: string; rings: Pt[][]; buf: number; areas: Area[]; missing: string[]; bounds: L.LatLngBounds }

const merc = ([lat, lng]: Pt): Pt => {
  const s = Math.sin((Math.max(-85, Math.min(85, lat)) * Math.PI) / 180);
  return [(lng + 180) / 360, 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)];
};

export function makeClip(key: string, areas: Area[], missing: string[]): Clip {
  const latlngs = areas.flatMap((a) => a.rings);
  const bounds = L.latLngBounds(latlngs.flat());
  const buf = BUFFER_M / (EARTH * Math.cos((bounds.getCenter().lat * Math.PI) / 180));
  return { key, areas, missing, rings: latlngs.map((r) => r.map(merc)), buf, bounds };
}

function inRing(x: number, y: number, r: Pt[]): boolean {
  let c = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++)
    if (r[i][1] > y !== r[j][1] > y && x < ((r[j][0] - r[i][0]) * (y - r[i][1])) / (r[j][1] - r[i][1]) + r[i][0]) c = !c;
  return c;
}

/** Kesma to'rtburchakni kesib o'tadimi (Liang–Barsky). */
function hits(a: Pt, b: Pt, x0: number, y0: number, x1: number, y1: number): boolean {
  let t0 = 0, t1 = 1;
  const dx = b[0] - a[0], dy = b[1] - a[1];
  for (const [p, q] of [[-dx, a[0] - x0], [dx, x1 - a[0]], [-dy, a[1] - y0], [dy, y1 - a[1]]]) {
    if (p === 0) { if (q < 0) return false; continue; }
    const r = q / p;
    if (p < 0) { if (r > t1) return false; if (r > t0) t0 = r; } else { if (r < t0) return false; if (r < t1) t1 = r; }
  }
  return true;
}

export function tileState(c: Clip, z: number, tx: number, ty: number): "in" | "out" | "edge" {
  const n = 2 ** z, x0 = tx / n - c.buf, y0 = ty / n - c.buf, x1 = (tx + 1) / n + c.buf, y1 = (ty + 1) / n + c.buf;
  let inside = false;
  for (const r of c.rings) {
    if (inRing((tx + 0.5) / n, (ty + 0.5) / n, r)) inside = true;
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) if (hits(r[j], r[i], x0, y0, x1, y1)) return "edge";
  }
  return inside ? "in" : "out";
}

/** Nuqta hududda (zaxira bilan) — nol o'lchamli «plitka» sifatida tekshiriladi. */
export function insideClip(c: Clip, lat: number, lng: number): boolean {
  const [x, y] = merc([lat, lng]);
  return c.rings.some((r) => inRing(x, y, r) || r.some((p, i) => hits(r[(i || r.length) - 1], p, x - c.buf, y - c.buf, x + c.buf, y + c.buf)));
}

type Internal = { _isValidTile(c: L.Coords): boolean };
const base = L.TileLayer.prototype as unknown as Internal & { createTile(c: L.Coords, done: L.DoneCallback): HTMLElement };

const FADE = 10;
/** Niqob: hudud ichida — to'liq, chegaradan tashqariga BUFFER_M gacha pog'onama-pog'ona so'nadi. Halqalar alohida chiziladi —
 * ustma-ust mahallalar bir-birini o'chirmaydi va qo'shni chegaralarda chok qolmaydi. */
function fadeMask(g: CanvasRenderingContext2D, clip: Clip, c: L.Coords) {
  const n = 2 ** c.z, px = clip.buf * n * 256;
  const paths = clip.rings.map((r) => {
    const p = new Path2D();
    r.forEach((q, i) => { const x = (q[0] * n - c.x) * 256, y = (q[1] * n - c.y) * 256; if (i) p.lineTo(x, y); else p.moveTo(x, y); });
    p.closePath();
    return p;
  });
  const tmp = document.createElement("canvas");
  tmp.width = tmp.height = 256;
  const t = tmp.getContext("2d")!;
  t.lineJoin = "round";
  const steps = Math.max(1, Math.min(FADE, Math.ceil(px)));
  g.globalCompositeOperation = "lighter";
  g.globalAlpha = 1 / steps;
  for (let k = 1; k <= steps; k++) {
    t.clearRect(0, 0, 256, 256);
    t.lineWidth = Math.max(1, (2 * px * k) / steps);
    for (const p of paths) { t.fill(p); t.stroke(p); }
    g.drawImage(tmp, 0, 0);
  }
  g.globalAlpha = 1;
}

/** clip bo'lmasa — oddiy TileLayer. */
export function tileLayer(url: string, options: L.TileLayerOptions, clip: Clip | null): L.TileLayer {
  if (!clip) return L.tileLayer(url, options);
  const seen = new Map<string, ReturnType<typeof tileState>>();
  const state = (c: L.Coords) => {
    const k = `${c.z}:${c.x}:${c.y}`;
    let s = seen.get(k);
    if (!s) { s = tileState(clip, c.z, c.x, c.y); seen.set(k, s); }
    return s;
  };
  const layer = L.tileLayer(url, options);
  Object.assign(layer, {
    _isValidTile(this: L.TileLayer, c: L.Coords) {
      return base._isValidTile.call(this, c) && state({ x: c.x, y: c.y, z: (this as unknown as { _tileZoom: number })._tileZoom } as L.Coords) !== "out";
    },
    createTile(this: L.TileLayer, c: L.Coords, done: L.DoneCallback) {
      if (state(c) !== "edge") return base.createTile.call(this, c, done);
      const cv = document.createElement("canvas");
      cv.width = cv.height = 256;
      const img = new Image();
      img.onload = () => {
        const g = cv.getContext("2d")!;
        fadeMask(g, clip, c);
        g.globalCompositeOperation = "source-in";
        g.drawImage(img, 0, 0, 256, 256);
        done(undefined, cv);
      };
      img.onerror = () => done(new Error("tile"), cv);
      img.src = this.getTileUrl(c);
      return cv;
    },
  });
  return layer;
}

// --- chegaralar (sahifalar orasida umumiy kesh) ---
const TTL = 10 * 60_000;
const cache = new Map<string, { at: number; p: Promise<Clip | null> }>();
/** Tuman chizmasi o'zgarganda (Geozonalar › «Chizmani belgilash») */
export const resetBoundaries = () => cache.clear();

function load(key: string): Promise<Clip | null> {
  const old = cache.get(key);
  if (old && Date.now() - old.at < TTL) return old.p;
  const p = api.get<Boundaries>("/maps/boundaries", { params: { districts: key === "all" ? undefined : key } })
    // birorta ham chegara yo'q bo'lsagina — to'liq xarita
    .then(({ data }) => (data.items.length
      ? makeClip(`${key}:${data.items.map((i) => `${i.source}${i.rings.length}`).join()}`, data.items, data.missing.map((m) => m.name)) : null))
    .catch(() => { cache.delete(key); return null; });
  cache.set(key, { at: Date.now(), p });
  return p;
}

/** districts: ro'yxat — shu tumanlar; undefined — xodimning barcha tumanlari; null — kesilmaydi. Natija: undefined — hali yuklanmoqda. */
export function useClip(districts: number[] | null | undefined): Clip | null | undefined {
  const key = districts === null ? "" : districts?.length ? [...districts].sort((a, b) => a - b).join(",") : "all";
  const [got, setGot] = useState<{ key: string; clip: Clip | null }>();
  useEffect(() => {
    if (!key) return;
    let on = true;
    load(key).then((clip) => { if (on) setGot({ key, clip }); });
    return () => { on = false; };
  }, [key]);
  return !key ? null : got?.key === key ? got.clip : undefined;
}
