/** W2b: tuman kitobi — Texnika (mashina × kun, wireframe «Texnika») va «Гуруҳлар текшируви». Faqat agent Excel ko'rsatkichlari. */
import { useState } from "react";
import { Box, Button, Checkbox, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Link, ListItemText, Menu, MenuItem, Paper,
  Stack, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from "@mui/material";
import { XTable, XTd, XTh } from "@/components/XTable";
import { todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import type { BookGroups, BookTex, BookTexDay, TexRow } from "@/types";
import { useStatFmt } from "./statFmt";

const MV = "#2e7d32", ST = "#f9a825", IDLE = "#d32f2f";
const dm = (s: string) => s.slice(8, 10) + "." + s.slice(5, 7);
const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
const hm = (s: number | null | undefined) => (s == null ? "—" : `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`);
const n1 = (v: number | null | undefined) => (v == null ? "—" : (Math.round(v * 10) / 10).toLocaleString("ru-RU"));
// «Жами» varag'i ustunlari: km, poligon, tezlik, motochas doim; qolganlari — «Ustunlar ▾»
const EXTRA: [string, "cnt" | "km" | "dur" | "l"][] = [["days", "cnt"], ["gaz", "cnt"], ["t_total", "dur"], ["t_idle", "dur"], ["fuel", "l"],
  ["trip_time", "dur"], ["trip_km", "km"], ["trip_fuel", "l"], ["stop_n", "cnt"], ["stop_t", "dur"], ["speed_n", "cnt"], ["stuck", "cnt"]];

export function TexGrid({ d, sel, onSel }: { d: BookTex; sel: { row: number; day: number } | null; onSel: (row: number, day: number) => void }) {
  const { t } = useI18n();
  const fmt = useStatFmt();
  const [extra, setExtra] = useState<string[]>([]);
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const k = d.kpi;
  const cards: [string, string, boolean?][] = [
    [t("bk_t_out"), `${n1(k.went_avg)} / ${d.fleet}`], [t("bk_t_km"), n1(k.km)], [t("tex_c_pol"), fmt(k.poligon, "cnt")],
    [t("bk_t_speed"), `${k.sp1 ?? 0} / ${k.sp2 ?? 0} / ${k.sp3 ?? 0}`, !!k.sp3],
    [t("tex_idle"), k.stuck ? t("bk_t_stuck", { n: k.stuck, d: k.stuck_max ?? "?" }) : "0", !!k.stuck], [t("tex_no_gps"), fmt(k.nogps, "cnt"), !!k.nogps]];
  const tot = (key: string) => d.rows.reduce((a, r) => a + (r.values[key] ?? 0), 0);
  return <Stack spacing={1.5}>
    <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "repeat(2,1fr)", md: "repeat(6,1fr)" } }} id="book-tex-cards">
      {cards.map(([l, v, bad]) => <Paper key={l} variant="outlined" sx={{ p: 1.25 }}>
        <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>{l}</Typography>
        <Typography sx={{ fontFamily: "ui-monospace, monospace", fontSize: 20, fontWeight: 700, color: bad ? IDLE : undefined }}>{v}</Typography>
      </Paper>)}
    </Box>
    <Stack direction="row" alignItems="center">
      <Typography variant="caption" color="text.secondary" sx={{ flex: 1 }}>{t("bk_t_hint")}</Typography>
      <Button size="small" onClick={(e) => setAnchor(e.currentTarget)} id="book-tex-cols">{t("bk_t_cols")} ▾</Button>
      <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)}>
        {EXTRA.map(([key]) => { const on = extra.includes(key);
          return <MenuItem key={key} dense data-col={key} onClick={() => setExtra(on ? extra.filter((x) => x !== key) : [...extra, key])}>
            <Checkbox size="small" checked={on} sx={{ p: 0.25, mr: 1 }} /><ListItemText primary={t(`st3_k_${key}` as MessageKey)} /></MenuItem>; })}
      </Menu>
    </Stack>
    <XTable big id="book-tex" maxHeight="70vh">
      <thead><tr>
        <XTh w={120}>{t("bk_t_vehicle")}</XTh>
        {d.days.map((x) => <XTh key={x.date} num w={52} sx={{ whiteSpace: "pre-line" }}>{`${x.wd}\n${dm(x.date)}`}</XTh>)}
        <XTh num w={70}>{t("bk_t_km")}</XTh><XTh num w={60}>{t("tex_c_pol")}</XTh><XTh num w={90} sx={{ whiteSpace: "pre-line" }}>{t("bk_t_speed_h")}</XTh>
        <XTh num w={110} sx={{ whiteSpace: "pre-line" }}>{t("bk_t_motor_h")}</XTh>
        {EXTRA.filter(([key]) => extra.includes(key)).map(([key]) => <XTh key={key} num w={80}>{t(`st3_k_${key}` as MessageKey)}</XTh>)}
      </tr></thead>
      <tbody>
        {d.rows.map((r, i) => <tr key={r.vehicle_id} data-veh={r.plate}>
          <XTd><Typography sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 14 }}>{r.plate}</Typography>
            {r.model && <Typography variant="caption" color="text.secondary">{r.model}</Typography>}</XTd>
          {r.cells.map((c, j) => <XTd key={j} num sx={{ p: "0 !important", bgcolor: sel?.row === i && sel.day === j ? "action.selected" : undefined }}>
            {c && <Box component="button" type="button" onClick={() => onSel(i, j)} data-cell={c.s}
              sx={{ all: "unset", cursor: "pointer", display: "block", width: "100%", textAlign: "right", px: 1, py: 0.9, boxSizing: "border-box",
                fontSize: c.s === "go" ? 15 : 12, fontWeight: c.s === "go" ? 600 : 700, color: c.s === "go" ? undefined : IDLE, "&:hover": { bgcolor: "action.hover" } }}>
              {c.s === "go" ? Math.round(c.km) : c.s === "idle" ? `${t("bk_t_idle")}${c.days ? ` ${c.days}` : ""}` : t("bk_t_nogps")}</Box>}
          </XTd>)}
          <XTd num>{n1(r.values.km)}</XTd><XTd num>{r.values.poligon ?? "—"}</XTd>
          <XTd num sx={{ color: r.values.sp3 ? IDLE : undefined }}>{r.values.sp1 ?? 0} · {r.values.sp2 ?? 0} · {r.values.sp3 ?? 0}</XTd>
          <XTd num>{hm(r.values.t_motor)} / {hm(r.values.t_move)}</XTd>
          {EXTRA.filter(([key]) => extra.includes(key)).map(([key, u]) => <XTd key={key} num>{u === "dur" ? hm(r.values[key]) : fmt(r.values[key], u)}</XTd>)}
        </tr>)}
        <tr className="xt-total"><XTd>{t("st3_total")}</XTd>
          {d.day_total.map((x, j) => <XTd key={j} num>{x.computed ? Math.round(x.km) : ""}</XTd>)}
          <XTd num>{n1(tot("km"))}</XTd><XTd num>{tot("poligon")}</XTd><XTd num>{tot("sp1")} · {tot("sp2")} · {tot("sp3")}</XTd>
          <XTd num>{hm(tot("t_motor"))} / {hm(tot("t_move"))}</XTd>
          {EXTRA.filter(([key]) => extra.includes(key)).map(([key]) => <XTd key={key} />)}</tr>
      </tbody>
    </XTable>
    <Typography variant="caption" color="text.secondary">{t("bk_t_legend")}</Typography>
  </Stack>;
}

