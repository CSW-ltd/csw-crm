/** «Treklar» xaritasi (G2): izlar (tezlik yoki mashina rangida), signal uzilishi — uzuq chiziq, to'xtash / tezlik belgilari,
 * geozonalar qatlami va qayta o'ynatish belgilari. Izlar canvas'da va alohida memo — o'ynatishda faqat belgilar siljiydi. Lazy. */
import { memo, useEffect, useMemo } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Circle, CircleMarker, MapContainer, Marker, Polygon, Polyline, Tooltip, useMap } from "react-leaflet";
import { BaseMap } from "@/components/map/BaseMap";
import { MapFrame, MapFrameSync } from "@/components/map/MapFrame";
import { GZ_COLOR } from "@/components/GeozoneMap";
import { useI18n } from "@/i18n/I18nContext";
import { SPEED_COLORS, clock, dur, speedBand, posAt, type TrailView } from "@/lib/trail";
import type { GzShape } from "@/types";

type P = [number, number];
const ll = (p: number[]): P => [p[1], p[0]];

function Fit({ pts, k }: { pts: P[]; k: string }) {
  const map = useMap();
  useEffect(() => {
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [36, 36], maxZoom: 17, animate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, k]);
  return null;
}

const Trace = memo(function Trace({ v, bySpeed, limit, dim, marks, onPick }: { v: TrailView; bySpeed: boolean; limit: number; dim: boolean; marks: boolean; onPick: (key: string) => void }) {
  const { t } = useI18n();
  const lines = useMemo(() => {
    const gaps = new Set(v.gaps.map((g) => g.t1));
    const out: { pts: P[]; color: string; lost?: boolean }[] = [];
    let cur: { pts: P[]; color: string } | null = null;
    for (let i = 1; i < v.points.length; i++) {
      const a = v.points[i - 1], b = v.points[i];
      if (gaps.has(b[3])) { out.push({ pts: [[a[0], a[1]], [b[0], b[1]]], color: "#111827", lost: true }); cur = null; continue; }
      const color = bySpeed ? SPEED_COLORS[speedBand(b[2], limit)] : v.color;
      if (!cur || cur.color !== color) { cur = { pts: [[a[0], a[1]]], color }; out.push(cur); }
      cur.pts.push([b[0], b[1]]);
    }
    return out;
  }, [v, bySpeed, limit]);
  const first = v.points[0], last = v.points[v.points.length - 1];
  const ev = useMemo(() => ({ click: () => onPick(v.key) }), [onPick, v.key]);
  const op = dim ? 0.35 : 0.9;
  return <>
    {lines.map((l, i) => <Polyline key={`${i}-${l.color}-${dim}`} positions={l.pts} eventHandlers={ev}
      pathOptions={{ color: l.color, weight: l.lost ? 2 : dim ? 3 : 4, opacity: op, dashArray: l.lost ? "4 7" : undefined }} />)}
    {marks && <>
      {v.stops.map((s) => <CircleMarker key={`s${s.t0}`} center={[s.lat, s.lng]} radius={6} pathOptions={{ color: "#fff", weight: 2, fillColor: "#475569", fillOpacity: 1 }}>
        <Tooltip>{t("trl_stop")}: {clock(s.t0)}–{clock(s.t1)} · {dur(s.t1 - s.t0)}</Tooltip></CircleMarker>)}
      {v.gaps.map((g) => <CircleMarker key={`g${g.t0}`} center={g.a} radius={6} pathOptions={{ color: "#111827", weight: 2, fillColor: "#fff", fillOpacity: 1 }}>
        <Tooltip>{t("trl_gap")}: {clock(g.t0)}–{clock(g.t1)} · {dur(g.t1 - g.t0)}</Tooltip></CircleMarker>)}
      {v.over.map((o) => <CircleMarker key={`o${o.t}`} center={[o.lat, o.lng]} radius={7} pathOptions={{ color: "#fff", weight: 2, fillColor: "#dc2626", fillOpacity: 1 }}>
        <Tooltip>{t("trl_kmh", { n: o.v })} · {clock(o.t)}</Tooltip></CircleMarker>)}
      {first && <CircleMarker center={[first[0], first[1]]} radius={5} pathOptions={{ color: "#166534", weight: 3, fillColor: "#fff", fillOpacity: 1 }}><Tooltip>{clock(first[3])}</Tooltip></CircleMarker>}
      {last && last !== first && <CircleMarker center={[last[0], last[1]]} radius={5} pathOptions={{ color: v.color, weight: 3, fillColor: "#fff", fillOpacity: 1 }}><Tooltip>{clock(last[3])}</Tooltip></CircleMarker>}
    </>}
  </>;
});

