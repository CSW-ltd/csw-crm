/** Geozonalar xaritasidagi jonli texnika (M2, 2026-12-23): MapContainer ichida alohida qatlam — har yangilanishda faqat mashinalar
 * qayta chiziladi, minglab geozona emas. Ma'lumot: /gps/live + socket `vehicle:positions` (zaxira — har daqiqada). */
import { useEffect, useMemo, useRef, useState } from "react";
import { Marker, Tooltip, useMapEvents } from "react-leaflet";
import { gpsApi } from "@/api/endpoints";
import { vehicleState } from "@/components/liveMapShared";
import { getSocket } from "@/lib/socket";
import type { GpsScope, LiveData, LiveVehicle, PositionsEvent } from "@/types";
import { vehicleIcon } from "./vehicleIcon";

export interface LiveProps { scope: GpsScope; show: boolean; selected: number | null; onPick: (id: number) => void;
  /** ro'yxat yangilandi (parent: sanoq va tanlangan mashina kartasi) */
  onData: (vehicles: LiveVehicle[], staleMs: number) => void }

export function LiveLayer({ scope, show, selected, onPick, onData, onBox }: LiveProps & { onBox: (box: string) => void }) {
  const [data, setData] = useState<LiveData | null>(null);
  const [now, setNow] = useState(Date.now());
  const key = scope.all_districts ? "all" : String(scope.district_id);
  const cb = useRef({ onData, onBox });
  cb.current = { onData, onBox };

  useEffect(() => {
    let on = true, ids = new Set<number>();
    const load = () => gpsApi.live(scope).then((d) => { if (on) { ids = new Set(d.district_ids); setData(d); } }).catch(() => undefined);
    load();
    const s = getSocket();
    const onPos = (ev: PositionsEvent) => {
      if (!ids.has(ev.district_id)) return;
      const by = new Map(ev.items.map((x) => [x.vehicle_id, x]));
      setData((d) => d && { ...d, vehicles: d.vehicles.map((v) => {
        const x = by.get(v.id);
        return x ? { ...v, position: { lat: x.lat, lng: x.lng, at: x.at, speed: x.speed, course: x.course, source: x.source } } : v;
      }) });
    };
    s.on("vehicle:positions", onPos);
    const poll = window.setInterval(load, 60_000), tick = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => { on = false; s.off("vehicle:positions", onPos); window.clearInterval(poll); window.clearInterval(tick); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const placed = useMemo(() => (data?.vehicles ?? []).filter((v) => v.position), [data]);
  const staleMs = (data?.stale_after_s ?? 300) * 1000;
  useEffect(() => { if (data) cb.current.onData(data.vehicles, staleMs); }, [data, staleMs]);
  useEffect(() => {  // hududdan tashqaridagi mashinaga ham surib borish mumkin bo'lsin (BaseMap content)
    if (!show || !placed.length) { cb.current.onBox(""); return; }
    const la = placed.map((v) => v.position!.lat), ln = placed.map((v) => v.position!.lng);
    cb.current.onBox([Math.min(...la), Math.min(...ln), Math.max(...la), Math.max(...ln)].map((x) => x.toFixed(2)).join(","));
  }, [placed, show]);

  const map = useMapEvents({ zoomend: () => setZoom(map.getZoom()) });
  const [zoom, setZoom] = useState(() => map.getZoom());
  if (!show) return null;
  return <>{placed.map((v) => {
    const on = v.id === selected;
    return <Marker key={v.id} position={[v.position!.lat, v.position!.lng]} icon={vehicleIcon(vehicleState(v, now, staleMs), v.position!.course, on)}
      zIndexOffset={on ? 1000 : 0} eventHandlers={{ click: () => onPick(v.id) }} title={v.plate}>
      <Tooltip key={zoom >= 14 ? "p" : "h"} permanent={zoom >= 14} direction="top" offset={[0, -12]}>
        <span style={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{v.plate}</span></Tooltip>
    </Marker>;
  })}</>;
}
