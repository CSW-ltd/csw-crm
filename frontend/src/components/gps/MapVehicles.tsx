/** «Xarita» (X1): texnika ro'yxati, mashina kartasi (kunlik izi bilan) va «GPS ma'lumoti kelmayapti» ogohlantirishi. */
import { useEffect, useMemo, useState } from "react";
import { Alert, Box, Chip, CircularProgress, IconButton, List, ListItemButton, ListItemText, Stack, TextField, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import { STATE_COLOR, vehicleState, type VehicleState } from "@/components/liveMapShared";
import { useI18n } from "@/i18n/I18nContext";
import { searchKey } from "@/lib/searchKey";
import { useAgo } from "@/pages/gps/LiveTab";
import type { LiveVehicle, VehicleTrackDay } from "@/types";

export const localDay = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);
const mono = { fontFamily: "ui-monospace, monospace", fontWeight: 700 } as const;
const RANK: Record<VehicleState, number> = { moving: 0, stopped: 1, offline: 2 };

function useNow(ms = 5000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const h = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(h); }, [ms]);
  return now;
}

export function LiveStale({ list, staleMs }: { list: LiveVehicle[]; staleMs: number }) {
  const { t } = useI18n();
  const ago = useAgo();
  const now = useNow();
  const gps = list.filter((v) => v.has_gps);
  const latest = Math.max(0, ...gps.filter((v) => v.position).map((v) => Date.parse(v.position!.at)));
  if (!gps.length) return <Alert severity="info">{t("live_never")}</Alert>;
  if (latest && now - latest <= staleMs) return null;
  return <Alert severity="error" variant="filled" id="live-stale">{latest ? t("live_stale", { ago: ago(now - latest) }) : t("live_never")}</Alert>;
}

export function VehicleList({ list, ready, staleMs, selected, onPick, districtName }: { list: LiveVehicle[]; ready: boolean; staleMs: number;
  selected: number | null; onPick: (v: LiveVehicle) => void; districtName?: (id: number) => string | undefined }) {
  const { t } = useI18n();
  const ago = useAgo();
  const now = useNow();
  const [q, setQ] = useState("");
  const [only, setOnly] = useState<VehicleState | null>(null);
  const rows = useMemo(() => list.map((v) => ({ v, st: vehicleState(v, now, staleMs) }))
    .sort((a, b) => Number(b.v.has_gps) - Number(a.v.has_gps) || RANK[a.st] - RANK[b.st] || a.v.plate.localeCompare(b.v.plate)), [list, now, staleMs]);
  const count = (s: VehicleState) => rows.filter((r) => r.v.has_gps && r.st === s).length;
  const k = searchKey(q);
  const shown = rows.filter((r) => (!only || (r.v.has_gps && r.st === only)) && (!k || searchKey(`${r.v.plate} ${r.v.driver_name ?? ""} ${r.v.mahallas ?? ""}`).includes(k)));
  return <>
    <Box sx={{ p: 1.25, borderBottom: 1, borderColor: "divider" }}>
      <TextField size="small" fullWidth label={t("map_veh_search")} value={q} onChange={(e) => setQ(e.target.value)} id="map-veh-search" />
      <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" sx={{ mt: 1 }}>
        {(["moving", "stopped", "offline"] as const).map((s) => <Chip key={s} size="small" clickable data-veh-state={s} variant={only === s ? "filled" : "outlined"}
          onClick={() => setOnly(only === s ? null : s)} icon={<Box component="span" sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: STATE_COLOR[s], ml: "8px !important" }} />}
          label={`${t(`live_${s}`)} · ${count(s)}`} />)}
      </Stack>
    </Box>
    <List dense id="map-vehicles" sx={{ overflow: "auto", flex: 1, py: 0.5 }}>
      {!ready && <Box sx={{ p: 2, textAlign: "center" }}><CircularProgress size={24} /></Box>}
      {ready && !shown.length && <Typography color="text.secondary" sx={{ p: 2 }}>{t("gz_nothing")}</Typography>}
      {shown.map(({ v, st }) => {
        const p = v.position;
        const status = !v.has_gps ? t("live_no_gps") : !p ? t("live_no_position")
          : `${t(`live_${st}`)}${st === "moving" && p.speed != null ? ` · ${t("live_speed", { n: Math.round(p.speed) })}` : ""} · ${ago(now - Date.parse(p.at))}`;
        return <ListItemButton key={v.id} data-vehicle={v.plate} selected={v.id === selected} disabled={!p} onClick={() => onPick(v)} sx={{ gap: 1.5 }}>
          <Box sx={{ width: 12, height: 12, borderRadius: "50%", flexShrink: 0, bgcolor: v.has_gps ? STATE_COLOR[st] : "transparent", border: v.has_gps ? 0 : "2px solid #bdbdbd" }} />
          <ListItemText primary={<span style={mono}>{v.plate}</span>} secondary={[districtName?.(v.district_id), status, v.driver_name].filter(Boolean).join(" · ")} />
        </ListItemButton>;
      })}
    </List>
  </>;
}

export function VehicleInfo({ v, staleMs, district, onClose, day, onDay, track }: { v: LiveVehicle; staleMs: number; district?: string; onClose: () => void;
  day: string; onDay: (d: string) => void; track: VehicleTrackDay | null }) {
  const { t } = useI18n();
  const ago = useAgo();
  const now = useNow();
  const st = vehicleState(v, now, staleMs), p = v.position;
  const rows: [string, string][] = [[t("gz_kind"), v.model ?? "—"],
    [t("gz_veh_state"), t(`live_${st}`) + (st === "moving" && p?.speed != null ? ` · ${t("live_speed", { n: Math.round(p.speed) })}` : "")],
    [t("gz_veh_signal"), p ? t("gz_veh_ago", { ago: ago(now - Date.parse(p.at)) }) : "—"],
    [t("live_driver"), v.driver_name ? `${v.driver_name}${v.driver_phone ? ` · ${v.driver_phone}` : ""}` : "—"], [t("gz_mahalla"), v.mahallas || "—"]];
  return <>
    <Stack direction="row" alignItems="flex-start">
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography variant="caption" color="text.secondary">{district}</Typography>
        <Stack direction="row" spacing={1} alignItems="center"><Box sx={{ width: 12, height: 12, borderRadius: "50%", bgcolor: STATE_COLOR[st] }} />
          <Typography variant="subtitle1" sx={mono}>{v.plate}</Typography></Stack>
      </Box>
      <IconButton size="small" aria-label={t("close")} onClick={onClose}><CloseIcon fontSize="small" /></IconButton>
    </Stack>
    <Box sx={{ display: "grid", gridTemplateColumns: "120px 1fr", gap: "4px 10px", mt: 1 }}>
      {rows.map(([k, x]) => [<Typography key={k} variant="body2" color="text.secondary">{k}</Typography>, <Typography key={`${k}v`} variant="body2">{x}</Typography>])}
    </Box>
    <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 1.5 }} id="map-track">
      <TextField size="small" type="date" label={t("live_track")} value={day} onChange={(e) => onDay(e.target.value || localDay())} inputProps={{ max: localDay() }} InputLabelProps={{ shrink: true }} />
      <Typography variant="body2" color="text.secondary">{track ? (track.points.length ? t("live_track_points", { n: track.points.length }) : t("live_track_empty")) : ""}</Typography>
    </Stack>
  </>;
}
