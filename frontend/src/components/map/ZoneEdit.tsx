/** Geozonani chizish / tahrirlash qatlami (G1b-3): Geoman — poligon va chiziqda nuqtalarni surish, qo'shish (o'rtadagi nuqta),
 * o'chirish (o'ng tugma); doirada markaz va radius. Qiymat tashqarida (coords — [lng, lat], server bilan bir xil). */
import { useEffect, useRef } from "react";
import L from "leaflet";
import "@geoman-io/leaflet-geoman-free";
import "@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css";
import { useMap } from "react-leaflet";
import type { GzDraft } from "@/types";

const COLOR = "#ea580c";
const r6 = (p: L.LatLng) => [+p.lng.toFixed(6), +p.lat.toFixed(6)];
const TOOL = { polygon: "Polygon", circle: "Circle", line: "Line" } as const;

function read(l: L.Layer, kind: GzDraft["kind"], width: number | null): GzDraft {
  if (kind === "circle") { const c = l as L.Circle; return { kind, coords: r6(c.getLatLng()), radius: Math.round(c.getRadius()), width: null }; }
  if (kind === "line") return { kind, coords: ((l as L.Polyline).getLatLngs() as L.LatLng[]).map(r6), radius: null, width };
  const ring = ((l as L.Polygon).getLatLngs()[0] as L.LatLng[]).map(r6);
  return { kind, coords: [...ring, ring[0]], radius: null, width: null };
}

export interface ZoneEditProps { kind: GzDraft["kind"]; value: GzDraft | null; width: number | null; onChange: (v: GzDraft) => void }

export function ZoneEdit({ kind, value, width, onChange }: ZoneEditProps) {
  const map = useMap();
  const last = useRef<GzDraft | null>(null);  // shu qatlamning o'zidan chiqqan qiymat — qayta chizilmaydi
  const layer = useRef<L.Layer | null>(null);
  const cb = useRef({ onChange, width });
  cb.current = { onChange, width };

  useEffect(() => {  // hali chizilmagan — chizish rejimi
    if (value) return;
    map.pm.setGlobalOptions({ snappable: false });
    const onCreate = (e: { layer: L.Layer }) => {
      const v = read(e.layer, kind, cb.current.width);
      map.removeLayer(e.layer);
      cb.current.onChange(v);
    };
    map.on("pm:create", onCreate as unknown as L.LeafletEventHandlerFn);
    map.pm.enableDraw(TOOL[kind], { tooltips: false, pathOptions: { color: COLOR }, templineStyle: { color: COLOR, radius: 10 }, hintlineStyle: { color: COLOR, dashArray: "5 5" } });
    return () => { map.off("pm:create", onCreate as unknown as L.LeafletEventHandlerFn); map.pm.disableDraw(); };
  }, [map, kind, value === null]);  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!value || value === last.current) return;
    if (layer.current) map.removeLayer(layer.current);
    const ll = (p: number[]): [number, number] => [p[1], p[0]];
    const opt = { color: COLOR, weight: 3, fillOpacity: 0.15, renderer: L.svg() };
    const pts = value.coords as number[][];
    const l = value.kind === "circle" ? L.circle(ll(value.coords as number[]), { ...opt, radius: value.radius ?? 50 })
      : value.kind === "line" ? L.polyline(pts.map(ll), { ...opt, weight: 5 })
      : L.polygon((pts.length > 1 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1] ? pts.slice(0, -1) : pts).map(ll), opt);
    l.addTo(map);
    const emit = () => { const v = read(l, value.kind, cb.current.width); last.current = v; cb.current.onChange(v); };
    l.on("pm:edit", emit);
    l.pm.enable({ snappable: false, allowSelfIntersection: true, removeLayerBelowMinVertexCount: false });
    layer.current = l;
  }, [map, value]);

  useEffect(() => () => { if (layer.current) map.removeLayer(layer.current); }, [map]);
  return null;
}
