/** «Hisobotlar» (G3, 2026-12-23) — SmartGPS «Reports» o'rnida. O'z hisobimiz (bazadagi izlardan, darhol) va admin belgilagan SmartGPS
 * shablonlari (navbat, gps-worker bajaradi). Server: services/gps/reports.py, reports_own.py. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Autocomplete, Box, Button, Chip, CircularProgress, Divider, IconButton, LinearProgress, List, ListItemButton, ListItemText, ListSubheader, MenuItem, Paper, Stack, TextField, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import { geozonesApi, reportsApi, type OwnQuery } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { OwnReport } from "@/components/gps/OwnReport";
import { SmartReport } from "@/components/gps/SmartReport";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { dayAt, localIso } from "@/lib/trail";
import type { OwnKind, OwnReportData, ReportOptions, SmartReport as SReport, SmartReportFull } from "@/types";

const KINDS: OwnKind[] = ["geo", "trips", "stops", "speed"];
type Period = "today" | "yesterday" | "week" | "month" | "custom";
const spanOf = (p: Exclude<Period, "custom">): [string, string] => {
  const d = dayAt();
  return p === "today" ? [`${d}T00:00`, `${dayAt(1)}T00:00`] : p === "yesterday" ? [`${dayAt(-1)}T00:00`, `${d}T00:00`]
    : p === "week" ? [`${dayAt(-7)}T00:00`, `${d}T00:00`] : [`${d.slice(0, 8)}01T00:00`, `${dayAt(1)}T00:00`];
};
const epoch = (s: string) => Math.floor(Date.parse(`${s}:00+05:00`) / 1000);
const nice = (s: string) => `${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(0, 4)} ${s.slice(11, 16)}`;
const ERR = new Set(["no_source", "no_template", "need_group", "need_vehicles", "no_link", "timeout", "worker_restart"]);

export function ReportsTab({ districtId, districts, canZones }: { districtId?: number; districts: { id: number; name: string }[]; canZones: boolean }) {
  const [own, setOwn] = useState<number | null>(null);
  const { t } = useI18n();
  const did = districtId ?? own;
  return <Stack spacing={1.5} id="reports">
    {districtId == null && <Autocomplete size="small" sx={{ maxWidth: 360 }} id="rp-district" options={districts} getOptionLabel={(d) => d.name} isOptionEqualToValue={(a, b) => a.id === b.id}
      value={districts.find((d) => d.id === own) ?? null} onChange={(_, v) => setOwn(v?.id ?? null)} renderInput={(p) => <TextField {...p} label={t("district")} />} />}
    {did == null ? <Typography color="text.secondary">{t("gr_pick_district")}</Typography> : <Body key={did} did={did} name={districts.find((d) => d.id === did)?.name ?? ""} canZones={canZones} />}
  </Stack>;
}

function Body({ did, name, canZones }: { did: number; name: string; canZones: boolean }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const errText = useCallback((e: string) => (ERR.has(e) ? t(`rp_e_${e}` as MessageKey) : e), [t]);
  const [opt, setOpt] = useState<ReportOptions | null>(null);
  const [folders, setFolders] = useState<{ id: number; label: string; total: number; whole: boolean }[]>([]);
  const [pick, setPick] = useState<{ own?: OwnKind; tpl?: string }>({ own: canZones ? "geo" : "trips" });
  const [veh, setVeh] = useState<number[]>([]);
  const [group, setGroup] = useState<number | "">("");
  const [folder, setFolder] = useState<number | null>(null);
  const [minS, setMinS] = useState(0);
  const [period, setPeriod] = useState<Period>("yesterday");
  const [[from, to], setSpan] = useState<[string, string]>(() => spanOf("yesterday"));
  const [busy, setBusy] = useState(false);
  const [recent, setRecent] = useState<SReport[]>([]);
  const [own, setOwn] = useState<{ kind: OwnKind; q: OwnQuery; d: OwnReportData; sub: string } | null>(null);
  const [smart, setSmart] = useState<SmartReportFull | null>(null);
  const wait = useRef<number | null>(null);  // shu so'rov tayyor bo'lsa — o'zi ochiladi

  useEffect(() => { reportsApi.options(did).then(setOpt).catch(fail); }, [did, fail]);
  useEffect(() => {
    if (!canZones) return;
    geozonesApi.tree(did).then((tr) => {
      const by = new Map(tr.nodes.map((n) => [n.id, n]));
      const list = tr.nodes.filter((n) => n.district_id === did).map((n) => {
        const path: string[] = [];
        for (let p: typeof n | undefined = n; p && (p.level === "group" || p === n); p = p.parent_id != null ? by.get(p.parent_id) : undefined) path.unshift(p.name);
        return { id: n.id, label: path.join(" › "), total: n.total + (n.ungrouped ?? 0), whole: n.level === "district" };
      }).sort((a, b) => Number(b.whole) - Number(a.whole) || a.label.localeCompare(b.label, "ru"));
      setFolders(list);
      setFolder((f) => f ?? list[0]?.id ?? null);
    }).catch(fail);
  }, [did, canZones, fail]);

  const openSmart = useCallback((id: number) => reportsApi.get(id).then((r) => { setOwn(null); setSmart(r); }).catch(fail), [fail]);
  const load = useCallback(() => reportsApi.recent(did).then((r) => {
    setRecent(r.items);
    const w = r.items.find((x) => x.id === wait.current);
    if (w && (w.status === "done" || w.status === "error")) { wait.current = null; if (w.status === "done") openSmart(w.id); else toast(errText(w.error ?? ""), "error"); }
  }).catch(() => undefined), [did, openSmart, errText]);
  useEffect(() => { load(); }, [load]);
  const active = recent.some((r) => r.status === "queued" || r.status === "running");
  useEffect(() => { const h = window.setInterval(load, active ? 3000 : 30_000); return () => window.clearInterval(h); }, [load, active]);

  const tpl = opt?.templates.find((x) => x.name === pick.tpl);
  const days = from && to ? (epoch(to) - epoch(from)) / 86400 : 0;
  const badPeriod = !(days > 0) || days > (opt?.max_days ?? 31);
  const plates = useMemo(() => new Map(opt?.vehicles.map((v) => [v.id, v.plate])), [opt]);
  const who = (ids: number[]) => (!ids.length ? t("rp_all_vehicles") : ids.length <= 3 ? ids.map((i) => plates.get(i)).join(", ") : t("rp_n_vehicles", { n: ids.length }));
  const run = async () => {
    setBusy(true);
    try {
      if (pick.own) {
        const q: OwnQuery = { district_id: did, vehicles: veh.join(","), t_from: from, t_to: to, folder: pick.own === "geo" ? folder ?? undefined : undefined, min_s: pick.own === "geo" || pick.own === "stops" ? minS : 0 };
        const d = await reportsApi.own(pick.own, q);
        setSmart(null);
        setOwn({ kind: pick.own, q, d, sub: [name, who(veh), pick.own === "geo" ? folders.find((f) => f.id === folder)?.label : null, `${nice(from)} – ${nice(to)}`].filter(Boolean).join(" · ") });
      } else if (tpl) {
        const ids = veh.length ? veh : (opt?.vehicles ?? []).filter((v) => v.gps).map((v) => v.id);
        const r = await reportsApi.create({ district_id: did, template: tpl.name, vehicle_ids: tpl.group ? [] : ids, group_id: tpl.group && group !== "" ? group : null, t_from: epoch(from), t_to: epoch(to) });
        wait.current = r.id;
        toast(t("rp_queued"));
        await load();
      }
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const drop = async (id: number) => { try { await reportsApi.remove(id); if (smart?.id === id) setSmart(null); if (wait.current === id) wait.current = null; await load(); } catch (e) { fail(e); } };
  if (!opt) return <CircularProgress />;
  const span = (r: SReport) => `${nice(localIso(r.t_from))} – ${nice(localIso(r.t_to))}`;

  return <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", md: "330px minmax(0, 1fr)" }, alignItems: "start" }}>
    <Paper variant="outlined" sx={{ p: 1.5 }}><Stack spacing={1.25}>
      <List dense disablePadding sx={{ mx: -1.5, maxHeight: 560, overflow: "auto" }} id="rp-kinds">
        <ListSubheader disableSticky sx={{ lineHeight: "28px" }}>{t("rp_own_title")}</ListSubheader>
        {KINDS.filter((k) => k !== "geo" || canZones).map((k) => <ListItemButton key={k} selected={pick.own === k} data-rp-kind={k} onClick={() => setPick({ own: k })}>
          <ListItemText primary={t(`rp_k_${k}` as MessageKey)} secondary={t(`rp_h_${k}` as MessageKey)} /></ListItemButton>)}
        <ListSubheader disableSticky sx={{ lineHeight: "28px" }}>{t("rp_smart_title")}</ListSubheader>
        {opt.templates.map((x) => <ListItemButton key={x.name} selected={pick.tpl === x.name} data-rp-tpl={x.name} onClick={() => setPick({ tpl: x.name })}><ListItemText primary={x.name} secondary={x.group ? t("rp_for_group") : t("rp_for_vehicle")} /></ListItemButton>)}
        {!opt.templates.length && <Typography variant="body2" color="text.secondary" sx={{ px: 2, pb: 1 }}>{t(opt.connected ? "rp_no_tpl" : "rp_e_no_source")}</Typography>}
      </List>
      {pick.own && !opt.trails && <Alert severity="info">{t("rp_no_trails")}</Alert>}
      {tpl?.group ? <TextField select size="small" label={t("rp_unit_group")} value={group} id="rp-group" onChange={(e) => setGroup(Number(e.target.value))}>
        {opt.groups.map((g) => <MenuItem key={g.id} value={g.id}>{g.name} ({g.count})</MenuItem>)}</TextField>
        : <Autocomplete multiple size="small" id="rp-vehicles" limitTags={4} disableCloseOnSelect options={opt.vehicles.filter((v) => pick.own || v.gps)} getOptionLabel={(v) => v.plate} isOptionEqualToValue={(a, b) => a.id === b.id}
          value={opt.vehicles.filter((v) => veh.includes(v.id))} onChange={(_, v) => setVeh(v.map((x) => x.id))}
          renderInput={(p) => <TextField {...p} label={t("rp_vehicles")} placeholder={veh.length ? undefined : t("rp_all_vehicles")} InputLabelProps={{ shrink: true }} />} />}
      {pick.own === "geo" && <Autocomplete size="small" id="rp-folder" options={folders} getOptionLabel={(f) => `${f.label} (${f.total})`} isOptionEqualToValue={(a, b) => a.id === b.id} getOptionKey={(f) => f.id}
        value={folders.find((f) => f.id === folder) ?? null} onChange={(_, v) => setFolder(v?.id ?? null)} renderInput={(p) => <TextField {...p} label={t("rp_folder")} />} />}
      {(pick.own === "geo" || pick.own === "stops") && <TextField select size="small" label={t("rp_min")} value={minS} id="rp-min" onChange={(e) => setMinS(Number(e.target.value))}>
        {[0, 60, 120, 300, 600, 1800].filter((x) => pick.own === "geo" || x === 0 || x >= 600).map((x) => <MenuItem key={x} value={x}>{x ? t("rp_min_n", { n: x / 60 }) : t("rp_min_any")}</MenuItem>)}</TextField>}
      <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">{(["today", "yesterday", "week", "month"] as const).map((p) => <Chip key={p} clickable size="small" data-rp-period={p} color={period === p ? "primary" : "default"} variant={period === p ? "filled" : "outlined"}
        label={t((p === "month" ? "rp_p_month" : `trl_p_${p}`) as MessageKey)} onClick={() => { setPeriod(p); setSpan(spanOf(p)); }} />)}</Stack>
      <TextField size="small" type="datetime-local" label={t("trl_from")} value={from} InputLabelProps={{ shrink: true }} onChange={(e) => { setPeriod("custom"); setSpan([e.target.value, to]); }} />
      <TextField size="small" type="datetime-local" label={t("trl_to")} value={to} InputLabelProps={{ shrink: true }} error={badPeriod} helperText={badPeriod ? t("rp_period", { n: opt.max_days }) : undefined} onChange={(e) => { setPeriod("custom"); setSpan([from, e.target.value]); }} />
      <Button variant="contained" disableElevation data-action="rp-run" disabled={busy || badPeriod || (!pick.own && !tpl) || (pick.own === "geo" && folder == null) || (!!tpl?.group && group === "")} onClick={run}
        startIcon={busy ? <CircularProgress size={16} color="inherit" /> : undefined}>{t("rp_run")}</Button>
      <Divider />
      <Typography variant="subtitle2">{t("rp_recent")}</Typography>
      <Stack spacing={0.5} id="rp-recent" sx={{ maxHeight: 320, overflow: "auto" }}>{recent.map((r) => <Stack key={r.id} direction="row" alignItems="center" data-rp-job={r.id} data-status={r.status}
        sx={{ borderRadius: 1, px: 1, py: 0.5, bgcolor: smart?.id === r.id ? "action.selected" : undefined, cursor: r.status === "done" ? "pointer" : undefined, "&:hover": { bgcolor: "action.hover" } }} onClick={() => r.status === "done" && openSmart(r.id)}>
        <Box sx={{ flex: 1, minWidth: 0 }}><Typography variant="body2" noWrap>{r.template} · {r.title}</Typography>
          <Typography variant="caption" color="text.secondary" component="div">{span(r)}{r.by && !r.mine ? ` · ${r.by}` : ""}</Typography>
          <Typography variant="caption" component="div" color={r.status === "error" ? "error" : r.status === "done" ? "success.main" : "warning.main"}>
            {r.status === "error" ? errText(r.error ?? "") : r.status === "running" ? t("rp_s_running", { a: r.done, b: r.total }) : t(`rp_s_${r.status}` as MessageKey)}</Typography>
          {r.status === "running" && <LinearProgress variant={r.total ? "determinate" : "indeterminate"} value={r.total ? (r.done / r.total) * 100 : undefined} />}</Box>
        {r.can_delete && <IconButton size="small" aria-label={t("delete")} onClick={(e) => { e.stopPropagation(); drop(r.id); }}><CloseIcon fontSize="small" /></IconButton>}</Stack>)}
        {!recent.length && <Typography variant="body2" color="text.secondary">{t("rp_recent_none")}</Typography>}</Stack>
      <Typography variant="caption" color="text.secondary">{t("rp_keep")}</Typography>
    </Stack></Paper>
    <Box sx={{ minWidth: 0 }}>
      {own ? <OwnReport key={own.kind} {...own} districtId={did} canZones={canZones} folder={own.q.folder != null ? { id: own.q.folder, whole: !!folders.find((f) => f.id === own.q.folder)?.whole } : null} />
        : smart?.result ? <SmartReport r={smart} errText={errText} sub={[name, smart.title, span(smart), t("rp_src")].join(" · ")} /> : <Typography color="text.secondary">{t("rp_start")}</Typography>}
    </Box>
  </Box>;
}