/** O'ng panel: mashinaning bir kuni — agent kunlik varag'i (ixcham) va smena chizig'i; turib qolgan — sana (GPS xodimi tahrirlaydi). */
export function TexDayPanel({ x, canEdit, onEditIdle, onOpenVehicle }: { x: BookTexDay | null; canEdit: boolean; onEditIdle: (r: TexRow) => void;
  onOpenVehicle?: (id: number) => void }) {
  const { t } = useI18n();
  if (!x) return <CircularProgress size={22} />;
  const r = x.row, v = r.v;
  const G0 = 6 * 60, G1 = 20 * 60;
  const mins = (s: number) => Math.max(G0, Math.min(G1, (s - Date.parse(x.day + "T00:00:00+05:00") / 1000) / 60));
  const kv: [string, string][] = [[t("bk_t_shift"), r.shift ? `${r.shift.start ?? "—"} – ${r.shift.end ?? "…"}` : "—"], [t("bk_t_km"), n1(v.probeg)],
    [t("tex_c_motor"), hm(v.motor)], [`${t("tex_c_move")} / ${t("tex_c_idle")}`, `${hm(v.harakat)} / ${hm(v.xolostoy)}`],
    [`${t("tex_c_pol")} / ${t("tex_c_gas")}`, `${v.poligon ?? 0} / ${v.gaz ?? 0}`], [t("tex_c_fuel"), n1(v.yoqilgi)]];
  return <Stack spacing={1.25}>
    <Typography variant="body2" color="text.secondary">{dmy(x.day)}{r.driver ? ` · ${r.driver}` : ""}{r.mahallas.length ? ` · ${r.mahallas.join(", ")}` : ""}</Typography>
    {r.went ? <Box sx={{ display: "grid", gridTemplateColumns: "1fr auto", rowGap: 0.5, columnGap: 2 }} id="book-tex-day">
      {kv.map(([a, b]) => [<Typography key={a} variant="body2" color="text.secondary">{a}</Typography>,
        <Typography key={a + "v"} variant="body2" sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, textAlign: "right" }}>{b}</Typography>])}
    </Box> : <Typography variant="body2" sx={{ color: IDLE, fontWeight: 700 }}>
      {r.has_gps === false ? t("tex_no_gps") : `${t("tex_idle")}${r.idle?.days ? " · " + t("tex_idle_days", { n: r.idle.days }) : ""}`}
      {r.idle?.since ? ` · ${t("tex_since", { d: dmy(r.idle.since) })}` : ""}{r.idle?.manual ? ` · ${t("tex_manual")}` : ""}</Typography>}
    {r.idle && canEdit && <Button size="small" variant="outlined" onClick={() => onEditIdle(r)} id="book-idle-edit">{t("tex_idle_edit")}</Button>}
    {x.segs.length > 0 && <Box>
      <Typography variant="caption" color="text.secondary">{t("bk_t_shift_line")}</Typography>
      <Box sx={{ position: "relative", height: 16, borderRadius: 1, bgcolor: "action.hover", mt: 0.5 }}>
        {x.segs.map(([a, b, kind], i) => { const x0 = mins(a), x1 = mins(b); return x1 > x0 &&
          <Box key={i} sx={{ position: "absolute", top: 0, bottom: 0, left: `${((x0 - G0) / (G1 - G0)) * 100}%`, width: `${((x1 - x0) / (G1 - G0)) * 100}%`,
            bgcolor: kind === "mv" ? MV : ST, borderRadius: 0.5 }} />; })}
      </Box>
      <Stack direction="row" justifyContent="space-between" sx={{ fontSize: 11, color: "text.secondary" }}><span>06:00</span><span>13:00</span><span>20:00</span></Stack>
      <Stack direction="row" spacing={1.5} sx={{ fontSize: 12 }}>
        {[[MV, t("tex_mv")], [ST, t("tex_st")]].map(([c, l]) => <Stack key={l} direction="row" spacing={0.5} alignItems="center">
          <Box sx={{ width: 12, height: 8, bgcolor: c, borderRadius: 0.5 }} /><span>{l}</span></Stack>)}
      </Stack>
    </Box>}
    {onOpenVehicle && <Link component="button" onClick={() => onOpenVehicle(r.vehicle_id)} sx={{ alignSelf: "flex-start" }}>{t("bk_live")} →</Link>}
  </Stack>;
}

