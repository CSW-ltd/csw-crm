import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Alert, Box, CircularProgress, Dialog, IconButton, Paper, Stack, Tooltip, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import CloseIcon from "@mui/icons-material/Close";
import FullscreenIcon from "@mui/icons-material/Fullscreen";
import { gpsApi } from "@/api/endpoints";
import { useI18n } from "@/i18n/I18nContext";
import { getSocket } from "@/lib/socket";
import type { MessageKey } from "@/i18n/messages";
import type { CoveragePanel as Panel, LiveData, MapLayers, PositionsEvent, SegState } from "@/types";
import { AlertsTab } from "./AlertsTab";

const LiveMap = lazy(() => import("@/components/LiveMap"));  // Leaflet — alohida bo'lak

/** Wireframe v3 rang ma'nolari. */
export const SEG_COLOR: Record<SegState, string> = { in: "#2e9b58", out: "#d98712", pol: "#8a5a3c", no: "#9aa5a0" };
const TZ = { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit" } as const;
const hm = (t: number) => new Date(t * 1000).toLocaleTimeString("ru-RU", TZ);
const dur = (s: number) => `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`;
const pctColor = (p: number | null | undefined) => (p == null ? undefined : p >= 80 ? "#2e9b58" : p >= 50 ? "#e0a800" : "#d93a30");

/** Qizil banner: bugungi kunda gps-worker 5 daqiqadan ko'p jim (qaror №31). */
export function StaleBanner({ p, today }: { p: Panel; today: boolean }) {
  const { t } = useI18n();
  if (!today || !p.worker.stale) return null;
  return <Alert severity="error" variant="filled" data-panel-stale>{t("pn_stale", {
    t: p.worker.seen_at ? new Date(p.worker.seen_at + "Z").toLocaleTimeString("ru-RU", TZ) : "—" })}</Alert>;
}

/** 5 KPI (v3, ixcham qator): tuman qamrovi, ishdagi texnika, hududdan tashqari (poligon bilan), MFY hududida, tez o'tilgan. */
export function PanelKpis({ p }: { p: Panel }) {
  const { t } = useI18n();
  const k = p.kpi;
  const diff = k.pct != null && k.yesterday != null ? Math.round((k.pct - k.yesterday) * 10) / 10 : null;
  const items: [string, string, string?, boolean?, string?][] = [
    [t("pn_kpi_pct"), k.pct != null ? `${k.pct}%` : "—",
      k.yesterday != null ? t("pn_kpi_pct_d", { d: diff != null ? `${diff > 0 ? "+" : ""}${diff}` : "—", y: k.yesterday }) : undefined, true],
    [t("pn_kpi_went"), `${k.went} / ${k.vehicles}`, t("pn_kpi_went_d", { n: k.vehicles - k.went })],
    [t("pn_kpi_out"), dur(k.out_s), t("pn_kpi_out_d", { t: dur(k.pol_s) })],
    [t("pn_kpi_in"), dur(k.in_s)],
    [t("pn_kpi_fast"), String(k.fast), t("pn_kpi_fast_d"), false, "#6f55e0"],
  ];
  return (
    <Box sx={{ display: "grid", gap: 1.25, gridTemplateColumns: { xs: "repeat(2, 1fr)", sm: "repeat(3, 1fr)", lg: "repeat(5, 1fr)" } }} data-panel-kpi>
      {items.map(([l, v, d, lead, color], i) => (
        <Paper key={i} variant="outlined" sx={{ px: 1.5, py: 0.75, ...(lead ? { bgcolor: (th) => alpha(th.palette.primary.main, 0.08), borderColor: "transparent" } : {}) }}
          data-kpi={i + 1}>
          <Typography variant="caption" color="text.secondary">{l}</Typography>
          <Stack direction="row" alignItems="baseline" justifyContent="space-between" spacing={1}>
            <Typography sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 19, color: lead ? "primary.main" : color }}>{v}</Typography>
            {d && <Typography variant="caption" color="text.secondary" sx={{ textAlign: "right" }}>{d}</Typography>}
          </Stack>
        </Paper>))}
    </Box>
  );
}

