import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, List, ListItemButton, ListItemText, Paper, Stack, TextField, Typography } from "@mui/material";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { BOUNDARY_COLOR, STATE_COLOR, STICK_COLOR, vehicleState } from "@/components/liveMapShared";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { getSocket } from "@/lib/socket";
import type { GpsScope, LiveData, MapLayers, PositionsEvent, VehicleTrackDay } from "@/types";

const LiveMap = lazy(() => import("@/components/LiveMap"));  // Leaflet — alohida bo'lak
const localDay = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);

/** Ikki vaqt orasidagi farq — qisqa matn (12 s / 5 daq / 3 soat / 2 kun). */
export function useAgo() {
  const { t } = useI18n();
  return useCallback((ms: number) => {
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 60) return t("live_sec", { n: s });
    if (s < 3600) return t("live_min", { n: Math.floor(s / 60) });
    if (s < 86400) return t("live_hour", { n: Math.floor(s / 3600) });
    return t("live_day", { n: Math.floor(s / 86400) });
  }, [t]);
}

/**
 * Jonli xarita (GPS PR-C): tuman mashinalari (gps-worker har daqiqada SmartGPS'dan oladi, API socket orqali tarqatadi),
 * mahalla chegaralari va tayoqchalar, mashina bosilsa — kunlik iz. 5 daqiqadan ko'p yangilanish bo'lmasa — qizil banner.
 */