/** GPS tarixi bo'lmagan mashina — to'xtagan sanani qo'lda kiritish (GPS xodimi). */
export function IdleDialog({ row, onSave, onClose }: { row: TexRow; onSave: (d: string | null) => void; onClose: () => void }) {
  const { t } = useI18n();
  const [d, setD] = useState(row.idle?.manual && row.idle.since ? row.idle.since : "");
  return <Dialog open onClose={onClose} fullWidth maxWidth="xs">
    <DialogTitle>{t("tex_idle_edit")} — {row.plate}</DialogTitle>
    <DialogContent>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("tex_idle_hint")}</Typography>
      <TextField type="date" fullWidth value={d} onChange={(e) => setD(e.target.value)} label={t("tex_c_since")} InputLabelProps={{ shrink: true }}
        inputProps={{ max: todayIso() }} id="idle-date" />
    </DialogContent>
    <DialogActions>
      {row.idle?.manual && <Button color="error" onClick={() => onSave(null)}>{t("tex_idle_clear")}</Button>}
      <Box sx={{ flex: 1 }} />
      <Button onClick={onClose}>{t("cancel")}</Button>
      <Button variant="contained" disableElevation disabled={!d} onClick={() => onSave(d)}>{t("save")}</Button>
    </DialogActions>
  </Dialog>;
}

