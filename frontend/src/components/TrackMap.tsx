/** Kunlik iz xaritasi (Texnika KPI): bir yoki bir nechta chiziq (poligon qatnovlari — har biri o'z rangida, raqami bilan).
 * Faqat ko'rish. Lazy yuklanadi (Leaflet — alohida bo'lak). */
import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, Polyline, Tooltip, useMap } from "react-leaflet";
import { MapFrame, MapFrameSync } from "@/components/map/MapFrame";
import { BaseMap } from "@/components/map/BaseMap";

/** Nuqta: yozuvi faqat ustiga kelganda (hover) chiqadi */
export type TrackDot = { lat: number; lng: number; color: string; label: string };
export type TrackLine = { points: [number, number][]; color: string; label?: string };

function Fit({ pts, k }: { pts: [number, number][]; k: string }) {
  const map = useMap();
  useEffect(() => {
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [20, 20], maxZoom: 16 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, k]);
  return null;
}

export default function TrackMap({ lines, dots = [], height = 360, districts }: { lines: TrackLine[]; dots?: TrackDot[]; height?: number;
  /** hudud (M): shu tumanlar chegarasidan tashqarida xarita yuklanmaydi; undefined — xodimning barcha tumanlari, null — cheklovsiz */
  districts?: number[] | null; }) {
  const pts = [...lines.flatMap((l) => l.points), ...dots.map((d) => [d.lat, d.lng] as [number, number])];
  const k = lines.map((l) => `${l.label}:${l.points.length}:${l.points[0]?.join(",")}`).join("|") + dots.map((d) => `${d.lat},${d.lng}`).join("|");
  return (
    <MapFrame height={height} bordered={false}>
    <MapContainer center={pts[0] ?? [41.3, 64.5]} zoom={13} style={{ height: "100%", width: "100%" }} scrollWheelZoom>
      <MapFrameSync />
      <BaseMap districts={districts} content={pts} />
      <Fit pts={pts} k={k} />
      {lines.map((l, i) => l.points.length > 0 && <Polyline key={i} positions={l.points} pathOptions={{ color: l.color, weight: 4, opacity: 0.9 }} />)}
      {lines.map((l, i) => l.points.length > 0 && l.label && <CircleMarker key={`s${i}`} center={l.points[0]} radius={7}
        pathOptions={{ color: "#fff", weight: 2, fillColor: l.color, fillOpacity: 1 }}>
        <Tooltip permanent direction="top" offset={[0, -6]}>{l.label}</Tooltip>
      </CircleMarker>)}
      {dots.map((d, i) => <CircleMarker key={`d${i}-${d.lat}-${d.lng}`} center={[d.lat, d.lng]} radius={9}
        pathOptions={{ color: "#fff", weight: 3, fillColor: d.color, fillOpacity: 1 }}><Tooltip direction="top" offset={[0, -8]}>{d.label}</Tooltip></CircleMarker>)}
    </MapContainer>
    </MapFrame>
  );
}
