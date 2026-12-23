/** «Hisobotlar» xaritasi (G3): to'xtash / tezlik / reys belgilari, geozonalar (borilgan — yashil, borilmagan — qizil), tanlangan qator izi. Lazy. */
import { useEffect, useMemo } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Circle, CircleMarker, MapContainer, Polygon, Polyline, Tooltip, useMap } from "react-leaflet";
import { BaseMap } from "@/components/map/BaseMap";
import { MapFrame, MapFrameSync } from "@/components/map/MapFrame";
import type { GzShape } from "@/types";

type P = [number, number];
export interface ReportMark { key: string; at: P; color: string; tip: string }
const ll = (p: number[]): P => [p[1], p[0]];
function Fit({ pts, k }: { pts: P[]; k: string }) {
  const map = useMap();
  useEffect(() => { if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [36, 36], maxZoom: 17, animate: false }); }, [map, k]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
export default function ReportMap({ marks, zones, visited, line, fitKey, district }: { marks: ReportMark[]; zones: GzShape[]; visited: Set<number>; line: P[]; fitKey: string; district: number }) {
  // borilgani bo'lsa shularga yaqinlashadi: uzoqdagi bitta geozona xaritani kichraytirib yubormasin
  const near = useMemo(() => { const v = zones.filter((z) => visited.has(z.id)); return v.length ? v : zones; }, [zones, visited]);
  const pts = useMemo<P[]>(() => [...marks.map((m) => m.at), ...near.flatMap((z) => (z.kind === "circle" ? [ll(z.coords as number[])] : (z.coords as number[][]).map(ll)))], [marks, near]);
  return <MapFrame height={560} id="report-map"><MapContainer center={[41.3, 64.5]} zoom={6} preferCanvas style={{ height: "100%", width: "100%" }} scrollWheelZoom>
    <MapFrameSync />
    <BaseMap districts={[district]} content={line.length ? line : pts} />
    {zones.map((z) => {
      const ok = visited.has(z.id), opt = { color: ok ? "#16a34a" : "#dc2626", weight: 2, fillOpacity: z.layer === "boundary" ? 0 : 0.12 };
      const tip = <Tooltip sticky>{z.name ?? `#${z.id}`}</Tooltip>;
      if (z.kind === "circle") return <Circle key={`${z.id}-${ok}`} center={ll(z.coords as number[])} radius={z.radius ?? z.width ?? 10} pathOptions={opt}>{tip}</Circle>;
      const c = (z.coords as number[][]).map(ll);
      return z.kind === "line" ? <Polyline key={`${z.id}-${ok}`} positions={c} pathOptions={opt}>{tip}</Polyline> : <Polygon key={`${z.id}-${ok}`} positions={c} pathOptions={opt}>{tip}</Polygon>;
    })}
    {line.length > 1 && <Polyline key={`l${line.length}-${line[0].join()}`} positions={line} pathOptions={{ color: "#2563eb", weight: 5, opacity: 0.85 }} />}
    {marks.map((m) => <CircleMarker key={m.key} center={m.at} radius={6} pathOptions={{ color: "#fff", weight: 2, fillColor: m.color, fillOpacity: 1 }}><Tooltip>{m.tip}</Tooltip></CircleMarker>)}
    <Fit pts={pts} k={fitKey} />
    {line.length > 1 && <Fit pts={line} k={`${line.length}-${line[0].join()}-${line[line.length - 1].join()}`} />}
  </MapContainer></MapFrame>;
}