/** «Гуруҳлар текшируви»: SmartGPS guruhlari (va guruhsizlar) — obyektlar, kunlar bo'yicha borilganlar, davrda borilmaganlar. */
export function GroupsGrid({ d, kind, setKind }: { d: BookGroups | null; kind: "msp" | "kon"; setKind: (k: "msp" | "kon") => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState<string | null>(null);
  return <Stack spacing={1.5}>
    <Stack direction="row" spacing={1} alignItems="center">
      <ToggleButtonGroup size="small" exclusive value={kind} onChange={(_, v) => v && setKind(v)} id="book-groups-kind">
        <ToggleButton value="msp" sx={{ px: 1.5 }}>МСП</ToggleButton><ToggleButton value="kon" sx={{ px: 1.5 }}>{t("obj_kind_kon")}</ToggleButton>
      </ToggleButtonGroup>
      <Typography variant="caption" color="text.secondary">{t("bk_g_hint")}</Typography>
    </Stack>
    {!d ? <CircularProgress size={24} /> : !d.rows.length ? <Typography color="text.secondary">{t(d.gps_ok ? "bk_g_empty" : "bk_g_no_gps")}</Typography>
      : <XTable big id="book-groups" maxHeight="70vh">
        <thead><tr>
          <XTh w={200}>{t("bk_g_group")}</XTh><XTh w={110}>{t("bk_g_source")}</XTh><XTh num w={70}>{t("bk_g_total")}</XTh>
          {d.days.map((x) => <XTh key={x.date} num w={52} sx={{ whiteSpace: "pre-line" }}>{`${x.wd}\n${dm(x.date)}`}</XTh>)}
          <XTh num w={80}>{t("bk_g_visited")}</XTh><XTh w={260}>{t("bk_g_missed")}</XTh>
        </tr></thead>
        <tbody>
          {d.rows.map((r) => <tr key={r.group} data-group={r.group}>
            <XTd><Tooltip title={r.members.join(", ")}><Link component="button" underline="hover" sx={{ fontWeight: 600, textAlign: "left" }}
              onClick={() => setOpen(open === r.group ? null : r.group)}>{r.group}</Link></Tooltip>
              {open === r.group && <Typography variant="caption" color="text.secondary" sx={{ display: "block", maxWidth: 360 }}>{r.members.join(", ")}</Typography>}</XTd>
            <XTd sx={{ fontSize: 13, color: "text.secondary" }}>{r.source}</XTd><XTd num>{r.total}</XTd>
            {r.cells.map((c, j) => <XTd key={j} num sx={{ color: c != null && c < r.total ? "warning.dark" : undefined }}>{c ?? ""}</XTd>)}
            <XTd num sx={{ fontWeight: 700, color: r.visited < r.total ? IDLE : MV }}>{r.visited} / {r.total}</XTd>
            <XTd sx={{ fontSize: 13, color: "text.secondary" }}>{r.missed.join(", ")}</XTd>
          </tr>)}
        </tbody>
      </XTable>}
  </Stack>;
}