/** Tuman xaritasi (jonli mashinalar, mahalla chegarasi — qamrov foizi rangida) va o'ngda ogohlantirishlar. */
export function MapAndAlerts({ district, day, today, p, canAck, onGo }: { district: number; day: string; today: boolean; p: Panel;
  canAck: boolean; onGo: (target: "mahalla" | "vehicle") => void }) {
  const { t } = useI18n();
  const [live, setLive] = useState<LiveData | null>(null);
  const [layers, setLayers] = useState<MapLayers | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [full, setFull] = useState(false);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const scope = { district_id: district };
    gpsApi.map(scope).then(setLayers).catch(() => undefined);
    if (!today) { setLive(null); return; }
    const load = () => gpsApi.live(scope).then(setLive).catch(() => undefined);
    load();
    const s = getSocket();
    const onPos = (ev: PositionsEvent) => {
      if (ev.district_id !== district) return;
      const by = new Map(ev.items.map((x) => [x.vehicle_id, x]));
      setLive((d) => d && { ...d, vehicles: d.vehicles.map((v) => {
        const x = by.get(v.id);
        return x ? { ...v, position: { lat: x.lat, lng: x.lng, at: x.at, speed: x.speed, course: x.course, source: x.source } } : v;
      }) });
    };
    s.on("vehicle:positions", onPos);
    const poll = window.setInterval(load, 60_000);
    const tick = window.setInterval(() => setNow(Date.now()), 5_000);
    return () => { s.off("vehicle:positions", onPos); window.clearInterval(poll); window.clearInterval(tick); };
  }, [district, today]);
  const color = (id: number) => pctColor(p.mahallas[String(id)]);
  const tip = (id: number) => { const v = p.mahallas[String(id)]; return v != null ? `${v}%` : t("pn_not_assigned"); };
  const map = (height: number | string) => <Suspense fallback={<Box sx={{ height, display: "grid", placeItems: "center" }}><CircularProgress size={28} /></Box>}>
    <LiveMap viewKey={`panel-${district}`} layers={layers} vehicles={live?.vehicles ?? []} now={now} staleMs={(live?.stale_after_s ?? 300) * 1000}
      selected={selected} onSelect={setSelected} track={null} height={height} mahallaColor={color} mahallaTip={tip} /></Suspense>;
  return (
    <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", lg: "minmax(0, 1fr) 380px" } }} data-panel-map>
      <Box sx={{ position: "relative", minWidth: 0 }}>
        {map(560)}
        <Tooltip title={t("pn_fullscreen")}><IconButton onClick={() => setFull(true)} data-panel-full
          sx={{ position: "absolute", top: 10, left: 54, zIndex: 500, bgcolor: "background.paper", boxShadow: 1, "&:hover": { bgcolor: "background.paper" } }}>
          <FullscreenIcon /></IconButton></Tooltip>
      </Box>
      <AlertsTab district={district} day={day} compact canAck={canAck} onGo={onGo} />
      <Dialog fullScreen open={full} onClose={() => setFull(false)}>
        <Box sx={{ position: "relative", height: "100vh" }}>
          {full && map("100vh")}
          <IconButton onClick={() => setFull(false)} aria-label={t("close")}
            sx={{ position: "absolute", top: 10, left: 54, zIndex: 500, bgcolor: "background.paper", boxShadow: 1, "&:hover": { bgcolor: "background.paper" } }}>
            <CloseIcon /></IconButton>
        </Box>
      </Dialog>
    </Box>
  );
}

