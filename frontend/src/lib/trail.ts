import type { Trail } from "@/types";

export interface TrailView extends Trail { color: string }
export const TRACE_COLORS = ["#2563eb", "#db2777", "#059669", "#d97706", "#7c3aed", "#0891b2", "#65a30d", "#be123c", "#4338ca", "#78350f"];
/** ≤30 · 31–50 · 51–chegara · chegaradan yuqori */
export const SPEED_COLORS = ["#2563eb", "#16a34a", "#f59e0b", "#dc2626"];
export const speedBand = (v: number, limit: number) => (v > limit ? 3 : v > 50 ? 2 : v > 30 ? 1 : 0);
const TZ = 5 * 3600;  // Toshkent
/** kun boshidan soniya */
export const secOfDay = (ts: number) => (ts + TZ) % 86400;
const two = (n: number) => String(n).padStart(2, "0");
export const hms = (s: number) => `${two(Math.floor(s / 3600))}:${two(Math.floor((s % 3600) / 60))}:${two(Math.floor(s % 60))}`;
export const clock = (ts: number) => hms(secOfDay(ts)).slice(0, 5);
/** 1:05:30 yoki 12:30 (daqiqa:soniya) o'rniga — «1 soat 5 daq» i18n'siz qisqa: 1:05 */
export const dur = (s: number) => `${Math.floor(s / 3600)}:${two(Math.floor((s % 3600) / 60))}`;
/** epoch → Toshkent vaqti «2026-12-23T08:00» */
export const localIso = (ts: number) => new Date((ts + TZ) * 1000).toISOString().slice(0, 16);
/** Toshkent vaqti bo'yicha kun (YYYY-MM-DD), ±n kun */
export const dayAt = (n = 0) => new Date(Date.now() + TZ * 1000 + n * 86400_000).toISOString().slice(0, 10);

/** O'ynatish vaqtidagi joy: nuqtalar orasida silliq; signal yo'q oraliqda — oxirgi ma'lum joyda. */
export function posAt(v: Trail, sec: number): { lat: number; lng: number; speed: number; lost: boolean } | null {
  const p = v.points;
  if (!p.length) return null;
  const t = p[0][3] - secOfDay(p[0][3]) + sec;
  if (t <= p[0][3]) return { lat: p[0][0], lng: p[0][1], speed: 0, lost: false };
  let lo = 0, hi = p.length - 1;
  if (t >= p[hi][3]) return { lat: p[hi][0], lng: p[hi][1], speed: 0, lost: false };
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (p[m][3] <= t) lo = m; else hi = m; }
  const a = p[lo], b = p[hi];
  if (v.gaps.some((g) => g.t0 === a[3])) return { lat: a[0], lng: a[1], speed: 0, lost: true };
  const k = (t - a[3]) / Math.max(1, b[3] - a[3]);
  return { lat: a[0] + (b[0] - a[0]) * k, lng: a[1] + (b[1] - a[1]) * k, speed: a[2], lost: false };
}
