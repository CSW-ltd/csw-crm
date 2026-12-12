/** Yagona davr filtri (Statistika va Shartnomalar): Bugun / Hafta / Oy (‹ Dekabr 2026 ›) / Yil (‹ 2026 ›) / Oraliq.
 * usePeriod — holat va so'rov parametrlari ({ period, from?, to? }); server window() «from» bilan tanlangan oy / yilni oladi. */
import { useMemo, useState } from "react";
import { Button, IconButton, Menu, MenuItem, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import ArrowDropDownIcon from "@mui/icons-material/ArrowDropDown";
import ChevronLeftIcon from "@mui/icons-material/ChevronLeft";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import type { StatPeriod3 } from "@/types";

export const todayIso = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);
export const PERIODS: StatPeriod3[] = ["today", "week", "month", "year", "range"];

export function usePeriod(initial: StatPeriod3 = "month") {
  const [period, setPeriod] = useState<StatPeriod3>(initial);
  const [range, setRange] = useState<[string, string]>([todayIso().slice(0, 8) + "01", todayIso()]);
  const [ym, setYm] = useState(todayIso().slice(0, 7));
  const [yr, setYr] = useState(Number(todayIso().slice(0, 4)));
  const params = useMemo(() => ({ period, ...(period === "range" ? { from: range[0], to: range[1] }
    : period === "month" ? { from: `${ym}-01` } : period === "year" ? { from: `${yr}-01-01` } : {}) }), [period, range, ym, yr]);
  return { period, setPeriod, range, setRange, ym, setYm, yr, setYr, params };
}
export type PeriodState = ReturnType<typeof usePeriod>;

/** Oy tanlagich ‹ Dekabr 2026 › — kelajak oyga o'tilmaydi. */
/** Oy + Yil (Texnika): oy tugmasi — 12 oy ro'yxati; yil ‹ › va bosilsa — yillar ro'yxati; kelajak oylar yopiq. */
export function MonthYearPicker({ value, onChange, minYear = 2024, id = "tex" }: { value: string; onChange: (v: string) => void; minYear?: number; id?: string }) {
  const { t } = useI18n();
  const names = t("st3_months").split(",");
  const [y, m] = value.split("-").map(Number);
  const today = todayIso(), cy = Number(today.slice(0, 4)), cm = Number(today.slice(5, 7));
  const [ma, setMa] = useState<HTMLElement | null>(null);
  const [ya, setYa] = useState<HTMLElement | null>(null);
  const set = (yy: number, mm: number) => onChange(`${yy}-${String(yy === cy ? Math.min(mm, cm) : mm).padStart(2, "0")}`);
  const years = Array.from({ length: cy - minYear + 1 }, (_, i) => cy - i);
  return <Stack direction="row" spacing={1} alignItems="center" id={`${id}-month-year`}>
    <Button size="small" variant="outlined" color="inherit" endIcon={<ArrowDropDownIcon />} onClick={(e) => setMa(e.currentTarget)} id={`${id}-month`}
      data-month={value} sx={{ fontWeight: 700, minWidth: 120, borderColor: "divider" }}>{names[m - 1]}</Button>
    <Menu anchorEl={ma} open={!!ma} onClose={() => setMa(null)}>
      {names.map((n, i) => <MenuItem key={n} dense selected={i + 1 === m} disabled={y === cy && i + 1 > cm} data-m={i + 1}
        onClick={() => { setMa(null); set(y, i + 1); }}>{n}</MenuItem>)}
    </Menu>
    <Stack direction="row" alignItems="center" id={`${id}-year`} sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
      <IconButton size="small" onClick={() => set(y - 1, m)} disabled={y <= minYear} aria-label={t("st3_prev")}><ChevronLeftIcon fontSize="small" /></IconButton>
      <Button size="small" color="inherit" onClick={(e) => setYa(e.currentTarget)} sx={{ fontWeight: 700, minWidth: 64 }} data-year={y}>{y}</Button>
      <IconButton size="small" onClick={() => set(y + 1, m)} disabled={y >= cy} aria-label={t("st3_next")}><ChevronRightIcon fontSize="small" /></IconButton>
    </Stack>
    <Menu anchorEl={ya} open={!!ya} onClose={() => setYa(null)}>
      {years.map((yy) => <MenuItem key={yy} dense selected={yy === y} data-y={yy} onClick={() => { setYa(null); set(yy, m); }}>{yy}</MenuItem>)}
    </Menu>
  </Stack>;
}

export function MonthPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useI18n();
  const names = t("st3_months").split(",");
  const [y, m] = value.split("-").map(Number);
  const shift = (d: number) => { const z = new Date(y, m - 1 + d, 1); onChange(`${z.getFullYear()}-${String(z.getMonth() + 1).padStart(2, "0")}`); };
  const max = todayIso().slice(0, 7);
  return <Stack direction="row" alignItems="center" id="stats-month" sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
    <IconButton size="small" onClick={() => shift(-1)} aria-label={t("st3_prev")}><ChevronLeftIcon fontSize="small" /></IconButton>
    <Typography sx={{ minWidth: 120, textAlign: "center", fontWeight: 600, fontSize: 14 }} data-month={value}>{names[m - 1]} {y}</Typography>
    <IconButton size="small" onClick={() => shift(1)} disabled={value >= max} aria-label={t("st3_next")}><ChevronRightIcon fontSize="small" /></IconButton>
  </Stack>;
}

/** Yil tanlagich ‹ 2026 ›. */
export function YearPicker({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  const { t } = useI18n();
  const max = Number(todayIso().slice(0, 4));
  return <Stack direction="row" alignItems="center" id="stats-year" sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
    <IconButton size="small" onClick={() => onChange(value - 1)} aria-label={t("st3_prev")}><ChevronLeftIcon fontSize="small" /></IconButton>
    <Typography sx={{ minWidth: 56, textAlign: "center", fontWeight: 600, fontSize: 14 }}>{value}</Typography>
    <IconButton size="small" onClick={() => onChange(value + 1)} disabled={value >= max} aria-label={t("st3_next")}><ChevronRightIcon fontSize="small" /></IconButton>
  </Stack>;
}

/** Davr tugmalari + tanlagichlar. hide — ko'rsatilmaydigan davrlar (Qamrovda «Hafta»). */
export function PeriodFilter({ p, hide = [], id = "stats-period" }: { p: PeriodState; hide?: StatPeriod3[]; id?: string }) {
  const { t } = useI18n();
  return <>
    <ToggleButtonGroup size="small" exclusive value={p.period} onChange={(_, v: StatPeriod3 | null) => v && p.setPeriod(v)} id={id}>
      {PERIODS.filter((x) => !hide.includes(x)).map((x) => <ToggleButton key={x} value={x} sx={{ px: 1.5 }}>{t(`st3_p_${x}` as MessageKey)}</ToggleButton>)}
    </ToggleButtonGroup>
    {p.period === "month" && <MonthPicker value={p.ym} onChange={p.setYm} />}
    {p.period === "year" && <YearPicker value={p.yr} onChange={p.setYr} />}
    {p.period === "range" && <>
      <TextField size="small" type="date" value={p.range[0]} onChange={(e) => p.setRange([e.target.value, p.range[1]])} inputProps={{ max: p.range[1] }} />
      <Typography>—</Typography>
      <TextField size="small" type="date" value={p.range[1]} onChange={(e) => p.setRange([p.range[0], e.target.value])} inputProps={{ min: p.range[0], max: todayIso() }} />
    </>}
  </>;
}
