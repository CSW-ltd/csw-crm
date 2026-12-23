/** «GPS nazorat — bugun» (W4, wireframe «Nazorat») — admin, manager va dispatch uchun yagona komponent (faqat o'qish;
 * «Ko'rdim» — faqat hudud manageri). 4 KPI, ogohlantirishlar, «Соатлик» lentasi (MFY × nazorat soati), jonli xarita.
 * Ma'lumot — bitta so'rov `GET /gps/today`; har daqiqa va `gps:alerts` kelganda yangilanadi, xarita — socket (har 15 s). */
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, CircularProgress, Dialog, IconButton, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Tooltip, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import CloseIcon from "@mui/icons-material/Close";
import FullscreenIcon from "@mui/icons-material/Fullscreen";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { getSocket } from "@/lib/socket";
import type { GpsToday, LiveData, MapLayers, PositionsEvent } from "@/types";
import { AlertsTab, todayLocal } from "@/pages/gps/AlertsTab";

const LiveMap = lazy(() => import("@/components/LiveMap"));  // Leaflet — alohida bo'lak
const TZ = { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit" } as const;
const pctColor = (p: number | null | undefined) => (p == null ? undefined : p >= 80 ? "#2e9b58" : p >= 50 ? "#e0a800" : "#d93a30");
const mono = { fontFamily: "ui-monospace, monospace" } as const;

export function TodayWatch({ district, title, canAck, onStats, onFullMap }: { district: number; title?: string; canAck: boolean;
  onStats?: () => void; onFullMap?: () => void }) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<GpsToday | null>(null);
  const [clock, setClock] = useState(Date.now());
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const load = useCallback(() => gpsApi.today(district).then((d) => { setData(d); setClock(Date.now()); }).catch(fail), [district, fail]);
  useEffect(() => {
    setData(null); load();
    const s = getSocket();
    const on = () => { load(); };
    s.on("gps:alerts", on);
    const h = window.setInterval(load, 60_000);
    return () => { s.off("gps:alerts", on); window.clearInterval(h); };
  }, [load]);

  if (!data) return <CircularProgress size={24} />;
  const k = data.kpi;
  const cur = data.current != null ? data.checkpoints[data.current] : null;
  const left = data.next ? Math.max(0, data.next.in_s - Math.round((Date.now() - clock) / 1000)) : null;
  const leftTxt = left == null ? "" : t("tw_left", { h: Math.floor(left / 3600), m: Math.floor((left % 3600) / 60) });
  const kpis: [string, string, string | undefined, string | undefined][] = [
    [cur ? t("tw_kpi_pct", { t: cur }) : t("tw_kpi_pct0"), k.pct != null ? `${k.pct}%` : "—",
      data.next ? t("tw_next", { t: data.next.at, left: leftTxt }) : t("tw_no_next"), pctColor(k.pct)],
    [t("tw_kpi_went"), `${k.went} / ${k.vehicles}`, k.vehicles - k.went > 0 ? t("tw_kpi_went_d", { n: k.vehicles - k.went }) : undefined, undefined],
    [t("tw_kpi_alerts"), String(k.alerts), undefined, k.alerts ? "#d93a30" : undefined],
    [t("tw_kpi_yesterday"), k.yesterday != null ? `${k.yesterday}%` : "—", undefined, pctColor(k.yesterday)],
  ];

  return (
    <Stack spacing={1.5} data-today={district}>
      <Stack direction="row" spacing={1.5} alignItems="center" useFlexGap flexWrap="wrap">
        <Typography variant="h6">{title ? `${title} — ` : ""}{t("tw_title")}</Typography>
        <Typography variant="body2" sx={{ color: data.worker.stale ? "error.main" : "success.main", fontWeight: 600 }} data-live>
          ● {t(data.worker.stale ? "tw_stale" : "tw_live")} · {new Date(clock).toLocaleTimeString("ru-RU", TZ)}</Typography>
        <Box sx={{ flex: 1 }} />
        {onStats && <Button size="small" onClick={onStats} id="today-stats">{t("tw_stats")} →</Button>}
      </Stack>
      {data.worker.stale && <Alert severity="error" variant="filled" data-today-stale>{t("tw_stale_long", {
        t: data.worker.seen_at ? new Date(data.worker.seen_at + "Z").toLocaleTimeString("ru-RU", TZ) : "—" })}</Alert>}

      <Box sx={{ display: "grid", gap: 1.25, gridTemplateColumns: { xs: "repeat(2, 1fr)", lg: "repeat(4, 1fr)" } }} data-today-kpi>
        {kpis.map(([l, v, d, color], i) => (
          <Paper key={i} variant="outlined" sx={{ px: 1.5, py: 1, ...(i === 0 ? { bgcolor: (th) => alpha(th.palette.primary.main, 0.08), borderColor: "transparent" } : {}) }}
            data-kpi={i + 1}>
            <Typography variant="caption" color="text.secondary">{l}</Typography>
            <Typography sx={{ ...mono, fontWeight: 700, fontSize: 24, color }}>{v}</Typography>
            {d && <Typography variant="caption" color="text.secondary">{d}</Typography>}
          </Paper>))}
      </Box>

      <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", lg: "380px minmax(0, 1fr)" }, alignItems: "start" }}>
        <AlertsTab district={district} day={todayLocal()} compact canAck={canAck} onGo={(to) => (to === "vehicle" ? onFullMap?.() : onStats?.())} />
        <Hourly data={data} />
      </Box>
      <TodayMap district={district} data={data} onFullMap={onFullMap} />
    </Stack>
  );
}

