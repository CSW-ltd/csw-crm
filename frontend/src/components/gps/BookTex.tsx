/** Texnika — agent Excel varaqlari: «Жами» va kunlar (varaqlar qatori), o'ng panel; «Гуруҳлар текшируви». Faqat agent Excel ko'rsatkichlari. */
import { useEffect, useRef, useState } from "react";
import { Box, Button, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Link,
  Stack, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from "@mui/material";
import { XTable, XTd, XTh } from "@/components/XTable";
import { type Drill, DrillNum } from "./TexDetail";
import { todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { IdleNote, IdleShort, idleDays, isInactive } from "./IdleNote";
import type { BookGroups, BookTex, BookTexDay, TexReport, TexRow, TexValues } from "@/types";

const MV = "#2e7d32", ST = "#f9a825", IDLE = "#d32f2f";
// «Жами» tugmasi — pastel qizil (doim ko'zga tashlanadi)
const JAMI_BG = "#fde4e4", JAMI_ON = "#f9c4c4", JAMI_FG = "#b42318", JAMI_BD = "#f3a5a5";
const dm = (s: string) => s.slice(8, 10) + "." + s.slice(5, 7);
const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
const hm = (s: number | null | undefined) => (s == null ? "—" : `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`);
const p2 = (n: number) => String(Math.floor(n)).padStart(2, "0");
const hms = (s: number | null | undefined) => (s == null ? "" : `${Math.floor(s / 3600)}:${p2((s % 3600) / 60)}:${p2(s % 60)}`);
const n1 = (v: number | null | undefined) => (v == null ? "—" : (Math.round(v * 10) / 10).toLocaleString("ru-RU"));
const n1e = (v: number | null | undefined) => (v == null ? "" : (Math.round(v * 10) / 10).toLocaleString("ru-RU"));
const int = (v: number | null | undefined) => (v == null ? "" : String(Math.round(v)));

/** Varaqlar qatori (agent Excel varaqlari kabi): boshida «Жами» (pastel qizil), keyin davr kunlari — bitta qatorda, gorizontal aylanadi. */
export function SheetStrip({ d, sel, onSel }: { d: BookTex; sel: string; onSel: (s: string) => void }) {
  const { t } = useI18n();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.querySelector<HTMLElement>(`[data-sheet="${sel}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" }); }, [sel]);
  const on = sel === "jami";
  return <Stack direction="row" alignItems="center" spacing={1} id="tex-sheets">
    <Box component="button" type="button" data-sheet="jami" onClick={() => onSel("jami")} id="tex-sheet-jami"
      sx={{ all: "unset", cursor: "pointer", flexShrink: 0, px: 2.5, py: 1, borderRadius: 1.5, fontWeight: 800, fontSize: 15, letterSpacing: ".03em",
        textTransform: "uppercase", color: JAMI_FG, bgcolor: on ? JAMI_ON : JAMI_BG, border: 2, borderColor: on ? JAMI_FG : JAMI_BD,
        boxShadow: on ? "0 1px 4px rgba(180,35,24,.25)" : "none", "&:hover": { bgcolor: JAMI_ON } }}>{t("st3_total")}</Box>
    <Box ref={ref} sx={{ display: "flex", gap: 0.5, overflowX: "auto", flexWrap: "nowrap", py: 0.5, minWidth: 0, flex: 1 }}>
      {d.days.map((x, i) => { const tot = d.day_total[i], act = sel === x.date, comp = !!tot?.computed;
        return <Tooltip key={x.date} title={!comp ? t("tx_day_empty") : tot.final ? t("obj_final") : t("obj_not_final")}>
          <Box component="button" type="button" data-sheet={x.date} data-computed={comp ? 1 : 0} onClick={() => onSel(x.date)}
            sx={{ all: "unset", cursor: "pointer", flexShrink: 0, textAlign: "center", minWidth: 50, px: 0.75, py: 0.4, borderRadius: 1, border: 1,
              borderColor: act ? "primary.main" : "divider", bgcolor: act ? "primary.main" : "background.paper",
              color: act ? "primary.contrastText" : comp ? "text.primary" : "text.disabled", "&:hover": { borderColor: "primary.main" } }}>
            <Box sx={{ fontSize: 14, fontWeight: 700, lineHeight: 1.25 }}>{dm(x.date)}{comp && !tot.final ? "…" : ""}</Box>
            <Box sx={{ fontSize: 11, opacity: 0.8 }}>{x.wd}</Box>
          </Box></Tooltip>; })}
    </Box>
  </Stack>;
}

// «Жами» varag'i ustunlari (agent: № · Давлат рақами · 19 ta ko'rsatkich)
const JAMI: [string, "cnt" | "km" | "l" | "dur"][] = [["days", "cnt"], ["km", "km"], ["poligon", "cnt"], ["gaz", "cnt"], ["t_total", "dur"],
  ["t_motor", "dur"], ["t_move", "dur"], ["t_idle", "dur"], ["fuel", "l"], ["trip_time", "dur"], ["trip_km", "km"], ["trip_fuel", "l"],
  ["stop_n", "cnt"], ["stop_t", "dur"], ["speed_n", "cnt"], ["sp1", "cnt"], ["sp2", "cnt"], ["sp3", "cnt"], ["stuck", "cnt"]];

/** «Жами» varag'i: davr bo'yicha har bir texnika (agent «Жами» varag'i ustunlari); KPI kartalari — TexKpi. */
const DRILL: Record<string, Pick<Drill, "kind" | "band">> = { km: { kind: "km" }, poligon: { kind: "poligon" }, speed_n: { kind: "speed" },
  sp1: { kind: "speed", band: 0 }, sp2: { kind: "speed", band: 1 }, sp3: { kind: "speed", band: 2 } };

export function TexJami({ d, onDrill }: { d: BookTex; onDrill?: (x: Drill) => void }) {
  const { t } = useI18n();
  const here = d.rows.filter((r) => !r.moved), moved = d.rows.filter((r) => r.moved);  // ko'chirilgani — pastda, jamiga davrdagi ishi kiradi
  const off = here.filter((r) => isInactive(r.idle)), active = here.filter((r) => !isInactive(r.idle));
  const SPAN = JAMI.length + 3;
  const block = (label: string, color: string, bg: string, id: string) => <tr id={id}><XTd cs={SPAN} sx={{ color, bgcolor: bg, fontWeight: 800 }}>{label}</XTd></tr>;
  const sum = (key: string) => d.rows.reduce((a, r) => a + (r.values[key] ?? 0), 0);
  const pol = sum("poligon");
  const total: Record<string, number | null> = Object.fromEntries(JAMI.map(([key]) => [key, sum(key)]));
  Object.assign(total, { trip_time: pol ? sum("t_total") / pol : null, trip_km: pol ? sum("km") / pol : null, trip_fuel: pol ? sum("fuel") / pol : null,
    stuck: d.rows.filter((r) => (r.values.stuck ?? 0) > 0).length });
  const num = (key: string, v: number | null | undefined, u: string, vehicle?: Drill["vehicle"]) => <DrillNum n={v} k={key}
    onClick={onDrill && DRILL[key] ? () => onDrill({ ...DRILL[key], vehicle }) : undefined}>{cell(v, u)}</DrillNum>;
  const cell = (v: number | null | undefined, u: string) => (u === "dur" ? hms(v) : u === "cnt" ? int(v) : n1e(v));
  const row = (r: BookTex["rows"][number], i: number) => <tr key={r.vehicle_id} data-veh={r.plate}>
    <XTd num>{i + 1}</XTd>
    <XTd><Typography sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 14 }}>{r.plate}</Typography>
      {r.model && <Typography variant="caption" color="text.secondary">{r.model}</Typography>}
      {!r.moved && isInactive(r.idle) && <IdleShort idle={r.idle!} p={r.place} />}</XTd>
    {JAMI.map(([key, u]) => <XTd key={key} num sx={(key === "stuck" || key === "sp3") && (r.values[key] ?? 0) > 0 ? { color: IDLE, fontWeight: 700 } : undefined}>
      {key === "stuck" ? (r.moved ? "" : r.idle ? idleDays(r.idle, t("tex_no_history")) : int(r.values.stuck)) : num(key, r.values[key], u, { id: r.vehicle_id, plate: r.plate })}</XTd>)}
    <XTd sx={{ fontSize: 13, minWidth: 220 }}>{r.moved ? t("tx_moved_to", { to: r.moved.to ?? "—", d: r.moved.day ? dmy(r.moved.day) : "—" }) : r.idle && <IdleNote idle={r.idle} p={r.place} />}</XTd>
  </tr>;
  return <Stack spacing={1.5} id="tex-jami">
    <Typography variant="caption" color="text.secondary">{t("tx_jami_hint", { a: dmy(d.from), b: dmy(d.to) })}</Typography>
    <XTable big id="book-tex" maxHeight="70vh">
      <thead><tr>
        <XTh w={36}>№</XTh><XTh w={130}>{t("bk_t_vehicle")}</XTh>
        {JAMI.map(([key]) => <XTh key={key} num w={key.startsWith("sp") || key === "days" ? 70 : 96}>{t(`st3_k_${key}` as MessageKey)}</XTh>)}
        <XTh w={220}>{t("tx_place")}</XTh>
      </tr></thead>
      <tbody>
        {active.map(row)}
        {off.length > 0 && block(t("tx_off_block", { n: off.length }), "#b42318", "rgba(211,47,47,.08)", "tex-jami-off")}
        {off.map((r, i) => row(r, active.length + i))}
        {moved.length > 0 && block(t("tx_moved_block", { n: moved.length }), "#475569", "action.hover", "tex-jami-moved")}
        {moved.map((r, i) => row(r, here.length + i))}
        <tr className="xt-total"><XTd /><XTd>{t("st3_total")}</XTd>
          {JAMI.map(([key, u]) => <XTd key={key} num>{num(key, total[key], u)}</XTd>)}<XTd /></tr>
      </tbody>
    </XTable>
  </Stack>;
}

const DAY_COLS = 28;

/** Kun varag'i — agent kunlik varag'i (A–AD): «Ишламаган техника» / «Ишлаган техника» bloklari, «Жами» qatori; qator bosilsa — o'ng panel. */
export function TexDaySheet({ rep, sel, onSel, onDrill }: { rep: TexReport; sel: number | null; onSel: (vehicleId: number) => void; onDrill?: (x: Drill) => void }) {
  const { t } = useI18n();
  const off = rep.rows.filter((x) => !x.went && isInactive(x.idle)), idle = rep.rows.filter((x) => !x.went && !isInactive(x.idle)), work = rep.rows.filter((x) => x.went);
  if (!rep.rows.some((x) => x.computed)) return <Typography color="text.secondary" id="tex-day-empty">{t("tx_day_empty")}</Typography>;
  const ok = work.filter((x) => x.has_gps).map((x) => x.v);
  const S = (key: keyof TexValues) => ok.reduce((a, v) => a + (Number(v[key]) || 0), 0);
  const band = (i: number) => ok.reduce((a, v) => a + ((v.tezlik_oraliq ?? [])[i] ?? 0), 0);
  const block = (label: string, color: string, bg: string) => <tr><XTd cs={DAY_COLS} sx={{ color, bgcolor: bg, fontWeight: 800 }}>{label}</XTd></tr>;
  const num = (n: number | null | undefined, text: React.ReactNode, x: Pick<Drill, "kind" | "band">, r?: TexRow) => <DrillNum n={n} k={`${x.kind}${x.band ?? ""}`}
    onClick={onDrill && (() => onDrill({ ...x, vehicle: r && { id: r.vehicle_id, plate: r.plate } }))}>{text}</DrillNum>;
  const row = (x: TexRow, n: number) => {
    const v = x.v, full = x.went && x.has_gps, O = Math.round(v.poligon ?? 0);
    const P = v.probeg ?? 0, Q = v.yoqilgi ?? 0, I = v.umumiy ?? 0, b = v.tezlik_oraliq ?? [];
    const place = (x.hashar ? `${t("hz_tex", { to: x.hashar })}: ` : "") + (x.mahallas.join(", ") || (x.service === "legal" ? t("tx_legal") : "") || (x.task ?? ""));
    const note = x.has_gps === false ? t("tex_no_gps") : x.error ? t("tx_error") : "";
    return <tr key={x.vehicle_id} data-veh={x.plate} onClick={() => onSel(x.vehicle_id)} style={{ cursor: "pointer" }}>
      <XTd num sx={sel === x.vehicle_id ? { bgcolor: "action.selected" } : undefined}>{n}{x.flag && <Tooltip title={t(`tx_flag_${x.flag}` as MessageKey)}>
        <Box component="span" data-flag={x.flag} sx={{ ml: 0.5, fontWeight: 800, color: x.flag === "unplanned" ? "error.main" : "warning.main" }}>!</Box>
      </Tooltip>}</XTd>
      <XTd sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, whiteSpace: "nowrap" }}>{x.plate}{!x.went && isInactive(x.idle) && <IdleShort idle={x.idle!} p={x.place} />}</XTd>
      <XTd sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, whiteSpace: "nowrap", color: MV }}>{x.went ? x.plate : ""}</XTd>
      <XTd sx={{ fontSize: 13 }}>{x.driver ?? ""}</XTd>
      <XTd sx={{ fontSize: 13, minWidth: 160 }}>{place}</XTd>
      <XTd num>{full ? x.shift?.start ?? "" : ""}</XTd><XTd num>{full ? (x.shift?.open ? "…" : x.shift?.end ?? "") : ""}</XTd>
      {(["umumiy", "turish", "motor", "harakat", "xolostoy"] as const).map((key) => <XTd key={key} num>{full ? hms(v[key]) : ""}</XTd>)}
      <XTd num>{full ? int(v.gaz) : ""}</XTd><XTd num>{full ? num(O, O, { kind: "poligon" }, x) : ""}</XTd><XTd num>{full ? num(P, n1e(P), { kind: "km" }, x) : ""}</XTd><XTd num>{full ? n1e(Q) : ""}</XTd>
      <XTd num>{full ? hms(O ? I / O : 0) : ""}</XTd><XTd num>{full ? n1e(O ? P / O : 0) : ""}</XTd><XTd num>{full ? n1e(O ? Q / O : 0) : ""}</XTd>
      <XTd num>{full ? int(v.toxtash_soni) : ""}</XTd><XTd num>{full ? hms(v.toxtash_vaqt ?? 0) : ""}</XTd>
      <XTd num>{full ? num(v.tezlik_soni, int(v.tezlik_soni), { kind: "speed" }, x) : ""}</XTd>
      {[0, 1, 2].map((i) => <XTd key={i} num sx={i === 2 && (b[i] ?? 0) > 0 ? { color: IDLE, fontWeight: 700 } : undefined}>{full ? num(b[i], b[i] ?? 0, { kind: "speed", band: i }, x) : ""}</XTd>)}
      <XTd num sx={x.idle ? { color: IDLE } : undefined}>{x.idle ? (x.idle.since ? dmy(x.idle.since) : t("tex_no_history")) : ""}</XTd>
      <XTd num sx={x.idle ? { color: IDLE, fontWeight: 700 } : undefined}>{x.idle?.days ? idleDays(x.idle, "") : ""}</XTd>
      <XTd sx={{ fontSize: 12, color: "text.secondary" }}>{note}{x.idle && <IdleNote idle={x.idle} p={x.place} />}</XTd>
    </tr>;
  };
  return <XTable big id="tex-day" maxHeight="70vh">
    <thead>
      <tr>
        <XTh rs={2} w={36}>№</XTh><XTh rs={2} w={110}>{t("tx_g_assigned")}</XTh><XTh cs={2}>{t("tx_g_went")}</XTh>
        <XTh rs={2} w={160}>{t("st3_td_mfy")}</XTh><XTh cs={2}>{t("tx_g_garage")}</XTh><XTh cs={5}>{t("tx_g_time")}</XTh>
        <XTh rs={2} num w={60}>{t("tex_c_gas")}</XTh><XTh rs={2} num w={60}>{t("tex_c_pol")}</XTh><XTh rs={2} num w={70}>{t("tex_c_km")}</XTh>
        <XTh rs={2} num w={70}>{t("tex_c_fuel")}</XTh><XTh cs={3}>{t("tx_g_trip")}</XTh><XTh cs={2}>{t("tx_g_stop")}</XTh>
        <XTh cs={4}>{t("tx_g_speed")}</XTh><XTh cs={2}>{t("tx_g_idle")}</XTh><XTh rs={2} w={220}>{t("tex_c_note")}</XTh>
      </tr>
      <tr>
        <XTh w={110}>{t("bk_t_vehicle")}</XTh><XTh w={150}>{t("f_driver")}</XTh>
        <XTh num w={64}>{t("tex_c_out")}</XTh><XTh num w={64}>{t("tex_c_in")}</XTh>
        <XTh num w={76}>{t("tex_c_total")}</XTh><XTh num w={76}>{t("tex_c_stand")}</XTh><XTh num w={76}>{t("tex_c_motor")}</XTh>
        <XTh num w={76}>{t("tex_c_move")}</XTh><XTh num w={76}>{t("tex_c_idle")}</XTh>
        <XTh num w={70}>{t("tx_s_time")}</XTh><XTh num w={60}>{t("tx_s_km")}</XTh><XTh num w={60}>{t("tx_s_fuel")}</XTh>
        <XTh num w={56}>{t("tx_s_count")}</XTh><XTh num w={76}>{t("tx_s_dur")}</XTh>
        <XTh num w={56}>{t("tx_s_all")}</XTh><XTh num w={56}>65–75</XTh><XTh num w={56}>76–90</XTh><XTh num w={56}>91+</XTh>
        <XTh num w={90}>{t("tex_c_since")}</XTh><XTh num w={50}>{t("tex_c_days")}</XTh>
      </tr>
    </thead>
    <tbody>
      {off.length > 0 && block(t("tx_off_block", { n: off.length }), "#b42318", "rgba(211,47,47,.16)")}
      {off.map((x, i) => row(x, i + 1))}
      {idle.length > 0 && block(t("tx_idle_block", { n: idle.length }), "#b42318", "rgba(211,47,47,.08)")}
      {idle.map((x, i) => row(x, off.length + i + 1))}
      {work.length > 0 && block(t("tx_work_block", { n: work.length }), MV, "rgba(46,125,50,.08)")}
      {work.map((x, i) => row(x, off.length + idle.length + i + 1))}
      <tr className="xt-total">
        <XTd /><XTd>{t("st3_total")}</XTd><XTd num>{work.length}</XTd><XTd /><XTd /><XTd /><XTd />
        {(["umumiy", "turish", "motor", "harakat", "xolostoy"] as const).map((key) => <XTd key={key} num>{hms(S(key))}</XTd>)}
        <XTd num>{int(S("gaz"))}</XTd><XTd num>{num(S("poligon"), int(S("poligon")), { kind: "poligon" })}</XTd><XTd num>{num(S("probeg"), n1e(S("probeg")), { kind: "km" })}</XTd><XTd num>{n1e(S("yoqilgi"))}</XTd>
        <XTd /><XTd /><XTd />
        <XTd num>{int(S("toxtash_soni"))}</XTd><XTd num>{hms(S("toxtash_vaqt"))}</XTd><XTd num>{num(S("tezlik_soni"), int(S("tezlik_soni")), { kind: "speed" })}</XTd>
        {[0, 1, 2].map((i) => <XTd key={i} num>{num(band(i), band(i), { kind: "speed", band: i })}</XTd>)}
        <XTd /><XTd num>{off.length + idle.length}</XTd><XTd />
      </tr>
    </tbody>
  </XTable>;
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
      {r.has_gps === false ? t("tex_no_gps") : `${t("tex_idle")}${r.idle?.days ? " · " + t("tex_idle_days", { n: idleDays(r.idle, "") }) : ""}`}
      {r.idle?.since ? ` · ${t("tex_since", { d: dmy(r.idle.since) })}` : ""}{r.idle?.manual ? ` · ${t("tex_manual")}` : ""}</Typography>}
    {r.idle && <IdleNote idle={r.idle} p={r.place} />}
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
