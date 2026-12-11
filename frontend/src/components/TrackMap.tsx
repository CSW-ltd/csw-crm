/** Kunlik iz xaritasi (Texnika KPI): bir yoki bir nechta chiziq (poligon qatnovlari — har biri o'z rangida, raqami bilan).
 * Faqat ko'rish. Lazy yuklanadi (Leaflet — alohida bo'lak). */
import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";

export type TrackLine = { points: [number, number][]; color: string; label?: string };

function Fit({ pts, k }: { pts: [number, number][]; k: string }) {
  const map = useMap();
  useEffect(() => {
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [20, 20], maxZoom: 16 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, k]);
  return null;
}

export default function TrackMap({ lines, height = 360 }: { lines: TrackLine[]; height?: number }) {
  const pts = lines.flatMap((l) => l.points);
  const k = lines.map((l) => `${l.label}:${l.points.length}:${l.points[0]?.join(",")}`).join("|");
  return (
    <MapContainer center={pts[0] ?? [41.3, 64.5]} zoom={13} style={{ height, width: "100%", borderRadius: 8 }} scrollWheelZoom>
      <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="&copy; OpenStreetMap" maxZoom={19} />
      <Fit pts={pts} k={k} />
      {lines.map((l, i) => l.points.length > 0 && <Polyline key={i} positions={l.points} pathOptions={{ color: l.color, weight: 4, opacity: 0.9 }} />)}
      {lines.map((l, i) => l.points.length > 0 && l.label && <CircleMarker key={`s${i}`} center={l.points[0]} radius={7}
        pathOptions={{ color: "#fff", weight: 2, fillColor: l.color, fillOpacity: 1 }}>
        <Tooltip permanent direction="top" offset={[0, -6]}>{l.label}</Tooltip>
      </CircleMarker>)}
    </MapContainer>
  );
}
