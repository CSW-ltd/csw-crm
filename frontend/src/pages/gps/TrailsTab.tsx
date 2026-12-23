/** «Treklar» (G2, 2026-12-23) — SmartGPS «Track» o'rnida: mashina(lar) va davr → iz xaritada, qatnovlar, to'xtashlar, signal
 * uzilishlari, tezlik buzilishlari, qayta o'ynatish, Excel. Ko'pi 10 ta iz (mashina × kun). Server: services/gps/trails.py. */
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, CircularProgress, IconButton, InputAdornment, MenuItem, Paper, Slider, Stack, Tab, Tabs, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import PlayIcon from "@mui/icons-material/PlayArrow";
import PauseIcon from "@mui/icons-material/Pause";
import DownloadIcon from "@mui/icons-material/Download";
import SearchIcon from "@mui/icons-material/Search";
import { geozonesApi, trailsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { searchKey } from "@/lib/searchKey";
import { clock, dayAt, dur, hms, secOfDay, SPEED_COLORS, TRACE_COLORS, type TrailView } from "@/lib/trail";
import type { GzShape, TrailData, TrailVehicle } from "@/types";

const TrailMap = lazy(() => import("@/components/map/TrailMap"));
type Period = "today" | "yesterday" | "week" | "custom";
type ListId = "trips" | "stops" | "gaps" | "over";
const RATES = [1, 5, 10, 30, 60];
const SHOWN = 100;  // ro'yxatda birdan ko'rinadigan mashinalar (qolgani — qidiruv bilan)
const dmy = (d: string) => `${d.slice(8, 10)}.${d.slice(5, 7)}`;
const periodOf = (p: Exclude<Period, "custom">): [string, string] => {
  const a = p === "today" ? dayAt() : p === "yesterday" ? dayAt(-1) : dayAt(-6);
  return [`${a}T00:00`, `${p === "yesterday" ? dayAt(-1) : dayAt()}T23:59`];
};
const daysOf = (a: string, b: string) => (a && b && b > a ? Math.round((Date.parse(b.slice(0, 10)) - Date.parse(a.slice(0, 10))) / 86400_000) + 1 : 0);

export function TrailsTab({ districtId, canZones }: { districtId?: number; canZones: boolean }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [list, setList] = useState<TrailVehicle[] | null>(null);
  const [max, setMax] = useState(10);
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<number[]>([]);
  const [period, setPeriod] = useState<Period>("today");
  const [[from, to], setSpan] = useState<[string, string]>(() => periodOf("today"));
  const [data, setData] = useState<TrailData | null>(null);
  const [query, setQuery] = useState<{ vehicles: string; t_from: string; t_to: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [active, setActive] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [bySpeed, setBySpeed] = useState(true);
  const [tab, setTab] = useState<ListId>("trips");
  const [focus, setFocus] = useState<{ k: string; pts: [number, number][] } | null>(null);
  const [showZones, setShowZones] = useState(false);
  const [zones, setZones] = useState<GzShape[]>([]);
  const [play, setPlay] = useState<number | null>(null);
  const [run, setRun] = useState(false);
  const [rate, setRate] = useState(30);

  useEffect(() => { trailsApi.vehicles(districtId).then((r) => { setList(r.items); setMax(r.max); }).catch((e) => { setList([]); fail(e); }); }, [districtId, fail]);
  const found = useMemo(() => {
    const k = searchKey(q);
    const all = (list ?? []).filter((v) => !k || searchKey([v.plate, v.model, v.driver, v.district].filter(Boolean).join(" ")).includes(k));
    return [...all].sort((a, b) => Number(picked.includes(b.id)) - Number(picked.includes(a.id)));
  }, [list, q, picked]);
  const days = daysOf(from, to), total = days * picked.length;

  const show = async () => {
    const qy = { vehicles: picked.join(","), t_from: from, t_to: to };
    setBusy(true); setRun(false); setPlay(null);
    try {
      const d = await trailsApi.list(qy);
      setData(d); setQuery(qy); setHidden(new Set()); setFocus(null);
      setActive(d.traces.find((x) => x.points.length)?.key ?? null);
      setBySpeed(d.traces.filter((x) => x.points.length).length <= 1);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const views = useMemo<TrailView[]>(() => (data?.traces ?? []).map((x, i) => ({ ...x, color: TRACE_COLORS[i % TRACE_COLORS.length] })), [data]);
  const visible = useMemo(() => views.filter((v) => v.points.length && !hidden.has(v.key)), [views, hidden]);
  const cur = visible.find((v) => v.key === active) ?? null;
  const pick = useCallback((k: string) => { setActive(k); setFocus(null); }, []);

  // geozonalar qatlami — ko'rsatilgan izlar tumanlari
  const dids = useMemo(() => [...new Set(views.filter((v) => v.points.length).map((v) => v.district_id))].sort((a, b) => a - b), [views]);
  const didKey = dids.join(",");
  useEffect(() => {
    if (!showZones || !didKey) { setZones([]); return; }
    let on = true;
    const ids = didKey.split(",").map(Number);
    geozonesApi.tree(ids.length === 1 ? ids[0] : undefined).then((tr) => {
      const f = tr.nodes.filter((n) => n.level === "district" && n.district_id != null && ids.includes(n.district_id)).map((n) => n.id);
      return geozonesApi.shapes(f, ids);
    }).then((r) => { if (on) setZones(r.zones); }).catch(fail);
    return () => { on = false; };
  }, [showZones, didKey, fail]);

  // o'ynatish: bir kunda bir nechta mashina — birga; bitta mashinaning bir necha kuni — faqat tanlangan kun
  const playing = useMemo(() => (new Set(visible.map((v) => v.day)).size <= 1 ? visible : cur ? [cur] : visible.slice(0, 1)), [visible, cur]);
  const [lo, hi] = useMemo(() => {
    if (!playing.length) return [0, 86399];
    return [Math.min(...playing.map((v) => secOfDay(v.points[0][3]))), Math.max(...playing.map((v) => secOfDay(v.points[v.points.length - 1][3])))];
  }, [playing]);
  // tunda turgan soatlarni kutmaslik uchun — birinchi qatnovdan bir daqiqa oldin
  const begin = useMemo(() => {
    const t = playing.flatMap((v) => v.trips.slice(0, 1).map((x) => secOfDay(x.t0)));
    return t.length ? Math.max(lo, Math.min(...t) - 60) : lo;
  }, [playing, lo]);
  const last = useRef(0);
  useEffect(() => {
    if (!run) return;
    last.current = performance.now();
    const h = window.setInterval(() => {
      const n = performance.now(), d = (n - last.current) / 1000;
      last.current = n;
      setPlay((p) => Math.min(hi, Math.max(lo, p ?? begin) + d * rate));
    }, 100);
    return () => window.clearInterval(h);
  }, [run, rate, lo, hi, begin]);
  useEffect(() => { if (run && play != null && play >= hi) setRun(false); }, [run, play, hi]);
  useEffect(() => { setPlay((p) => (p == null ? p : Math.min(hi, Math.max(lo, p)))); }, [lo, hi]);
  const toggle = () => { if (!run && (play == null || play >= hi)) setPlay(begin); setRun((r) => !r); };

  const go = (t0: number, t1: number) => {
    if (!cur) return;
    const pts = cur.points.filter((p) => p[3] >= t0 && p[3] <= t1).map((p) => [p[0], p[1]] as [number, number]);
    setFocus({ k: `${cur.key}-${t0}-${Date.now()}`, pts });
    if (!run) setPlay(secOfDay(t0));
  };
  const excel = async () => {
    if (!query) return;
    setBusy(true);
    try { await trailsApi.export(query); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const player = visible.length > 0 && <Stack direction="row" spacing={1.5} alignItems="center" id="trl-player" sx={{ width: "100%" }}>
    <IconButton color="primary" onClick={toggle} data-action="trl-play" aria-label={t(run ? "trl_pause" : "trl_play")}>{run ? <PauseIcon /> : <PlayIcon />}</IconButton>
    <Typography sx={{ fontVariantNumeric: "tabular-nums", fontWeight: 600, minWidth: 72 }} data-trl-time>{hms(play ?? begin)}</Typography>
    <Slider size="small" min={lo} max={hi} step={10} value={play ?? begin} onChange={(_, v) => setPlay(v as number)} aria-label={t("trl_time")} sx={{ flex: 1 }} />
    <TextField select size="small" value={rate} onChange={(e) => setRate(Number(e.target.value))} sx={{ width: 86 }} inputProps={{ "aria-label": t("trl_rate") }}>
      {RATES.map((r) => <MenuItem key={r} value={r}>{r}x</MenuItem>)}</TextField>
  </Stack>;
  const rowSx = { cursor: "pointer", "&:hover td": { bgcolor: "action.hover" } };

  return (
    <Box id="trails" sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", md: "320px minmax(0, 1fr)" }, alignItems: "start" }}>
      <Paper variant="outlined" sx={{ p: 1.5 }}>
        <Stack spacing={1.25}>
          <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
            {(["today", "yesterday", "week"] as const).map((p) => <Chip key={p} clickable data-trl-period={p} color={period === p ? "primary" : "default"} variant={period === p ? "filled" : "outlined"}
              label={t(`trl_p_${p}` as MessageKey)} onClick={() => { setPeriod(p); setSpan(periodOf(p)); }} />)}
          </Stack>
          <TextField size="small" type="datetime-local" label={t("trl_from")} value={from} InputLabelProps={{ shrink: true }} onChange={(e) => { setPeriod("custom"); setSpan([e.target.value, to]); }} />
          <TextField size="small" type="datetime-local" label={t("trl_to")} value={to} InputLabelProps={{ shrink: true }} onChange={(e) => { setPeriod("custom"); setSpan([from, e.target.value]); }} />
          <TextField size="small" id="trl-search" placeholder={t("trl_search")} value={q} onChange={(e) => setQ(e.target.value)}
            InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />
          <Box sx={{ maxHeight: { xs: 220, md: 420 }, overflow: "auto", mx: -1.5, borderTop: 1, borderBottom: 1, borderColor: "divider" }} id="trl-vehicles">
            {!list ? <Box sx={{ p: 3, textAlign: "center" }}><CircularProgress size={24} /></Box> : !found.length ? <Typography color="text.secondary" variant="body2" sx={{ p: 2 }}>{t("trl_no_vehicles")}</Typography>
              : found.slice(0, SHOWN).map((v) => <Box key={v.id} component="label" data-trl-vehicle={v.plate} sx={{ display: "flex", alignItems: "center", gap: 0.5, px: 1, cursor: "pointer", "&:hover": { bgcolor: "action.hover" } }}>
                <Checkbox size="small" checked={picked.includes(v.id)} onChange={(e) => setPicked((x) => (e.target.checked ? [...x, v.id] : x.filter((i) => i !== v.id)))} />
                <Box sx={{ py: 0.5, minWidth: 0 }}><Typography variant="body2" fontWeight={600}>{v.plate}</Typography>
                  <Typography variant="caption" color="text.secondary" noWrap component="div">{[districtId == null ? v.district : null, v.model, v.driver].filter(Boolean).join(" · ")}</Typography></Box>
              </Box>)}
            {found.length > SHOWN && <Typography variant="caption" color="text.secondary" sx={{ px: 1.5 }}>{t("trl_more", { n: found.length - SHOWN })}</Typography>}
          </Box>
          <Typography variant="body2" color={total > max ? "error" : "text.secondary"} data-trl-count>{t(total > max ? "trl_too_many" : "trl_count", { n: total, max })}</Typography>
          <Button variant="contained" disableElevation disabled={busy || !total || total > max} onClick={show} data-action="trl-show">{t("trl_show")}</Button>
        </Stack>
      </Paper>

      <Stack spacing={1.5} sx={{ minWidth: 0 }}>
        {data && <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" alignItems="center">
          {views.map((v) => <Chip key={v.key} data-trl-trace={v.key} size="small" variant={v.key === cur?.key ? "filled" : "outlined"} disabled={!v.points.length}
            icon={<Box component="span" sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: v.color, ml: "8px !important" }} />} onClick={() => pick(v.key)}
            onDelete={v.points.length && views.length > 1 ? () => { setHidden((h) => new Set([...h, v.key])); if (v.key === active) setActive(visible.find((x) => x.key !== v.key)?.key ?? null); } : undefined}
            label={`${v.plate} · ${dmy(v.day)}${v.points.length ? ` · ${t("trl_km", { n: v.km ?? 0 })}` : ` · ${t(`trl_s_${v.status}` as MessageKey)}`}`} />)}
          {hidden.size > 0 && <Button size="small" onClick={() => setHidden(new Set())}>{t("trl_show_all")}</Button>}
          <Box sx={{ flex: 1 }} />
          <ToggleButtonGroup size="small" exclusive value={bySpeed ? "speed" : "vehicle"} onChange={(_, v) => v && setBySpeed(v === "speed")}>
            <ToggleButton value="speed" data-trl-color="speed">{t("trl_by_speed")}</ToggleButton><ToggleButton value="vehicle" data-trl-color="vehicle">{t("trl_by_vehicle")}</ToggleButton></ToggleButtonGroup>
          {canZones && <Chip clickable data-action="trl-zones" color={showZones ? "primary" : "default"} variant={showZones ? "filled" : "outlined"} label={t("trl_zones")} onClick={() => setShowZones((x) => !x)} />}
          <Button size="small" variant="outlined" startIcon={<DownloadIcon />} disabled={busy || !visible.length} onClick={excel} data-action="trl-excel">Excel</Button>
        </Stack>}
        {bySpeed && visible.length > 0 && data && <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap">
          {["≤30", "31–50", `51–${data.limit}`, `>${data.limit}`].map((l, i) => <Stack key={l} direction="row" spacing={0.5} alignItems="center">
            <Box sx={{ width: 20, height: 4, borderRadius: 1, bgcolor: SPEED_COLORS[i] }} /><Typography variant="caption" color="text.secondary">{t("trl_kmh", { n: l })}</Typography></Stack>)}
        </Stack>}
        <Suspense fallback={<Box sx={{ height: 560, display: "grid", placeItems: "center" }}><CircularProgress /></Box>}>
          <TrailMap views={visible} active={cur?.key ?? null} bySpeed={bySpeed} limit={data?.limit ?? 65} zones={zones} focus={focus} fitKey={query ? JSON.stringify(query) : ""} play={play} playing={playing}
            districts={dids.length ? dids : districtId != null ? [districtId] : undefined} onPick={pick}
            overlay={player && <Paper elevation={6} sx={{ position: "absolute", left: 16, right: 16, bottom: 24, zIndex: 1100, borderRadius: 3, px: 1.5, py: 0.5 }}>{player}</Paper>} />
        </Suspense>
        {player && <Paper variant="outlined" sx={{ px: 1.5, py: 0.5 }}>{player}</Paper>}
        {!data ? <Typography color="text.secondary">{t("trl_start")}</Typography> : !visible.length && <Alert severity="info">{t("trl_empty")}</Alert>}
        {cur && <Paper variant="outlined" sx={{ p: 1.5 }} data-trl-card={cur.plate}>
          <Typography variant="subtitle1" fontWeight={700}>{cur.plate} · {cur.day.split("-").reverse().join(".")}</Typography>
          <Typography variant="body2" color="text.secondary">{t("trl_sum", { km: cur.km, m: dur(cur.moving_s), s: dur(cur.stopped_s), v: cur.vmax })}</Typography>
          {(cur.status === "live" || cur.status === "shift") && <Alert severity="info" sx={{ py: 0, mt: 1 }}>{t(`trl_note_${cur.status}` as MessageKey)}</Alert>}
          <Tabs value={tab} onChange={(_, v) => setTab(v)} variant="scrollable" sx={{ mb: 1 }}>
            {(["trips", "stops", "gaps", "over"] as const).map((k) => <Tab key={k} value={k} data-trl-tab={k} label={`${t(`trl_l_${k}` as MessageKey)} · ${cur[k].length}`} />)}
          </Tabs>
          {!cur[tab].length ? <Typography variant="body2" color="text.secondary">{t("trl_none")}</Typography> : <Box sx={{ maxHeight: 360, overflow: "auto" }}>
            {tab === "trips" && <XTable><thead><tr><XTh>{t("trl_c_start")}</XTh><XTh>{t("trl_c_end")}</XTh><XTh num>{t("trl_c_dur")}</XTh><XTh num>{t("trl_c_km")}</XTh><XTh num>{t("trl_c_vmax")}</XTh></tr></thead>
              <tbody>{cur.trips.map((r) => <Box component="tr" key={r.t0} sx={rowSx} data-trl-row onClick={() => go(r.t0, r.t1)}><XTd>{clock(r.t0)}</XTd><XTd>{clock(r.t1)}</XTd><XTd num>{dur(r.t1 - r.t0)}</XTd><XTd num>{r.km}</XTd><XTd num>{r.vmax}</XTd></Box>)}</tbody></XTable>}
            {tab === "stops" && <XTable><thead><tr><XTh>{t("trl_c_start")}</XTh><XTh>{t("trl_c_end")}</XTh><XTh num>{t("trl_c_dur")}</XTh></tr></thead>
              <tbody>{cur.stops.map((r) => <Box component="tr" key={r.t0} sx={rowSx} data-trl-row onClick={() => go(r.t0, r.t1)}><XTd>{clock(r.t0)}</XTd><XTd>{clock(r.t1)}</XTd><XTd num>{dur(r.t1 - r.t0)}</XTd></Box>)}</tbody></XTable>}
            {tab === "gaps" && <XTable><thead><tr><XTh>{t("trl_c_lost")}</XTh><XTh>{t("trl_c_back")}</XTh><XTh num>{t("trl_c_dur")}</XTh><XTh num>{t("trl_c_dist")}</XTh></tr></thead>
              <tbody>{cur.gaps.map((r) => <Box component="tr" key={r.t0} sx={rowSx} data-trl-row onClick={() => go(r.t0, r.t1)}><XTd>{clock(r.t0)}</XTd><XTd>{clock(r.t1)}</XTd><XTd num>{dur(r.t1 - r.t0)}</XTd><XTd num>{r.km}</XTd></Box>)}</tbody></XTable>}
            {tab === "over" && <XTable><thead><tr><XTh>{t("trl_c_at")}</XTh><XTh num>{t("trl_c_vmax")}</XTh></tr></thead>
              <tbody>{cur.over.map((r) => <Box component="tr" key={r.t} sx={rowSx} data-trl-row onClick={() => go(r.t - 60, r.t + 60)}><XTd>{hms(secOfDay(r.t))}</XTd><XTd num>{r.v}</XTd></Box>)}</tbody></XTable>}
          </Box>}
        </Paper>}
      </Stack>
    </Box>
  );
}
