/** G3b: bazadan hisoblangan hisobot natijasi — ko'rsatkichlar, Jadval (guruhlash bilan) / Grafik / Xarita, borilmaganlar, SmartGPS bilan farq. */
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, Tab, Tabs, Typography } from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import PrintIcon from "@mui/icons-material/Print";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { geozonesApi, reportsApi, trailsApi, type OwnQuery } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import { usePaged } from "@/components/Pager";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { printTables } from "@/lib/printTable";
import { clock, dur, localIso } from "@/lib/trail";
import type { GzShape, OwnKind, OwnReportData, OwnRow } from "@/types";
import type { ReportMark } from "@/components/map/ReportMap";

const ReportMap = lazy(() => import("@/components/map/ReportMap"));
type Group = "none" | "vehicle" | "day" | "zone";
const BAND_COLOR = ["#f59e0b", "#ea580c", "#dc2626"], BANDS = ["65–75", "76–90", "91+"];
const MARKS_MAX = 2000, PRINT_MAX = 3000;
const dm = (d: string) => `${d.slice(8, 10)}.${d.slice(5, 7)}`;
const secs = (r: OwnRow) => (r.t1 ?? r.t0) - r.t0;

export function OwnReport({ kind, q, d, sub, districtId, folder, canZones }: { kind: OwnKind; q: OwnQuery; d: OwnReportData; sub: string; districtId: number; folder: { id: number; whole: boolean } | null; canZones: boolean }) {
  const { t, tErr } = useI18n();
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const [tab, setTab] = useState<"table" | "chart" | "map">("table");
  const [group, setGroup] = useState<Group>("none");
  const [open, setOpen] = useState<string | null>(null);
  const [missed, setMissed] = useState(false);
  const [diff, setDiff] = useState(false);
  const [busy, setBusy] = useState(false);
  const [shapes, setShapes] = useState<GzShape[]>([]);
  const [line, setLine] = useState<[number, number][]>([]);
  const plate = (r: OwnRow) => d.vehicles[r.vid] ?? "";
  const zone = (r: OwnRow) => (r.z != null ? d.zones[r.z] : undefined);
  const gName = (g: Group) => t(g === "zone" && kind === "geo" ? "rp_folder" : (`rp_g_${g}` as MessageKey));
  const title = t(`rp_k_${kind}` as MessageKey);

  // ustunlar: [kalit, sarlavha, qiymat (tartib), matn, raqammi]
  const cols = useMemo<[string, MessageKey, (r: OwnRow) => string | number | null, (r: OwnRow) => string, boolean][]>(() => {
    const at: [string, MessageKey, (r: OwnRow) => number, (r: OwnRow) => string, boolean] = ["t0", kind === "geo" ? "rp_c_in" : kind === "speed" ? "trl_c_at" : "trl_c_start", (r) => r.t0, (r) => `${dm(r.day)} ${clock(r.t0)}`, false];
    const end: typeof at = ["t1", kind === "geo" ? "rp_c_out" : "trl_c_end", (r) => r.t1 ?? 0, (r) => clock(r.t1 ?? r.t0), false];
    const len: typeof at = ["dur", kind === "geo" ? "rp_c_inside" : "trl_c_dur", secs, (r) => (secs(r) < 60 ? `${secs(r)} s` : dur(secs(r))), true];
    const p: [string, MessageKey, (r: OwnRow) => string, (r: OwnRow) => string, boolean] = ["plate", "rp_c_vehicle", plate, plate, false];
    const z: typeof p = ["zone", "rp_c_zone", (r) => zone(r)?.name ?? "", (r) => zone(r)?.name ?? "", false];
    if (kind === "geo") return [p, z, ["path", "rp_c_path", (r) => zone(r)?.path ?? "", (r) => zone(r)?.path ?? "", false], at, end, len, ["km", "rp_c_km_in", (r) => r.km ?? 0, (r) => String(r.km ?? 0), true]];
    if (kind === "trips") return [p, at, end, len, ["km", "trl_c_km", (r) => r.km ?? 0, (r) => String(r.km ?? 0), true], ["vmax", "trl_c_vmax", (r) => r.vmax ?? 0, (r) => String(r.vmax ?? 0), true], ["idle", "rp_c_idle", (r) => r.idle ?? 0, (r) => dur(r.idle ?? 0), true]];
    if (kind === "stops") return [p, at, end, len, z];
    return [p, at, ["v", "trl_c_vmax", (r) => r.v ?? 0, (r) => String(r.v ?? 0), true], ["band", "rp_c_band", (r) => r.band ?? 0, (r) => BANDS[r.band ?? 0], false]];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, d]);
  const l = useList(d.rows, { cols: Object.fromEntries(cols.map((c) => [c[0], c[2]])), text: (r) => [plate(r), zone(r)?.name, zone(r)?.path], reset: d, searchId: "rp-search" });

  const keyOf = (r: OwnRow, g: Group) => (g === "day" ? r.day : g === "zone" ? (kind === "geo" ? zone(r)?.path.split(" › ")[0] || t("rp_no_group") : zone(r)?.name || t("rp_no_zone")) : plate(r));
  const groupsOf = (g: Group) => {
    const m = new Map<string, { key: string; n: number; s: number; km: number; b: number[]; rows: OwnRow[] }>();
    for (const r of l.shown) {
      const k = keyOf(r, g);
      let x = m.get(k);
      if (!x) m.set(k, x = { key: k, n: 0, s: 0, km: 0, b: [0, 0, 0], rows: [] });
      x.n++; x.s += secs(r); x.km += r.km ?? 0; x.rows.push(r);
      if (r.band != null) x.b[r.band]++;
    }
    return [...m.values()].sort((a, b) => a.key.localeCompare(b.key, "ru", { numeric: true }));
  };
  const groups = useMemo(() => (group === "none" ? [] : groupsOf(group)), [group, l.shown]); // eslint-disable-line react-hooks/exhaustive-deps
  const gp = usePaged(groups, `${group}|${l.q}`);
  const chart = useMemo(() => (tab !== "chart" ? [] : groupsOf(group === "none" ? "vehicle" : group).slice(0, 60).map((g) => ({ label: group === "day" ? dm(g.key) : g.key, n: g.n, h: Math.round(g.s / 360) / 10, km: Math.round(g.km * 10) / 10, b0: g.b[0], b1: g.b[1], b2: g.b[2] }))), [tab, group, l.shown]); // eslint-disable-line react-hooks/exhaustive-deps
  const miss = useList(d.missed, { cols: { name: (z) => z.name, path: (z) => z.path }, text: (z) => [z.name, z.path], reset: d });

  useEffect(() => { setLine([]); setOpen(null); }, [d]);
  useEffect(() => {
    if (tab !== "map" || kind !== "geo" || !canZones || !folder) { setShapes([]); return; }
    let on = true;
    geozonesApi.shapes([folder.id], folder.whole ? [districtId] : []).then((r) => { if (on) setShapes(r.zones.filter((z) => d.zones[z.id] || d.missed?.some((m) => m.id === z.id))); }).catch(fail);
    return () => { on = false; };
  }, [tab, kind, d]); // eslint-disable-line react-hooks/exhaustive-deps
  const visited = useMemo(() => new Set((d.missed ? shapes.filter((z) => !d.missed!.some((m) => m.id === z.id)) : []).map((z) => z.id)), [shapes, d]);
  const marks = useMemo<ReportMark[]>(() => (tab !== "map" ? [] : l.shown.slice(0, MARKS_MAX).flatMap((r, i) => (!r.a ? [] : [{
    key: `${r.vid}-${r.t0}-${i}`, at: r.a, color: kind === "speed" ? BAND_COLOR[r.band ?? 0] : kind === "stops" ? "#475569" : "#16a34a",
    tip: `${plate(r)} · ${dm(r.day)} ${clock(r.t0)}${kind === "speed" ? ` · ${t("trl_kmh", { n: r.v ?? 0 })}` : `–${clock(r.t1 ?? r.t0)} · ${dur(secs(r))}`}` },
    ...(r.b ? [{ key: `${r.vid}-${r.t0}-${i}b`, at: r.b, color: "#dc2626", tip: `${plate(r)} · ${dm(r.day)} ${clock(r.t1 ?? r.t0)}` }] : [])]))), [tab, l.shown]); // eslint-disable-line react-hooks/exhaustive-deps

  const show = async (r: OwnRow) => {  // qator bosilsa — xaritada o'sha paytdagi izi
    setTab("map");
    const pad = kind === "speed" ? 60 : 0, a = r.t0 - pad, b = (r.t1 ?? r.t0) + pad;
    try {
      const x = await trailsApi.list({ vehicles: String(r.vid), t_from: localIso(a), t_to: localIso(b + 60) });
      setLine(x.traces.flatMap((tr) => tr.points.filter((p) => p[3] >= a && p[3] <= b).map((p) => [p[0], p[1]] as [number, number])));
    } catch (e) { fail(e); }
  };
  const excel = async () => { setBusy(true); try { await reportsApi.ownExport(kind, q); } catch (e) { fail(e); } finally { setBusy(false); } };
  const print = () => {
    if (l.shown.length > PRINT_MAX) { toast(t("rp_print_max", { n: PRINT_MAX }), "error"); return; }
    if (!printTables(title, sub, [{ head: cols.map((c) => t(c[1])), rows: l.shown.map((r) => cols.map((c) => c[3](r))) }])) toast(t("rp_popup"), "error");
  };
  const gone = d.days.all - d.days.full - d.days.shift;
  const kpi: [string, string, (() => void)?][] = kind === "geo"
    ? [[t("rp_n_geo"), String(d.total.n)], [t("rp_n_visited"), `${(d.zones_total ?? 0) - (d.missed?.length ?? 0)} / ${d.zones_total ?? 0}`], [t("rp_n_inside"), dur(d.total.s)], [t("rp_n_missed"), String(d.missed?.length ?? 0), () => setMissed(true)]]
    : kind === "trips" ? [[t("trl_l_trips"), String(d.total.n)], [t("trl_c_km"), String(d.total.km)], [t("rp_n_time"), dur(d.total.s)]]
      : kind === "stops" ? [[t("trl_l_stops"), String(d.total.n)], [t("rp_n_time"), dur(d.total.s)]]
        : [[t("trl_l_over"), String(d.total.n)], ...BANDS.map((b, i): [string, string] => [t("trl_kmh", { n: b }), String(d.rows.filter((r) => r.band === i).length)])];
  const row = (r: OwnRow, i: number) => <Box component="tr" key={`${r.vid}-${r.t0}-${r.z ?? ""}-${i}`} data-rp-row onClick={() => show(r)} sx={{ cursor: "pointer" }}>
    {cols.map((c) => <XTd key={c[0]} num={c[4]}>{c[3](r)}</XTd>)}</Box>;

  return <Stack spacing={1.5} id="rp-own">
    <Paper variant="outlined" sx={{ p: 1.5 }}><Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
      <Box sx={{ flex: "1 1 260px" }}><Typography variant="h6">{title}</Typography><Typography variant="body2" color="text.secondary">{sub}</Typography></Box>
      {d.diff && <Chip clickable data-action="rp-diff" onClick={() => setDiff(true)} color={d.diff.pct == null ? "default" : d.diff.pct <= 2 ? "success" : d.diff.pct <= 5 ? "warning" : "error"} variant="outlined"
        label={d.diff.pct == null ? t("rp_diff_title") : t("rp_diff", { n: d.diff.pct })} />}
      <Button variant="outlined" size="small" startIcon={<DownloadIcon />} disabled={busy} onClick={excel} data-action="rp-excel">Excel</Button>
      <Button variant="outlined" size="small" startIcon={<PrintIcon />} disabled={!l.shown.length} onClick={print} data-action="rp-print">{t("rp_print")}</Button>
    </Stack></Paper>
    {gone > 0 && <Alert severity="info" id="rp-gone">{t("rp_gone", { n: gone, all: d.days.all })}</Alert>}
    {d.days.shift > 0 && <Alert severity="info">{t("rp_shift", { n: d.days.shift })}</Alert>}
    {d.truncated && <Alert severity="warning">{t("rp_truncated", { n: d.rows.length })}</Alert>}
    <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))" }}>{kpi.map(([a, b, f]) => <Paper key={a} variant="outlined" onClick={f} data-rp-kpi={a}
      sx={{ p: 1.25, ...(f ? { cursor: "pointer", "&:hover": { borderColor: "primary.main" } } : {}) }}><Typography variant="caption" color="text.secondary">{a}</Typography><Typography variant="h6">{b}</Typography></Paper>)}</Box>
    <Tabs value={tab} onChange={(_, v) => setTab(v)}>{(["table", "chart", "map"] as const).map((k) => <Tab key={k} value={k} label={t(`rp_t_${k}` as MessageKey)} data-rp-tab={k} />)}</Tabs>
    <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" alignItems="center">
      {l.search}
      {tab !== "map" && <><Typography variant="body2" color="text.secondary">{t("rp_group")}</Typography>
        {(["none", "vehicle", "day", ...(kind === "geo" || kind === "stops" ? ["zone"] : [])] as Group[]).map((g) => <Chip key={g} size="small" clickable data-rp-group={g} color={group === g ? "primary" : "default"} variant={group === g ? "filled" : "outlined"}
          label={gName(g)} onClick={() => { setGroup(g); setOpen(null); }} />)}</>}
    </Stack>
    {tab === "table" && (!l.shown.length ? <Typography color="text.secondary">{t("trl_none")}</Typography> : group === "none" ? <>
      <XTable><thead><tr>{cols.map((c) => <XTh key={c[0]} num={c[4]}><SortLabel s={l.s} k={c[0]}>{t(c[1])}</SortLabel></XTh>)}</tr></thead><tbody>{l.rows.map(row)}</tbody></XTable>{l.pager}</>
      : <><XTable><thead><tr><XTh>{gName(group)}</XTh><XTh num>{t("rp_count")}</XTh>{kind !== "speed" && <XTh num>{t("rp_n_time")}</XTh>}{(kind === "geo" || kind === "trips") && <XTh num>{t("trl_c_km")}</XTh>}
        {kind === "speed" && BANDS.map((b) => <XTh key={b} num>{b}</XTh>)}</tr></thead>
        <tbody>{gp.rows.map((g) => [<Box component="tr" key={g.key} data-rp-g={g.key} onClick={() => setOpen(open === g.key ? null : g.key)} sx={{ cursor: "pointer" }}>
          <XTd><b>{open === g.key ? "▾ " : "▸ "}{group === "day" ? dm(g.key) : g.key}</b></XTd><XTd num>{g.n}</XTd>{kind !== "speed" && <XTd num>{dur(g.s)}</XTd>}{(kind === "geo" || kind === "trips") && <XTd num>{g.km.toFixed(1)}</XTd>}
          {kind === "speed" && g.b.map((x, i) => <XTd key={i} num>{x}</XTd>)}</Box>,
          open === g.key && <tr key={`${g.key}-o`}><XTd cs={5}><Sub rows={g.rows} cols={cols.map((c) => [c[1], c[4]])} row={row} /></XTd></tr>])}</tbody></XTable>{gp.pager}</>)}
    {tab === "chart" && <Paper variant="outlined" sx={{ p: 1.5, height: 380 }} id="rp-chart"><ResponsiveContainer><BarChart data={chart} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
      <CartesianGrid vertical={false} strokeOpacity={0.3} /><XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} /><YAxis tickLine={false} axisLine={false} fontSize={12} width={44} allowDecimals={kind !== "speed"} /><Tooltip /><Legend />
      {kind === "speed" ? BANDS.map((b, i) => <Bar key={b} dataKey={`b${i}`} stackId="b" name={t("trl_kmh", { n: b })} fill={BAND_COLOR[i]} />)
        : kind === "trips" ? <Bar dataKey="km" name={t("trl_c_km")} fill="#1f8a4c" radius={[4, 4, 0, 0]} />
          : <Bar dataKey="h" name={t("rp_hours")} fill="#1f8a4c" radius={[4, 4, 0, 0]} />}</BarChart></ResponsiveContainer></Paper>}
    {tab === "map" && <><Suspense fallback={<Box sx={{ height: 560, display: "grid", placeItems: "center" }}><CircularProgress /></Box>}>
      <ReportMap marks={marks} zones={shapes} visited={visited} line={line} fitKey={`${JSON.stringify(q)}-${shapes.length}`} district={districtId} /></Suspense>
      <Typography variant="body2" color="text.secondary">{t(kind === "geo" ? "rp_map_geo" : "rp_map_hint")}</Typography></>}

    <Dialog open={missed} onClose={() => setMissed(false)} maxWidth="md" fullWidth id="rp-missed"><DialogTitle>{t("rp_n_missed")} · {d.missed?.length ?? 0}</DialogTitle><DialogContent>
      <Box sx={{ my: 1 }}>{miss.search}</Box><XTable><thead><tr><XTh><SortLabel s={miss.s} k="name">{t("rp_c_zone")}</SortLabel></XTh><XTh><SortLabel s={miss.s} k="path">{t("rp_c_path")}</SortLabel></XTh></tr></thead>
        <tbody>{miss.rows.map((z) => <tr key={z.id}><XTd>{z.name}</XTd><XTd>{z.path}</XTd></tr>)}</tbody></XTable>{miss.pager}</DialogContent>
      <DialogActions><Button onClick={() => setMissed(false)}>{t("close")}</Button></DialogActions></Dialog>
    {d.diff && <Dialog open={diff} onClose={() => setDiff(false)} maxWidth="sm" fullWidth id="rp-diff"><DialogTitle>{t("rp_diff_title")}</DialogTitle><DialogContent>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{t(kind === "trips" ? "rp_diff_km" : "rp_diff_over", { n: d.diff.days })}</Typography>
      <XTable><thead><tr><XTh>{t("rp_c_vehicle")}</XTh><XTh num>{t("rp_own")}</XTh><XTh num>SmartGPS</XTh><XTh num>{t("rp_diff_col")}</XTh><XTh num>{t("rp_g_day")}</XTh></tr></thead><tbody>
        {d.diff.rows.map((r) => <tr key={r.plate}><XTd>{r.plate}</XTd><XTd num>{r.own}</XTd><XTd num>{r.smart}</XTd><XTd num>{r.smart ? `${(((r.own - r.smart) / r.smart) * 100).toFixed(1)}%` : "—"}</XTd><XTd num>{r.days}</XTd></tr>)}
        <tr className="xt-total"><XTd>{t("rp_total")}</XTd><XTd num>{d.diff.own}</XTd><XTd num>{d.diff.smart}</XTd><XTd num>{d.diff.pct == null ? "—" : `${d.diff.own < d.diff.smart ? "-" : ""}${d.diff.pct.toFixed(1)}%`}</XTd><XTd num>{d.diff.days}</XTd></tr></tbody></XTable></DialogContent>
      <DialogActions><Button onClick={() => setDiff(false)}>{t("close")}</Button></DialogActions></Dialog>}
  </Stack>;
}

function Sub({ rows, cols, row }: { rows: OwnRow[]; cols: [MessageKey, boolean][]; row: (r: OwnRow, i: number) => JSX.Element }) {
  const { t } = useI18n();
  const pg = usePaged(rows);
  return <><XTable><thead><tr>{cols.map((c) => <XTh key={c[0]} num={c[1]}>{t(c[0])}</XTh>)}</tr></thead><tbody>{pg.rows.map(row)}</tbody></XTable>{pg.pager}</>;
}