/** «Tuman qamrovi kun davomida»: har 15 daqiqa, bugun (to'liq chiziq) va kecha (uzuq chiziq). */
export function DayChart({ p }: { p: Panel }) {
  const { t } = useI18n();
  const W = 900, H = 200, L = 34, B = 22, T = 8;
  const n = p.chart.today.length;
  const [h0, m0] = p.chart.start.split(":").map(Number);
  const x = (i: number) => L + (i / Math.max(1, n - 1)) * (W - L - 8);
  const y = (v: number) => T + (1 - v / 100) * (H - T - B);
  const line = (vs: (number | null)[]) => vs.map((v, i) => (v == null ? null : `${x(i)},${y(v)}`)).filter(Boolean).join(" ");
  const hours = Array.from({ length: n }, (_, i) => i).filter((i) => ((h0 * 60 + m0 + (i * p.chart.step_s) / 60) % 60) === 0);
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }} data-panel-chart>
      <Stack direction="row" spacing={2} alignItems="center" sx={{ mb: 0.5 }}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, flex: 1 }}>{t("pn_chart")}</Typography>
        <Legend color="#1976d2" label={t("pn_today")} /><Legend color="#9aa5a0" dashed label={t("pn_yesterday")} />
      </Stack>
      <Box component="svg" viewBox={`0 0 ${W} ${H}`} sx={{ width: "100%", height: "auto", display: "block" }} role="img" aria-label={t("pn_chart")}>
        {[0, 25, 50, 75, 100].map((v) => <g key={v}>
          <line x1={L} x2={W - 8} y1={y(v)} y2={y(v)} stroke="currentColor" strokeOpacity={0.12} />
          <text x={L - 4} y={y(v) + 4} fontSize={11} textAnchor="end" fill="currentColor" fillOpacity={0.6}>{v}</text></g>)}
        {hours.map((i) => <text key={i} x={x(i)} y={H - 6} fontSize={11} textAnchor="middle" fill="currentColor" fillOpacity={0.6}>
          {String(h0 + Math.round((m0 + (i * p.chart.step_s) / 60) / 60)).padStart(2, "0")}</text>)}
        <polyline points={line(p.chart.yesterday)} fill="none" stroke="#9aa5a0" strokeWidth={2} strokeDasharray="5 4" />
        <polyline points={line(p.chart.today)} fill="none" stroke="#1976d2" strokeWidth={2.5} />
      </Box>
    </Paper>
  );
}

/** Mashina vaqt chizig'i: ish kuni tasmasi, holat rangida (poligon — alohida). Raqam bosilsa — jonli xaritada shu mashina. */
export function Timeline({ p, onOpenVehicle }: { p: Panel; onOpenVehicle?: (id: number) => void }) {
  const { t } = useI18n();
  const { start, end, rows } = p.timeline;
  const span = Math.max(1, end - start);
  const pos = (v: number) => `${((v - start) / span) * 100}%`;
  const ticks = useMemo(() => { const out = []; for (let v = Math.ceil(start / 3600) * 3600; v <= end; v += 3600) out.push(v); return out; }, [start, end]);
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }} data-panel-timeline>
      <Stack direction="row" spacing={2} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, flex: 1 }}>{t("pn_timeline")}</Typography>
        {(["in", "out", "pol", "no"] as SegState[]).map((s) => <Legend key={s} color={SEG_COLOR[s]} thick label={t(`pn_seg_${s}` as MessageKey)} />)}
      </Stack>
      {!rows.length ? <Typography variant="body2" color="text.secondary">{t("pn_timeline_empty")}</Typography> :
        <Box sx={{ display: "grid", gridTemplateColumns: "110px 1fr", rowGap: 0.75, columnGap: 1, alignItems: "center" }}>
          <Box />
          <Box sx={{ position: "relative", height: 16 }}>{ticks.map((v) => <Typography key={v} variant="caption" color="text.secondary"
            sx={{ position: "absolute", left: pos(v), transform: "translateX(-50%)", fontSize: 11 }}>{hm(v).slice(0, 2)}</Typography>)}</Box>
          {rows.map((r) => <Box key={r.vehicle_id} sx={{ display: "contents" }}>
            <Box component="button" type="button" onClick={() => onOpenVehicle?.(r.vehicle_id)} data-tl-plate={r.plate}
              sx={{ all: "unset", cursor: onOpenVehicle ? "pointer" : "default", fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 13,
                color: "primary.main", "&:hover": { textDecoration: onOpenVehicle ? "underline" : "none" } }}>{r.plate}</Box>
            <Box sx={{ position: "relative", height: 18, borderRadius: 0.5, bgcolor: "action.hover", overflow: "hidden" }} data-tl-row={r.plate}>
              {r.segs.map(([a, b, s], i) => <Tooltip key={i} title={`${hm(a)}–${hm(b)} · ${t(`pn_seg_${s}` as MessageKey)} · ${dur(b - a)}`}>
                <Box data-seg={s} sx={{ position: "absolute", top: 0, bottom: 0, left: pos(a), width: `calc(${pos(b)} - ${pos(a)})`, bgcolor: SEG_COLOR[s] }} />
              </Tooltip>)}
              {!r.has_gps && <Typography variant="caption" sx={{ position: "absolute", left: 6, top: 0 }} color="text.secondary">{t("cov_no_gps")}</Typography>}
            </Box>
          </Box>)}
        </Box>}
    </Paper>
  );
}