const Zones = memo(function Zones({ zones }: { zones: GzShape[] }) {
  return <>{zones.map((z) => {
    const opt = { color: GZ_COLOR[z.layer], weight: 1.5, opacity: 0.6, fillOpacity: 0 };
    const tip = <Tooltip sticky>{z.name ?? `#${z.id}`}</Tooltip>;
    if (z.kind === "circle") return <Circle key={z.id} center={ll(z.coords as number[])} radius={z.radius ?? z.width ?? 10} pathOptions={opt}>{tip}</Circle>;
    const pts = (z.coords as number[][]).map(ll);
    return z.kind === "line" ? <Polyline key={z.id} positions={pts} pathOptions={opt}>{tip}</Polyline> : <Polygon key={z.id} positions={pts} pathOptions={opt}>{tip}</Polygon>;
  })}</>;
});

const icon = (color: string) => L.divIcon({ className: "", iconSize: [22, 22], iconAnchor: [11, 11],
  html: `<div style="width:22px;height:22px;border-radius:50%;background:${color};border:3px solid #fff;box-shadow:0 1px 5px rgba(0,0,0,.5)"></div>` });

export default function TrailMap({ views, active, bySpeed, limit, zones, focus, fitKey, play, playing, districts, onPick, overlay, height = 560 }: {
  views: TrailView[]; active: string | null; bySpeed: boolean; limit: number; zones: GzShape[];
  /** ro'yxatdan bosilgan qatnov / to'xtash oralig'i */
  focus: { k: string; pts: P[] } | null; fitKey: string;
  /** kun boshidan soniya; null — o'ynatilmayapti */
  play: number | null; playing: TrailView[]; districts: number[] | undefined; onPick: (key: string) => void; overlay?: React.ReactNode; height?: number;
}) {
  const { t } = useI18n();
  const all = useMemo(() => views.flatMap((v) => v.points.map((p) => [p[0], p[1]] as P)), [views]);
  const icons = useMemo(() => new Map(views.map((v) => [v.color, icon(v.color)])), [views]);
  return (
    <MapFrame height={height} id="trail-map" overlay={overlay}>
      <MapContainer center={[41.3, 64.5]} zoom={6} preferCanvas style={{ height: "100%", width: "100%" }} scrollWheelZoom>
        <MapFrameSync />
        <BaseMap districts={districts} content={all} />
        <Zones zones={zones} />
        {views.map((v) => <Trace key={v.key} v={v} bySpeed={bySpeed} limit={limit} dim={active != null && active !== v.key} marks={active === v.key || views.length === 1} onPick={onPick} />)}
        {focus && focus.pts.length > 1 && <Polyline key={focus.k} positions={focus.pts} interactive={false} pathOptions={{ color: "#1d4ed8", weight: 9, opacity: 0.3 }} />}
        <Fit pts={all} k={fitKey} />
        {focus && <Fit pts={focus.pts} k={focus.k} />}
        {play != null && playing.map((v) => {
          const p = posAt(v, play);
          return p && <Marker key={v.key} position={[p.lat, p.lng]} icon={icons.get(v.color) ?? icon(v.color)} zIndexOffset={1000}>
            <Tooltip permanent direction="top" offset={[0, -12]}><b>{v.plate}</b> · {p.lost ? t("trl_gap") : t("trl_kmh", { n: p.speed })}</Tooltip></Marker>;
        })}
      </MapContainer>
    </MapFrame>
  );
}
