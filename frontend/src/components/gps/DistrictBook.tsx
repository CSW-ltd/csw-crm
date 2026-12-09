/** W2: tuman «kitobi» (wireframe «Tuman», «МСП») — admin Statistika va dispatch'da bitta komponent.
 * Tepada: yo'l (Respublika › Viloyat › Tuman), Hafta ‹ › / Oy, KPI qatori (W1 bilan bir xil tanlov); tablar: MFY qamrovi (agent varaqlari) ·
 * МСП · Konteyner (obyekt × kun) · Texnika (mashina × kun) · Guruhlar tekshiruvi; o'ng panel — tanlangan mahalla / obyekt / katak / mashina kuni,
 * KPI shu tanlovga o'tadi. canEdit — GPS xodimi (turib qolgan sana); onOpenVehicle — dispatch jonli xaritasi. */
import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Box, Breadcrumbs, Button, Chip, CircularProgress, Dialog, DialogContent, DialogTitle, IconButton, Link, Paper, Stack, Tab, Tabs, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import DownloadIcon from "@mui/icons-material/Download";
import MapIcon from "@mui/icons-material/Map";
import PrevIcon from "@mui/icons-material/ChevronLeft";
import NextIcon from "@mui/icons-material/ChevronRight";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { MonthPicker, todayIso } from "@/components/PeriodFilter";
import { Pct, XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { AgentMfy } from "@/pages/admin/stats/AgentMfy";
import type { BookGroups, BookMatrix, BookObjCell, BookObjects, BookRow, BookTex, BookTexDay, CoverageMahalla, ObjectStatus, StickStatus, TexRow } from "@/types";
import { GroupsGrid, IdleDialog, TexDayPanel, TexGrid } from "./BookTex";
import { KPI_MAX, KpiStrip, type KpiLevel, type KpiMeta } from "./KpiStrip";
import { useStatFmt } from "./statFmt";

const CoverageMap = lazy(() => import("@/components/CoverageMap"));  // Leaflet — alohida bo'lak

type Tab3 = "mfy" | "msp" | "kon" | "tex" | "groups";
type Sel = { t: "mah"; id: number; name: string } | { t: "obj"; kind: "msp" | "kon"; row: number; day: number | null } | { t: "tex"; row: number; day: number } | null;
const iso = (d: Date) => d.toISOString().slice(0, 10);
const addDays = (s: string, n: number) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
const monday = (s: string) => { const d = new Date(s + "T00:00:00Z"); return addDays(s, -((d.getUTCDay() + 6) % 7)); };
const dm = (s: string) => s.slice(8, 10) + "." + s.slice(5, 7);
const dmy = (s: string) => s.split("-").reverse().join(".");
const hm = (s: number | null | undefined) => (s == null ? "" : `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`);
// agent holatlari: ✓ Борилди · ≈ Бошқа техника борди · ✕ Борилмади · + Режада йўқ борилган · «·» — rejada yo'q
export const OBJ_MARK: Record<ObjectStatus, [string, string]> = { bordi: ["✓", "#2e7d32"], boshqa: ["≈", "#ef8f00"], bormadi: ["✕", "#d32f2f"],
  qoshimcha: ["+", "#1565c0"], yoq: ["·", "#9aa5a0"] };
const OBJ_LABEL: Record<ObjectStatus, MessageKey> = { bordi: "obj_st_bordi", boshqa: "obj_st_boshqa", bormadi: "obj_st_bormadi",
  qoshimcha: "obj_st_qoshimcha", yoq: "obj_st_yoq" };

export function DistrictBook({ district, name, crumbs, canEdit = false, onOpenVehicle }: { district: number; name: string;
  crumbs: { label: string; onClick: () => void }[]; canEdit?: boolean; onOpenVehicle?: (id: number) => void }) {
  const { t, tErr } = useI18n();
  const fmt = useStatFmt();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const today = todayIso();
  const [mode, setMode] = useState<"week" | "month">("week");
  const [ws, setWs] = useState(monday(today));
  const [ym, setYm] = useState(today.slice(0, 7));
  const [tab, setTab] = useState<Tab3>("mfy");
  const [sel, setSel] = useState<Sel>(null);
  const wEnd = addDays(ws, 6) < today ? addDays(ws, 6) : today;
  const q = useMemo(() => (mode === "week" ? { period: "range", from: ws, to: wEnd } : { period: "month", from: `${ym}-01` }), [mode, ws, wEnd, ym]);
  const qk = JSON.stringify(q);
  const mfyMonth = mode === "week" ? wEnd.slice(0, 7) : ym;
  const mEnd = iso(new Date(Date.UTC(Number(ym.slice(0, 4)), Number(ym.slice(5)), 0)));
  const lastDay = mode === "week" ? wEnd : mEnd < today ? mEnd : today;  // mahalla paneli — davrning oxirgi kuni

  // KPI: tuman qatori (W1 matritsasi bilan bitta manba), tanlov — W1 bilan umumiy
  const [mx, setMx] = useState<BookMatrix | null>(null);
  const [pinned, setPinned] = useState<string[]>([]);
  const [sortKey, setSortKey] = useState<string | null>(null);
  useEffect(() => { gpsApi.bookMatrix({ ...q, district_id: district }).then((r) => { setMx(r); setPinned(r.pinned); }).catch(fail); }, [qk, district]); // eslint-disable-line react-hooks/exhaustive-deps
  const savePins = (keys: string[]) => { const prev = pinned; setPinned(keys); gpsApi.bookKpis(keys).then((r) => setPinned(r.pinned)).catch((e) => { setPinned(prev); fail(e); }); };
  const opts: KpiMeta[] = useMemo(() => (mx?.cols ?? []).map((c) => ({ ...c, label: t(`bk_${c.key}` as MessageKey) })), [mx, t]);
  const drow: BookRow | undefined = mx?.districts.find((d) => d.district_id === district);

  // tablar ma'lumoti
  const [objs, setObjs] = useState<BookObjects | null>(null);
  useEffect(() => { setSel(null); }, [qk, tab, district]);
  const [tex, setTex] = useState<BookTex | null>(null);
  const [gk, setGk] = useState<"msp" | "kon">("msp");
  const [grp, setGrp] = useState<BookGroups | null>(null);
  const [rel, setRel] = useState(0);  // turib qolgan sana saqlangach — qayta yuklash
  useEffect(() => {
    if (tab === "msp" || tab === "kon") { setObjs(null); gpsApi.bookObjects(district, tab, q).then(setObjs).catch(fail); }
    if (tab === "tex") { setTex(null); gpsApi.bookTex(district, q).then(setTex).catch(fail); }
    if (tab === "groups") { setGrp(null); gpsApi.bookGroups(district, gk, q).then(setGrp).catch(fail); }
  }, [qk, tab, district, gk, rel]); // eslint-disable-line react-hooks/exhaustive-deps
  const [texDay, setTexDay] = useState<BookTexDay | null>(null);
  const texSel = sel?.t === "tex" && tex ? { v: tex.rows[sel.row]?.vehicle_id, d: tex.days[sel.day]?.date } : null;
  useEffect(() => {
    setTexDay(null);
    if (texSel?.v && texSel.d) gpsApi.bookTexDay(district, texSel.v, texSel.d).then(setTexDay).catch(fail);
  }, [texSel?.v, texSel?.d, district, rel]); // eslint-disable-line react-hooks/exhaustive-deps
  const [idleEdit, setIdleEdit] = useState<TexRow | null>(null);
  const [exporting, setExporting] = useState(false);
  const doExport = async () => {
    setExporting(true);
    try { await (tab === "tex" ? gpsApi.texnikaExport(lastDay, district) : gpsApi.objectsExport(tab === "kon" || (tab === "groups" && gk === "kon") ? "kon" : "msp", lastDay, district)); }
    catch (e) { fail(e); } finally { setExporting(false); }
  };
  const [mah, setMah] = useState<CoverageMahalla | null>(null);
  useEffect(() => {
    setMah(null);
    if (sel?.t === "mah") gpsApi.bookMahalla(district, sel.id, lastDay).then(setMah).catch(fail);
  }, [sel, district, lastDay, fail]);

  const level: KpiLevel = sel?.t === "mah"
    ? { name: sel.name, values: mah ? { c_pct: mah.pct, c_left: mah.total - mah.counts.ok - mah.counts.prev } : null, prev: {} }
    : sel?.t === "obj" && objs ? { name: objs.rows[sel.row]?.name ?? "", values: { [`${sel.kind}_pct`]: objs.rows[sel.row]?.pct ?? null }, prev: {} }
    : sel?.t === "tex" && tex ? { name: tex.rows[sel.row]?.plate ?? "", values: {}, prev: {} }
    : { name, values: drow?.values ?? null, prev: drow?.prev ?? {} };

  return <Stack spacing={1.5} id="district-book">
    <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
      <Breadcrumbs id="book-crumbs" sx={{ fontWeight: 600 }}>
        {crumbs.map((c) => <Link key={c.label} component="button" underline="hover" onClick={c.onClick}>{c.label}</Link>)}
        <Typography fontWeight={800} color="text.primary">{name}</Typography>
      </Breadcrumbs>
      <Box sx={{ flex: 1 }} />
      <ToggleButtonGroup size="small" exclusive value={mode} onChange={(_, v) => v && setMode(v)} id="book-mode">
        <ToggleButton value="week" sx={{ px: 1.5 }}>{t("st3_p_week")}</ToggleButton>
        <ToggleButton value="month" sx={{ px: 1.5 }}>{t("st3_p_month")}</ToggleButton>
      </ToggleButtonGroup>
      {mode === "week" ? <Stack direction="row" alignItems="center" id="book-week" sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
        <IconButton size="small" onClick={() => setWs(addDays(ws, -7))} aria-label={t("st3_prev")}><PrevIcon fontSize="small" /></IconButton>
        <Typography sx={{ minWidth: 130, textAlign: "center", fontWeight: 600, fontSize: 14 }} data-week={ws}>{dm(ws)}–{dmy(addDays(ws, 6))}</Typography>
        <IconButton size="small" onClick={() => setWs(addDays(ws, 7))} disabled={addDays(ws, 7) > today} aria-label={t("st3_next")}><NextIcon fontSize="small" /></IconButton>
      </Stack> : <MonthPicker value={ym} onChange={setYm} />}
    </Stack>
    {mx && <KpiStrip opts={opts} keys={pinned} setKeys={(k) => savePins(k.slice(0, KPI_MAX))} level={level} fmt={fmt} sortKey={sortKey} onSort={setSortKey}
      prevFrom={mx.prev_from} prevTo={mx.prev_to} id="book-kpis" />}
    <Stack direction="row" alignItems="center" sx={{ borderBottom: 1, borderColor: "divider" }}>
    <Tabs value={tab} onChange={(_, v: Tab3) => setTab(v)} id="book-tabs" variant="scrollable" scrollButtons="auto"
      sx={{ flex: 1, minWidth: 0, "& .MuiTab-root": { textTransform: "none", fontWeight: 700 } }}>
      <Tab value="mfy" label={t("st3_cov_mfy")} /><Tab value="msp" label="МСП" /><Tab value="kon" label={t("obj_kind_kon")} />
      <Tab value="tex" label={t("tex_title")} /><Tab value="groups" label={t("bk_g_title")} />
    </Tabs>
      {tab !== "mfy" && <Tooltip title={t("bk_xlsx_hint")}><span><Button size="small" variant="outlined" startIcon={<DownloadIcon />}
        disabled={exporting} onClick={doExport} id="book-xlsx">{t("bk_xlsx")}</Button></span></Tooltip>}
    </Stack>
    <Box sx={{ display: "grid", gap: 1.5, alignItems: "start", gridTemplateColumns: { xs: "1fr", lg: sel ? "minmax(0,1fr) 360px" : "minmax(0,1fr)" } }}>
      <Paper variant="outlined" sx={{ p: 1.5, minWidth: 0 }}>
        {tab === "mfy" ? <AgentMfy book district={district} districtName={name} months={[mfyMonth]} sheet0={mode === "week" ? ws : "hourly"}
          sel={sel?.t === "mah" ? sel.id : null} onPick={(id, n) => setSel(sel?.t === "mah" && sel.id === id ? null : { t: "mah", id, name: n })} />
          : tab === "groups" ? <GroupsGrid d={grp} kind={gk} setKind={setGk} />
          : tab === "tex" ? (!tex ? <CircularProgress size={24} /> : <TexGrid d={tex} sel={sel?.t === "tex" ? sel : null} onSel={(row, day) => setSel({ t: "tex", row, day })} />)
          : !objs ? <CircularProgress size={24} />
          : <ObjGrid d={objs} sel={sel?.t === "obj" ? sel : null} onSel={(row, day) => setSel({ t: "obj", kind: tab, row, day })} />}
      </Paper>
      {sel && <SidePanel onClose={() => setSel(null)} title={sel.t === "mah" ? sel.name : sel.t === "tex" ? tex?.rows[sel.row]?.plate ?? "" : objs?.rows[sel.row]?.name ?? ""}>
        {sel.t === "mah" ? <MahPanel m={mah} onOpenVehicle={onOpenVehicle} />
          : sel.t === "tex" ? <TexDayPanel x={texDay} canEdit={canEdit} onEditIdle={setIdleEdit} onOpenVehicle={onOpenVehicle} />
          : objs && <ObjPanel d={objs} row={sel.row} day={sel.day} />}
      </SidePanel>}
    </Box>
    {idleEdit && <IdleDialog row={idleEdit} onClose={() => setIdleEdit(null)} onSave={async (d) => {
      try { await gpsApi.setIdle(idleEdit.vehicle_id, d, district); setIdleEdit(null); toast(t("saved")); setRel((x) => x + 1); } catch (e) { fail(e); }
    }} />}
  </Stack>;
}

function SidePanel({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return <Paper variant="outlined" id="book-panel" sx={{ p: 1.5, position: { lg: "sticky" }, top: { lg: 80 } }}>
    <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
      <Typography sx={{ fontWeight: 800, flex: 1 }}>{title}</Typography>
      <IconButton size="small" onClick={onClose} aria-label="close" id="book-panel-close"><CloseIcon fontSize="small" /></IconButton>
    </Stack>
    {children}
  </Paper>;
}

/** Mahalla: biriktirilgan mashinalar, tayoqchalar holati, qamrab olinmaganlar, 14 kunlik kunlik qamrov %. */
function MahPanel({ m, onOpenVehicle }: { m: CoverageMahalla | null; onOpenVehicle?: (id: number) => void }) {
  const { t } = useI18n();
  const [map, setMap] = useState(false);
  if (!m) return <CircularProgress size={22} />;
  const labels: Record<StickStatus, string> = { ok: t("cov_st_ok"), prev: t("cov_st_prev"), tez: t("cov_st_tez"), yoq: t("cov_st_yoq") };
  const refs = m.vehicle_refs ?? [];
  const unc = m.sticks.filter((s) => s.status === "yoq" || s.status === "tez");
  const mx = 100;
  return <Stack spacing={1.25}>
    <Typography variant="body2" color="text.secondary" component="div">{t("bk_p_vehicles")}:{" "}
      {refs.length ? refs.map((v, i) => <span key={v.id}>{i > 0 && ", "}{onOpenVehicle
        ? <Tooltip title={t("bk_live")}><Link component="button" onClick={() => onOpenVehicle(v.id)} sx={{ fontWeight: 700 }} data-veh={v.id}>{v.plate}</Link></Tooltip>
        : <b>{v.plate}</b>}</span>) : <b>{m.vehicles.join(", ") || "—"}</b>}</Typography>
    {(m.boundary || m.sticks.length > 0) && <Button size="small" variant="outlined" startIcon={<MapIcon />} onClick={() => setMap(true)}
      sx={{ alignSelf: "flex-start" }} id="book-map">{t("bk_p_map")}</Button>}
    {map && <Dialog open onClose={() => setMap(false)} fullWidth maxWidth="md">
      <DialogTitle sx={{ display: "flex", alignItems: "center" }}><Box sx={{ flex: 1 }}>{m.name} · {dmy(m.day)}</Box>
        <IconButton onClick={() => setMap(false)} aria-label="close"><CloseIcon /></IconButton></DialogTitle>
      <DialogContent><Suspense fallback={<CircularProgress size={24} />}><CoverageMap boundary={m.boundary} sticks={m.sticks} labels={labels} /></Suspense></DialogContent>
    </Dialog>}
    <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
      <Chip size="small" color="success" variant="outlined" label={`${t("bk_p_ok")} ${m.counts.ok + m.counts.prev}`} />
      <Chip size="small" color="error" variant="outlined" label={`${t("bk_p_left")} ${m.counts.yoq + m.counts.tez}`} />
      <Chip size="small" sx={{ color: "#8e24aa", borderColor: "#8e24aa" }} variant="outlined" label={`${t("bk_p_fast")} ${m.counts.tez}`} />
      <Chip size="small" variant="outlined" label={`${t("bk_p_total")} ${m.total}`} />
    </Stack>
    <Box>
      <Typography variant="caption" color="text.secondary">{t("bk_p_unc", { n: unc.length })}</Typography>
      <Typography variant="body2" sx={{ fontFamily: "ui-monospace, monospace" }} id="book-unc">{unc.map((s) => s.name).join(", ") || "—"}</Typography>
    </Box>
    <Box>
      <Typography variant="caption" color="text.secondary">{t("bk_p_hist")}</Typography>
      <Stack direction="row" alignItems="flex-end" spacing={0.4} sx={{ height: 90, mt: 0.5 }} id="book-hist">
        {m.history.map((h) => <Tooltip key={h.day} title={`${dmy(h.day)}: ${h.pct == null ? "—" : h.pct + "%"}`}>
          <Box sx={{ flex: 1, height: `${Math.max(2, ((h.pct ?? 0) / mx) * 100)}%`, borderRadius: 0.5,
            bgcolor: h.pct == null ? "action.hover" : h.pct >= 80 ? "#2e7d32" : h.pct >= 50 ? "#f9a825" : "#d32f2f" }} />
        </Tooltip>)}
      </Stack>
      <Stack direction="row" justifyContent="space-between" sx={{ fontSize: 11, color: "text.secondary" }}>
        <span>{m.history[0] && dm(m.history[0].day)}</span><span>{m.history.length > 0 && dm(m.history[m.history.length - 1].day)}</span></Stack>
    </Box>
  </Stack>;
}

/** Obyekt (va kun): reja, holat, xizmat tashriflari (kirish / chiqish, mashina). */
function ObjPanel({ d, row, day }: { d: BookObjects; row: number; day: number | null }) {
  const { t } = useI18n();
  const r = d.rows[row];
  if (!r) return null;
  const cells = (day == null ? r.cells.map((c, i) => [c, i] as const) : [[r.cells[day], day] as const]).filter(([c]) => c) as [BookObjCell, number][];
  return <Stack spacing={1}>
    <Typography variant="body2" color="text.secondary">{r.mahalla ?? ""}{r.mahalla ? " · " : ""}{t("bk_p_plan_units")}: <b>{r.plan_units.join(", ") || "—"}</b></Typography>
    {day == null && <Typography variant="body2">{t("obj_k_plan")}: <b>{r.plan}</b> · {t("obj_st_bordi")}: <b>{r.done}</b> · {fmtPct(r.pct)}</Typography>}
    {!cells.length && <Typography variant="body2" color="text.secondary">{t("bk_p_no_day")}</Typography>}
    {cells.map(([c, i]) => <Box key={i} data-day={d.days[i].date} sx={{ borderTop: 1, borderColor: "divider", pt: 0.75 }}>
      <Stack direction="row" spacing={1} alignItems="center">
        <Typography sx={{ fontWeight: 700, fontSize: 14 }}>{d.days[i].wd} {dm(d.days[i].date)}</Typography>
        <Box component="span" sx={{ color: OBJ_MARK[c.s][1], fontWeight: 800 }}>{OBJ_MARK[c.s][0]} {t(OBJ_LABEL[c.s])}</Box>
      </Stack>
      {c.other.length > 0 && <Typography variant="caption" color="text.secondary">{t("bk_p_other")}: {c.other.join(", ")}</Typography>}
      {c.v.map((v, j) => <Typography key={j} variant="body2" sx={{ fontFamily: "ui-monospace, monospace" }}>{v.in ?? "?"}–{v.out ?? "…"} · {v.unit} · {hm(v.dur_s)}</Typography>)}
    </Box>)}
  </Stack>;
}
const fmtPct = (v: number | null) => (v == null ? "—" : `${v}%`);

/** Obyekt × kun: holat kartalari (bosilsa — filtr), jadval (✓ ≈ ✕ + ·), «Жами» — kunlik bajarilish %. */
function ObjGrid({ d, sel, onSel }: { d: BookObjects; sel: { row: number; day: number | null } | null; onSel: (row: number, day: number | null) => void }) {
  const { t } = useI18n();
  const [flt, setFlt] = useState<ObjectStatus | "plan" | null>(null);
  const cards: [ObjectStatus | "plan" | null, string, number | string][] = [["plan", t("obj_k_plan"), d.total.plan], ["bordi", `✓ ${t("obj_st_bordi")}`, d.total.done],
    ["boshqa", `≈ ${t("obj_st_boshqa")}`, d.total.other], ["bormadi", `✕ ${t("obj_st_bormadi")}`, d.total.missed],
    ["qoshimcha", `+ ${t("obj_st_qoshimcha")}`, d.total.extra], [null, t("obj_k_pct"), fmtPct(d.total.pct)]];
  const rows = d.rows.map((r, i) => [r, i] as const).filter(([r]) => !flt ? true : flt === "plan" ? r.plan > 0 : r.cells.some((c) => c?.s === flt));
  return <Stack spacing={1.5}>
    <Typography variant="caption" color="text.secondary">{t("bk_obj_hint")}</Typography>
    <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "repeat(2,1fr)", md: "repeat(6,1fr)" } }} id="book-obj-cards">
      {cards.map(([k, l, v]) => <Paper key={l} variant="outlined" data-card={k ?? "pct"} onClick={() => k && setFlt(flt === k ? null : k)}
        sx={{ p: 1.25, cursor: k ? "pointer" : "default", borderColor: flt === k && k ? "primary.main" : "divider", outline: flt === k && k ? "2px solid" : "none",
          outlineColor: "primary.main" }}>
        <Typography variant="caption" sx={{ color: k && k !== "plan" ? OBJ_MARK[k][1] : "text.secondary", fontWeight: 700 }}>{l}</Typography>
        <Typography sx={{ fontFamily: "ui-monospace, monospace", fontSize: 22, fontWeight: 700 }}>{v}</Typography>
      </Paper>)}
    </Box>
    <XTable big id="book-obj" maxHeight="70vh">
      <thead><tr>
        <XTh w={190}>{d.kind === "msp" ? "МСП" : t("obj_kind_kon")}</XTh><XTh w={120}>{t("bk_p_plan_units")}</XTh>
        {d.days.map((x) => <XTh key={x.date} center w={44} sx={{ whiteSpace: "pre-line" }}>{`${x.wd}\n${dm(x.date)}`}</XTh>)}
        <XTh num w={70}>Режада</XTh><XTh num w={70}>Борилди</XTh><XTh num w={70}>%</XTh>
      </tr></thead>
      <tbody>
        {rows.map(([r, i]) => <tr key={r.name} data-obj={r.id ?? r.name}>
          <XTd sx={{ bgcolor: sel?.row === i && sel.day == null ? "action.selected" : undefined }}>
            <Link component="button" underline="hover" onClick={() => onSel(i, null)} sx={{ fontWeight: 600, textAlign: "left" }}>{r.name}</Link>
            {r.mahalla && <Typography variant="caption" color="text.secondary" sx={{ display: "block" }}>{r.mahalla}</Typography>}</XTd>
          <XTd sx={{ fontSize: 13 }}>{r.plan_units.join(", ")}</XTd>
          {r.cells.map((c, j) => <XTd key={j} center sx={{ p: "0 !important", bgcolor: sel?.row === i && sel.day === j ? "action.selected" : undefined }}>
            {c ? <Box component="button" type="button" onClick={() => onSel(i, j)} data-cell={c.s} title={t(OBJ_LABEL[c.s])}
              sx={{ all: "unset", cursor: "pointer", display: "block", width: "100%", py: 0.9, fontWeight: 800, fontSize: 16, color: OBJ_MARK[c.s][1],
                "&:hover": { bgcolor: "action.hover" } }}>{OBJ_MARK[c.s][0]}</Box> : null}
          </XTd>)}
          <XTd num>{r.plan}</XTd><XTd num>{r.done}</XTd><XTd num>{r.pct == null ? "—" : <Pct v={r.pct / 100} />}</XTd>
        </tr>)}
        <tr className="xt-total"><XTd>{t("st3_total")}</XTd><XTd />
          {d.day_total.map((x, j) => <XTd key={j} center sx={{ fontSize: 13 }}>{x.computed && x.pct != null ? `${Math.round(x.pct)}%` : ""}</XTd>)}
          <XTd num>{d.total.plan}</XTd><XTd num>{d.total.done}</XTd><XTd num>{d.total.pct == null ? "—" : <Pct v={d.total.pct / 100} />}</XTd></tr>
      </tbody>
    </XTable>
    <Typography variant="caption" color="text.secondary">{t("bk_obj_legend")}</Typography>
  </Stack>;
}
