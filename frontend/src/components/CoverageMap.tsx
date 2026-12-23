/** Mahalla qamrovi xaritasi (GPS PR-E): chegara va tayoqchalar holat rangida — o'tilgan / hafta ichida oldin o'tilgan /
 * faqat tez / o'tilmagan. Faqat ko'rish. Lazy yuklanadi (Leaflet — alohida bo'lak). */
import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapContainer, Polygon, Polyline, Tooltip, useMap } from "react-leaflet";
import { MapFrame, MapFrameSync } from "@/components/map/MapFrame";
import { BaseMap } from "@/components/map/BaseMap";
import type { CoverageStick, StickStatus } from "@/types";

const STICK_STATUS_COLOR: Record<StickStatus, string> = { ok: "#2e7d32", prev: "#00897b", tez: "#8e24aa", yoq: "#d32f2f" };
const ll = (p: [number, number]): [number, number] => [p[1], p[0]];  // [lng, lat] → [lat, lng]

function Fit({ pts, k }: { pts: [number, number][]; k: string }) {
  const map = useMap();
  useEffect(() => {
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [16, 16], maxZoom: 17 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, k]);
  return null;
}

export default function CoverageMap({ boundary, sticks, labels, districts }: {
  boundary: [number, number][] | null; sticks: CoverageStick[]; labels: Record<StickStatus, string>;
  /** hudud (M): shu tumanlar chegarasidan tashqarida xarita yuklanmaydi; undefined — xodimning barcha tumanlari, null — cheklovsiz */
  districts?: number[] | null;
}) {
  const pts = [...(boundary ?? []), ...sticks.flatMap((s) => s.coords)].map(ll);
  return (
    <MapFrame height={320} bordered={false}>
    <MapContainer center={pts[0] ?? [41.3, 64.5]} zoom={14} style={{ height: "100%", width: "100%" }} scrollWheelZoom>
      <MapFrameSync />
      <BaseMap districts={districts} content={pts} />
      <Fit pts={pts} k={`${sticks.length}-${pts[0]?.join(",")}`} />
      {boundary && <Polygon positions={boundary.map(ll)} pathOptions={{ color: "#1565c0", weight: 2, fillOpacity: 0.05 }} />}
      {sticks.map((s) => <Polyline key={s.id} positions={s.coords.map(ll)}
        pathOptions={{ color: STICK_STATUS_COLOR[s.status], weight: 5, opacity: 0.9 }}>
        <Tooltip sticky>{(s.name ?? `#${s.id}`) + " — " + labels[s.status] + (s.at ? ` · ${s.at}` : "")
          + (s.speed != null ? ` · ${Math.round(s.speed)} km/soat` : "") + (s.near_m != null ? ` · ${s.near_m} m` : "")}</Tooltip>
      </Polyline>)}
    </MapContainer>
    </MapFrame>
  );
}
