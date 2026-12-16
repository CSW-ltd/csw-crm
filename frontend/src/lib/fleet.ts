/** Agent «Жами» varag'i ustunlari va birliklari (backend stats_tex.JAMI bilan bir xil tartibda). Vaqt — soniya. */
import type { YearValues } from "@/types";

export const JAMI_COLS: [string, "cnt" | "km" | "l" | "dur"][] = [["days", "cnt"], ["km", "km"], ["poligon", "cnt"], ["gaz", "cnt"], ["t_total", "dur"],
  ["t_motor", "dur"], ["t_move", "dur"], ["t_idle", "dur"], ["fuel", "l"], ["trip_time", "dur"], ["trip_km", "km"], ["trip_fuel", "l"],
  ["stop_n", "cnt"], ["stop_t", "dur"], ["speed_n", "cnt"], ["sp1", "cnt"], ["sp2", "cnt"], ["sp3", "cnt"], ["stuck", "cnt"]];
export const num0 = (v: number | null | undefined) => (v == null ? "—" : Math.round(v).toLocaleString("ru-RU"));
export const hmm = (s: number | null | undefined) => (s == null ? "—" : `${Math.floor(s / 3600).toLocaleString("ru-RU")}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`);
export const fmtCol = (v: number | null | undefined, u: string) => (v == null ? "—" : u === "dur" ? hmm(v) : u === "cnt" ? num0(v)
  : (Math.round(v * 10) / 10).toLocaleString("ru-RU"));
/** Yig'indi: qatnov ko'rsatkichlari — umumiydan poligonga bo'lib, turib qolgan — mashinalar soni. */
export function sumValues(rows: { values: YearValues }[]): YearValues {
  const s = Object.fromEntries(JAMI_COLS.map(([k]) => [k, rows.reduce((a, r) => a + (r.values[k] ?? 0), 0)])) as Record<string, number>;
  const p = s.poligon;
  return { ...s, trip_time: p ? s.t_total / p : null, trip_km: p ? s.km / p : null, trip_fuel: p ? s.fuel / p : null,
    stuck: rows.filter((r) => (r.values.stuck ?? 0) > 0).length };
}