/** «Соатлик» lentasi: MFY × nazorat soati; joriy soat ◀, o'zgarmagan — qizil, kirilmagan — ⚠, kelmagan — «kutilmoqda». */
function Hourly({ data }: { data: GpsToday }) {
  const { t } = useI18n();
  return (
    <Paper variant="outlined" sx={{ p: 1.5, minWidth: 0 }} data-today-hourly>
      <Typography variant="subtitle2" sx={{ mb: 1 }}>{t("tw_hourly")}</Typography>
      {!data.rows.length ? <Alert severity="info">{t("tw_empty")}</Alert> :
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1, maxHeight: 520 }}>
          <Table size="small" stickyHeader sx={{ "& td, & th": { borderRight: 1, borderRightColor: "divider", whiteSpace: "nowrap" } }}>
            <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover", textAlign: "center" } }}>
              <TableCell sx={{ textAlign: "left !important" }}>{t("tw_col_mfy")}</TableCell><TableCell>{t("tw_col_tex")}</TableCell>
              {data.checkpoints.map((c, i) => <TableCell key={c} data-cp={c} sx={i === data.current ? { color: "primary.main" } : undefined}>
                {c}{i === data.current ? " ◀" : ""}</TableCell>)}
            </TableRow></TableHead>
            <TableBody>{data.rows.map((r) => (
              <TableRow key={r.mahalla_id} data-today-row={r.name}>
                <TableCell sx={{ fontWeight: 600 }}>{r.name}</TableCell>
                <TableCell sx={{ ...mono, fontSize: 12 }}>{r.vehicles.length ? r.vehicles.map((v) =>
                  <Box key={v.vehicle_id} sx={{ color: v.has_gps ? undefined : "text.disabled" }}>{v.plate}</Box>) : "—"}</TableCell>
                {r.cells.map((c, i) => <Cell key={i} c={c} cur={i === data.current} />)}
              </TableRow>))}</TableBody>
          </Table>
        </TableContainer>}
    </Paper>
  );
}

function Cell({ c, cur }: { c: GpsToday["rows"][number]["cells"][number]; cur: boolean }) {
  const { t } = useI18n();
  const base = { textAlign: "center", ...mono, ...(cur ? { outline: 2, outlineColor: "primary.main", outlineOffset: -2 } : {}) } as const;
  if (c.st === "wait") return <TableCell data-st="wait" sx={{ ...base, color: "text.disabled", fontFamily: "inherit", fontSize: 12 }}>{t("tw_wait")}</TableCell>;
  if (c.st === "no_entry") return <TableCell data-st="no_entry" sx={{ ...base, color: "error.main", fontWeight: 700, fontFamily: "inherit",
    bgcolor: (th) => alpha(th.palette.error.main, 0.1) }}>⚠ {t("tw_no_entry")}</TableCell>;
  if (c.st === "same") return <TableCell data-st="same" sx={{ ...base, color: "error.main", bgcolor: (th) => alpha(th.palette.error.main, 0.1) }}>
    {c.pct}% <Box component="span" sx={{ fontFamily: "body1.fontFamily", fontSize: 12 }}>— {t("tw_same")}</Box></TableCell>;
  return <TableCell data-st="ok" sx={{ ...base, fontWeight: 700, bgcolor: c.pct != null ? alpha(pctColor(c.pct)!, 0.16) : undefined }}>{c.pct}%</TableCell>;
}

/** Jonli xarita: mashinalar (socket), mahalla chegarasi — kunlik qamrov rangida; to'liq ekran va «to'liq xarita →». */
function TodayMap({ district, data, onFullMap }: { district: number; data: GpsToday; onFullMap?: () => void }) {
  const { t } = useI18n();
  const [live, setLive] = useState<LiveData | null>(null);
  const [layers, setLayers] = useState<MapLayers | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [full, setFull] = useState(false);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const scope = { district_id: district };
    gpsApi.map(scope).then(setLayers).catch(() => undefined);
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
  }, [district]);
  const color = (id: number) => pctColor(data.mahallas[String(id)]);
  const tip = (id: number) => { const v = data.mahallas[String(id)]; return v != null ? `${v}%` : t("tw_not_scheduled"); };
  const map = (height: number | string) => <Suspense fallback={<Box sx={{ height, display: "grid", placeItems: "center" }}><CircularProgress size={28} /></Box>}>
    <LiveMap districts={[district]} viewKey={`today-${district}`} layers={layers} vehicles={live?.vehicles ?? []} now={now} staleMs={(live?.stale_after_s ?? 300) * 1000}
      selected={selected} onSelect={setSelected} track={null} height={height} mahallaColor={color} mahallaTip={tip} /></Suspense>;
  const btn = { position: "absolute", top: 10, left: 54, zIndex: 500, bgcolor: "background.paper", boxShadow: 1, "&:hover": { bgcolor: "background.paper" } } as const;
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }} data-today-map>
      <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
        <Typography variant="subtitle2" sx={{ flex: 1 }}>{t("tw_map")}</Typography>
        {onFullMap && <Button size="small" onClick={onFullMap} id="today-full-map">{t("tw_full_map")} →</Button>}
      </Stack>
      <Box sx={{ position: "relative" }}>
        {map(480)}
        <Tooltip title={t("tw_fullscreen")}><IconButton onClick={() => setFull(true)} sx={btn}><FullscreenIcon /></IconButton></Tooltip>
      </Box>
      <Dialog fullScreen open={full} onClose={() => setFull(false)}>
        <Box sx={{ position: "relative", height: "100vh" }}>
          {full && map("100vh")}
          <IconButton onClick={() => setFull(false)} aria-label={t("close")} sx={btn}><CloseIcon /></IconButton>
        </Box>
      </Dialog>
    </Paper>
  );
}