export function LiveTab({ scope, districtName, initialSelected }: { scope: GpsScope; districtName?: (id: number) => string;
  initialSelected?: number | null }) {
  const { t, tErr } = useI18n();
  const ago = useAgo();
  const [data, setData] = useState<LiveData | null>(null);
  const [layers, setLayers] = useState<MapLayers | null>(null);
  const [selected, setSelected] = useState<number | null>(initialSelected ?? null);
  const firstSel = useRef(initialSelected ?? null);  // «MFY qamrovi» vaqt chizig'idan kelganda — shu mashina tanlangan
  const [day, setDay] = useState(localDay());
  const [track, setTrack] = useState<VehicleTrackDay | null>(null);
  const [now, setNow] = useState(Date.now());
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);

  const key = scope.all_districts ? "all" : String(scope.district_id);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(() => gpsApi.live(scope).then(setData), [key]);
  useEffect(() => {
    setData(null); setLayers(null); setSelected(firstSel.current); setTrack(null);
    firstSel.current = null;
    load().catch(fail);
    gpsApi.map(scope).then(setLayers).catch(fail);
    const poll = window.setInterval(() => { load().catch(() => undefined); }, 60_000);  // zaxira: socket uzilsa ham
    const tick = window.setInterval(() => setNow(Date.now()), 5_000);
    const s = getSocket();
    const onPos = (ev: PositionsEvent) => {  // faqat tanlangan tuman(lar) mashinalari yangilanadi
      if (!idsRef.current.has(ev.district_id)) return;
      const by = new Map(ev.items.map((p) => [p.vehicle_id, p]));
      setData((d) => d && { ...d, vehicles: d.vehicles.map((v) => {
        const p = by.get(v.id);
        return p ? { ...v, position: { lat: p.lat, lng: p.lng, at: p.at, speed: p.speed, course: p.course, source: p.source } } : v;
      }) });
    };
    s.on("vehicle:positions", onPos);
    return () => { window.clearInterval(poll); window.clearInterval(tick); s.off("vehicle:positions", onPos); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, load, fail]);
  const idsRef = useRef<Set<number>>(new Set());
  idsRef.current = new Set(data?.district_ids ?? []);

  useEffect(() => {
    if (selected == null) { setTrack(null); return; }
    let alive = true;
    gpsApi.track(selected, day).then((tr) => alive && setTrack(tr)).catch(fail);
    return () => { alive = false; };
  }, [selected, day, fail]);

  const staleMs = (data?.stale_after_s ?? 300) * 1000;
  const vehicles = useMemo(() => {
    const rank = { moving: 0, stopped: 1, offline: 2 };
    return [...(data?.vehicles ?? [])].sort((a, b) => (a.has_gps ? 0 : 1) - (b.has_gps ? 0 : 1)
      || rank[vehicleState(a, now, staleMs)] - rank[vehicleState(b, now, staleMs)] || a.plate.localeCompare(b.plate));
  }, [data, now, staleMs]);
  const latest = useMemo(() => Math.max(0, ...vehicles.filter((v) => v.has_gps && v.position).map((v) => Date.parse(v.position!.at))), [vehicles]);
  const hasGps = vehicles.some((v) => v.has_gps);
  const counts = useMemo(() => {
    const c = { moving: 0, stopped: 0, offline: 0 };
    vehicles.filter((v) => v.has_gps).forEach((v) => { c[vehicleState(v, now, staleMs)] += 1; });
    return c;
  }, [vehicles, now, staleMs]);

  if (!data) return <Stack alignItems="center" sx={{ py: 4 }}><CircularProgress size={28} /></Stack>;
  return (
    <Stack spacing={1.5} id="gps-live">
      {!hasGps ? <Alert severity="info">{t("live_never")}</Alert>
        : (!latest || now - latest > staleMs) ? <Alert severity="error" variant="filled" id="live-stale">
          {latest ? t("live_stale", { ago: ago(now - latest) }) : t("live_never")}</Alert> : null}
      {layers && layers.mahallas.length === 0 && <Alert severity="warning">{t("live_no_mahallas")}</Alert>}
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
        {latest > 0 && now - latest <= staleMs && <Chip size="small" color="success" variant="outlined" id="live-updated"
          label={t("live_updated", { ago: ago(now - latest) })} />}
        {(["moving", "stopped", "offline"] as const).map((k) => <Chip key={k} size="small" variant="outlined"
          icon={<Box component="span" sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: STATE_COLOR[k], ml: "8px !important" }} />}
          label={`${t(`live_${k}`)} · ${counts[k]}`} />)}
        <Box sx={{ flex: 1 }} />
        <Legend color={BOUNDARY_COLOR} dashed label={t("live_legend_boundary")} />
        <Legend color={STICK_COLOR} label={t("live_legend_stick")} />
      </Stack>
      <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", md: "300px 1fr" } }}>
        <Paper variant="outlined" sx={{ maxHeight: { md: 560 }, overflow: "auto", order: { xs: 2, md: 1 } }}>
          <Typography variant="subtitle2" sx={{ px: 2, pt: 1.5 }}>{t("live_vehicles")} · {vehicles.length}</Typography>
          <List dense id="live-vehicles">
            {vehicles.map((v) => {
              const st = vehicleState(v, now, staleMs);
              const p = v.position;
              const status = !v.has_gps ? t("live_no_gps") : !p ? t("live_no_position")
                : `${t(`live_${st}`)}${st === "moving" && p.speed != null ? " · " + t("live_speed", { n: Math.round(p.speed) }) : ""} · ${ago(now - Date.parse(p.at))}`;
              return (
                <ListItemButton key={v.id} data-vehicle={v.plate} selected={v.id === selected} disabled={!p}
                  onClick={() => setSelected(v.id === selected ? null : v.id)} sx={{ gap: 1.5 }}>
                  <Box sx={{ width: 12, height: 12, borderRadius: "50%", flexShrink: 0, bgcolor: v.has_gps ? STATE_COLOR[st] : "transparent",
                    border: v.has_gps ? 0 : "2px solid #bdbdbd" }} />
                  <ListItemText primary={<span style={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{v.plate}</span>}
                    secondary={<>{districtName && <>{districtName(v.district_id)}<br /></>}{status}{v.driver_name && <><br />{t("live_driver")}: {v.driver_name}{v.driver_phone ? ` · ${v.driver_phone}` : ""}</>}</>} />
                </ListItemButton>
              );
            })}
          </List>
        </Paper>
        <Stack spacing={1} sx={{ order: { xs: 1, md: 2 }, minWidth: 0 }}>
          {selected != null && <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" id="live-track-bar">
            <Typography variant="subtitle2">{t("live_track")}: {vehicles.find((v) => v.id === selected)?.plate}</Typography>
            <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || localDay())} inputProps={{ max: localDay() }} />
            <Typography variant="body2" color="text.secondary">
              {track ? (track.points.length ? t("live_track_points", { n: track.points.length }) : t("live_track_empty")) : ""}</Typography>
            <Button size="small" onClick={() => setSelected(null)}>{t("live_hide_track")}</Button>
          </Stack>}
          <Suspense fallback={<Box sx={{ height: 560, display: "grid", placeItems: "center" }}><CircularProgress size={28} /></Box>}>
            <LiveMap districts={scope.district_id != null ? [scope.district_id] : undefined} viewKey={key} layers={layers} vehicles={vehicles} now={now} staleMs={staleMs} selected={selected}
              onSelect={setSelected} track={track} />
          </Suspense>
        </Stack>
      </Box>
    </Stack>
  );
}

function Legend({ color, label, dashed }: { color: string; label: string; dashed?: boolean }) {
  return (
    <Stack direction="row" spacing={0.75} alignItems="center">
      <Box sx={{ width: 22, borderTop: `3px ${dashed ? "dashed" : "solid"} ${color}` }} />
      <Typography variant="caption" color="text.secondary">{label}</Typography>
    </Stack>
  );
}
