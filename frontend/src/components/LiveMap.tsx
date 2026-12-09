/** Jonli xarita (GPS PR-C, Leaflet + OSM / sun'iy yo'ldosh): mahalla chegaralari, tayoqchalar, mashinalar (holat rangida,
 * yo'nalish strelkasi bilan) va tanlangan mashinaning kunlik izi. Faqat ko'rish. Lazy yuklanadi (alohida bo'lak). */
import { useEffect, useMemo, useRef, useState } from "react";
import { Box } from "@mui/material";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Circle, LayersControl, MapContainer, Marker, Polygon, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import { useI18n } from "@/i18n/I18nContext";
import type { LiveVehicle, MapLayers, VehicleTrackDay } from "@/types";
import { BOUNDARY_COLOR, STATE_COLOR, STICK_COLOR, type VehicleState, vehicleState } from "./liveMapShared";

const UZ: [number, number] = [41.3, 64.5];
const ll = (p: [number, number]): [number, number] => [p[1], p[0]];  // [lng, lat] → [lat, lng]

function icon(state: VehicleState, course: number | null, selected: boolean): L.DivIcon {
  const c = STATE_COLOR[state];
  const size = selected ? 30 : 24;
  const arrow = course != null && state !== "offline"
    ? `<div style="position:absolute;inset:0;transform:rotate(${course}deg)"><div style="position:absolute;left:50%;top:-7px;margin-left:-5px;
        width:0;height:0;border-left:5px solid transparent;border-right:5px solid transparent;border-bottom:8px solid ${c}"></div></div>` : "";
  return L.divIcon({
    className: "", iconSize: [size, size], iconAnchor: [size / 2, size / 2],
    html: `<div style="position:relative;width:${size}px;height:${size}px">${arrow}<div style="width:100%;height:100%;border-radius:50%;
      background:${c};border:${selected ? 3 : 2}px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.45)"></div></div>`,
  });
}

/** Birinchi ma'lumotda (yoki tuman almashganda) xaritani mahallalar / mashinalar chegarasiga moslaydi. */
function Fit({ layers, vehicles, viewKey }: { layers: MapLayers | null; vehicles: LiveVehicle[]; viewKey: string }) {
  const map = useMap();
  const done = useRef<string | null>(null);
  useEffect(() => {
    if (done.current === viewKey || !layers) return;
    const pts: [number, number][] = [];
    layers?.mahallas.forEach((m) => m.boundary.forEach((ring) => ring.forEach((p) => pts.push(ll(p)))));
    if (!pts.length) vehicles.forEach((v) => v.position && pts.push([v.position.lat, v.position.lng]));
    if (!pts.length) return;
    done.current = viewKey;
    map.fitBounds(L.latLngBounds(pts), { padding: [24, 24], maxZoom: 16 });
  }, [map, layers, vehicles, viewKey]);
  return null;
}

function FitTrack({ track }: { track: VehicleTrackDay | null }) {
  const map = useMap();
  useEffect(() => {
    if (track && track.points.length > 1) map.fitBounds(L.latLngBounds(track.points.map((p) => [p[0], p[1]] as [number, number])), { padding: [40, 40], maxZoom: 17 });
  }, [map, track]);
  return null;
}

function Zoom({ onZoom }: { onZoom: (z: number) => void }) {
  const map = useMapEvents({ zoomend: () => onZoom(map.getZoom()) });
  useEffect(() => { onZoom(map.getZoom()); }, [map, onZoom]);
  return null;
}

/** Tanlangan mashinaga xaritani suradi (izi bo'lmasa). */
function FlyTo({ v }: { v: LiveVehicle | null }) {
  const map = useMap();
  const last = useRef<number | null>(null);
  useEffect(() => {
    if (!v?.position || last.current === v.id) return;
    last.current = v.id;
    map.setView([v.position.lat, v.position.lng], Math.max(map.getZoom(), 15));
  }, [map, v]);
  return null;
}

interface Props {
  viewKey: string; layers: MapLayers | null; vehicles: LiveVehicle[]; now: number; staleMs: number;
  selected: number | null; onSelect: (id: number | null) => void; track: VehicleTrackDay | null; height?: number | string;
  /** PR-G2: mahalla chegarasi rangi va izohi (qamrov foizi bo'yicha); berilmasa — oddiy chegara */
  mahallaColor?: (id: number) => string | undefined; mahallaTip?: (id: number) => string;
  /** W3b Grafik: chegara chizig'i (masalan, biriktirilmagan — qizil uzuq), tayoqchalarsiz ko'rinish, mahalla bosilishi */
  mahallaDash?: (id: number) => string | undefined; hideSticks?: boolean;
  onMahallaClick?: (id: number, at: { x: number; y: number }) => void;
}