/** Raqamli nomlar ketma-ket bo'lsa qisqartiriladi: «1, 2, 3, 5» → «1…3, 5». */
export function compress(names: string[]): string {
  const out: string[] = [];
  let i = 0;
  while (i < names.length) {
    let j = i;
    const n = (k: number) => (/^\d+$/.test(names[k]) ? Number(names[k]) : NaN);
    while (j + 1 < names.length && !isNaN(n(j)) && n(j + 1) === n(j) + 1) j++;
    out.push(j - i >= 2 ? `${names[i]}…${names[j]}` : names.slice(i, j + 1).join(", "));
    i = j + 1;
  }
  return out.join(", ");
}

/** Har mahalla: o'tilgan / faqat tez / o'tilmagan tayoqchalar (SmartGPS nomlari, hafta boshidan). */
export function StickList({ p }: { p: Panel }) {
  const { t } = useI18n();
  const rows: [keyof Panel["sticks"][number], string, string][] = [["ok", "#2e9b58", t("pn_st_ok")], ["tez", "#6f55e0", t("pn_st_tez")],
    ["yoq", "#d93a30", t("pn_st_yoq")]];
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }} data-panel-sticks>
      <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>{t("pn_sticks")}</Typography>
      <Stack spacing={1.25}>{p.sticks.map((m) => <Box key={m.mahalla_id} data-sticks-of={m.name}>
        <Typography variant="body2" sx={{ fontWeight: 600 }}>{m.name} <Typography component="span" variant="caption" color="text.secondary">
          · {t("cov_sticks", { n: m.total })}</Typography></Typography>
        {rows.map(([k, c, l]) => (m[k] as string[]).length > 0 && <Typography key={k} variant="body2" sx={{ pl: 1.5 }} data-st={k}>
          <Box component="span" sx={{ color: c, fontWeight: 600 }}>{l} ({(m[k] as string[]).length}):</Box> {compress(m[k] as string[])}</Typography>)}
      </Box>)}</Stack>
    </Paper>
  );
}

function Legend({ color, label, dashed, thick }: { color: string; label: string; dashed?: boolean; thick?: boolean }) {
  return (
    <Stack direction="row" spacing={0.75} alignItems="center">
      <Box sx={thick ? { width: 14, height: 10, borderRadius: 0.5, bgcolor: color } : { width: 22, borderTop: `3px ${dashed ? "dashed" : "solid"} ${color}` }} />
      <Typography variant="caption" color="text.secondary">{label}</Typography>
    </Stack>
  );
}
