/** GPS «kitob» davri: Hafta ‹ › (standart — joriy hafta) yoki Oy — Qamrov kitobi va Texnika paneli uchun yagona. */
import { useMemo, useState } from "react";
import { IconButton, Stack, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import PrevIcon from "@mui/icons-material/ChevronLeft";
import NextIcon from "@mui/icons-material/ChevronRight";
import { MonthPicker, todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";

const iso = (d: Date) => d.toISOString().slice(0, 10);
export const addDays = (s: string, n: number) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
const monday = (s: string) => { const d = new Date(s + "T00:00:00Z"); return addDays(s, -((d.getUTCDay() + 6) % 7)); };
const dm = (s: string) => s.slice(8, 10) + "." + s.slice(5, 7);
const dmy = (s: string) => s.split("-").reverse().join(".");

export function useBookPeriod() {
  const today = todayIso();
  const [mode, setMode] = useState<"week" | "month">("week");
  const [ws, setWs] = useState(monday(today));
  const [ym, setYm] = useState(today.slice(0, 7));
  const wEnd = addDays(ws, 6) < today ? addDays(ws, 6) : today;
  const q = useMemo(() => (mode === "week" ? { period: "range", from: ws, to: wEnd } : { period: "month", from: `${ym}-01` }), [mode, ws, wEnd, ym]);
  const mEnd = iso(new Date(Date.UTC(Number(ym.slice(0, 4)), Number(ym.slice(5)), 0)));
  const lastDay = mode === "week" ? wEnd : mEnd < today ? mEnd : today;  // davrning oxirgi kuni (panel, Excel oyi)
  return { mode, setMode, ws, setWs, ym, setYm, q: q as Record<string, string>, qk: JSON.stringify(q), lastDay, wEnd, today };
}
export type BookPeriod = ReturnType<typeof useBookPeriod>;

export function BookPeriodBar({ p }: { p: BookPeriod }) {
  const { t } = useI18n();
  return <>
    <ToggleButtonGroup size="small" exclusive value={p.mode} onChange={(_, v) => v && p.setMode(v)} id="book-mode">
      <ToggleButton value="week" sx={{ px: 1.5 }}>{t("st3_p_week")}</ToggleButton>
      <ToggleButton value="month" sx={{ px: 1.5 }}>{t("st3_p_month")}</ToggleButton>
    </ToggleButtonGroup>
    {p.mode === "week" ? <Stack direction="row" alignItems="center" id="book-week" sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
      <IconButton size="small" onClick={() => p.setWs(addDays(p.ws, -7))} aria-label={t("st3_prev")}><PrevIcon fontSize="small" /></IconButton>
      <Typography sx={{ minWidth: 130, textAlign: "center", fontWeight: 600, fontSize: 14 }} data-week={p.ws}>{dm(p.ws)}–{dmy(addDays(p.ws, 6))}</Typography>
      <IconButton size="small" onClick={() => p.setWs(addDays(p.ws, 7))} disabled={addDays(p.ws, 7) > p.today} aria-label={t("st3_next")}><NextIcon fontSize="small" /></IconButton>
    </Stack> : <MonthPicker value={p.ym} onChange={p.setYm} />}
  </>;
}