export default function LiveMap({ viewKey, layers, vehicles, now, staleMs, selected, onSelect, track, height = 560, mahallaColor,
  mahallaTip, mahallaDash, hideSticks, onMahallaClick }: Props) {
  const { t } = useI18n();
  const [zoom, setZoom] = useState(12);
  const mahallaName = useMemo(() => new Map(layers?.mahallas.map((m) => [m.id, m.name]) ?? []), [layers]);
  const sel = vehicles.find((v) => v.id === selected) ?? null;
  return (
    <Box sx={{ height, borderRadius: 1, overflow: "hidden", border: 1, borderColor: "divider" }} id="live-map">
      <MapContainer center={UZ} zoom={6} style={{ height: "100%", width: "100%" }} scrollWheelZoom preferCanvas>
        <LayersControl position="topright">
          <LayersControl.BaseLayer checked name={t("map_layer_map")}>
            <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19} />
          </LayersControl.BaseLayer>
          <LayersControl.BaseLayer name={t("map_layer_sat")}>
            <TileLayer attribution="&copy; Esri" maxZoom={19}
              url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}" />
          </LayersControl.BaseLayer>
        </LayersControl>
        {layers?.mahallas.map((m) => m.boundary.map((ring, i) => {
          const c = mahallaColor?.(m.id), dash = mahallaDash?.(m.id);
          return <Polygon key={`${m.id}-${i}-${c ?? ""}-${dash ?? ""}`} positions={ring.map(ll)} pathOptions={c
            ? { color: c, weight: 2, fillColor: c, fillOpacity: 0.22, dashArray: dash } : { color: BOUNDARY_COLOR, weight: 2, fillOpacity: 0.04, dashArray: "6 4" }}
            eventHandlers={onMahallaClick ? { click: (e) => onMahallaClick(m.id, { x: e.originalEvent.clientX, y: e.originalEvent.clientY }) } : undefined}>
            <Tooltip sticky>{m.name}{mahallaTip ? ` · ${mahallaTip(m.id)}` : ""}</Tooltip>
          </Polygon>;
        }))}
        {!hideSticks && layers?.sticks.map((s) => {
          const tip = <Tooltip sticky>{`${t("live_legend_stick")} ${s.name ?? ""} · ${s.mahalla_ids.map((id) => mahallaName.get(id)).filter(Boolean).join(", ")}`}</Tooltip>;
          if (s.kind === "circle" && s.coords[0])
            return <Circle key={s.id} center={ll(s.coords[0])} radius={s.radius_m ?? 20} pathOptions={{ color: STICK_COLOR, weight: 2 }}>{tip}</Circle>;
          if (s.kind === "polygon") return <Polygon key={s.id} positions={s.coords.map(ll)} pathOptions={{ color: STICK_COLOR, weight: 2, fillOpacity: 0.15 }}>{tip}</Polygon>;
          return <Polyline key={s.id} positions={s.coords.map(ll)} pathOptions={{ color: STICK_COLOR, weight: zoom >= 16 ? 6 : 4, opacity: 0.8 }}>{tip}</Polyline>;
        })}
        {track && track.points.length > 1 && <Polyline positions={track.points.map((p) => [p[0], p[1]] as [number, number])}
          pathOptions={{ color: "#7b1fa2", weight: 4, opacity: 0.85 }} />}
        {vehicles.filter((v) => v.position).map((v) => {
          const st = vehicleState(v, now, staleMs);
          return (
            <Marker key={v.id} position={[v.position!.lat, v.position!.lng]} icon={icon(st, v.position!.course, v.id === selected)}
              zIndexOffset={v.id === selected ? 1000 : 0} eventHandlers={{ click: () => onSelect(v.id === selected ? null : v.id) }}>
              {/* Raqam: yaqinlashtirilganda doim, aks holda hover'da */}
              <Tooltip key={zoom >= 15 ? "p" : "h"} permanent={zoom >= 15} direction="top" offset={[0, -12]}>
                <span style={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{v.plate}</span>
              </Tooltip>
            </Marker>
          );
        })}
        <Zoom onZoom={setZoom} />
        <Fit layers={layers} vehicles={vehicles} viewKey={viewKey} />
        <FitTrack track={track} />
        {!track && <FlyTo v={sel} />}
      </MapContainer>
    </Box>
  );
}
