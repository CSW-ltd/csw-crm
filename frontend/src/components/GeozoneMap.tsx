/** Dispatch «Geozonalar» xaritasi (G1a): tanlangan guruhlardagi geozonalar qatlam rangida, tasdiq kutayotgan / SmartGPS'da yo'q
 * (gone) — shtrix, tanlangani — qalin ko'k. Ko'p shakl uchun canvas rejimi (preferCanvas). Lazy yuklanadi. */
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Circle, MapContainer, Polygon, Polyline, Tooltip, useMap } from "react-leaflet";
import type { GzDraft, GzLayer, GzShape } from "@/types";
import { ZoneEdit, type ZoneEditProps } from "@/components/map/ZoneEdit";
import { MapFrame, MapFrameSync } from "@/components/map/MapFrame";
import { BaseMap } from "@/components/map/BaseMap";
import { LiveLayer, type LiveProps } from "@/components/map/LiveLayer";

export const GZ_COLOR: Record<GzLayer, string> = { boundary: "#2f6fd6", stick: "#2e9e5b", msp: "#d97706", kon: "#0e7490", contract: "#7c3aed",
  poligon: "#6b7280", other: "#db2777" };
const ll = (p: number[]): [number, number] => [p[1], p[0]];

/** Qo'shimcha shakl (G1b-3): so'ralgan / eski ko'rinish */
export interface Ghost { id: string | number; shape: GzDraft; color: string; dashed?: boolean; label: string; onClick?: () => void }

function pointsOf(z: Pick<GzShape, "kind" | "coords">): [number, number][] {
  if (z.kind === "circle") return [ll(z.coords as number[])];
  return (z.coords as number[][]).map(ll);
}

function Fit({ zones, k }: { zones: GzShape[]; k: string }) {
  const map = useMap();
  useEffect(() => {
    // tuman / mahalla chegaralari bo'lsa — shularga: uzoqdagi bitta geozona butun xaritani kichraytirib yubormasin
    const area = zones.filter((z) => z.node), base = area.length ? area : zones.filter((z) => z.layer === "boundary");
    const pts = (base.length ? base : zones).flatMap(pointsOf);
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [24, 24], maxZoom: 17, animate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, k]);
  return null;
}

/** Berilgan shakllarga yaqinlashish (papka bosilganda — uning chizmasi yoki ichidagilari); k o'zgarganda. */
function FitShapes({ zones, k, padRight = 0 }: { zones: GzShape[]; k: string; padRight?: number }) {
  const map = useMap();
  useEffect(() => {
    const pts = zones.flatMap(pointsOf);
    if (!pts.length) return;
    const b = L.latLngBounds(pts);
    // o'ngdagi karta xaritaning katta qismini yopmasa — shakl kartaning chap tomonida ko'rinsin
    const right = padRight && map.getSize().x > padRight * 2 ? padRight : 48;
    // animatsiyasiz: hudud cheklovi (BaseMap setMaxBounds) yangilansa uchish yarmida to'xtab, shakl juda kichik ko'rinib qolardi
    map.fitBounds(b, { paddingTopLeft: [48, 48], paddingBottomRight: [right, 48], maxZoom: 18, animate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, k]);
  return null;
}

/** Tanlangan mashinaga (bitta nuqta) yoki uning iziga yaqinlashish — k o'zgarganda (X1). */
function Go({ pts, k }: { pts: [number, number][]; k: string }) {
  const map = useMap();
  useEffect(() => {
    if (pts.length === 1) map.setView(pts[0], Math.max(map.getZoom(), 15), { animate: false });
    else if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [48, 48], maxZoom: 17, animate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, k]);
  return null;
}

export default function GeozoneMap({ zones, selected, onPick, fitKey, focusKey, focus, height = 640, full, onFull, overlay, padRight, districts, live, ghosts, edit, track, go }: {
  zones: GzShape[]; selected: number | null; onPick: (id: number) => void; fitKey: string;
  /** o'zgarganda xarita tanlangan geozonaga yaqinlashadi */
  focusKey?: string;
  /** papka / geozona bosilganda yaqinlashadigan shakllar (k — har bosishda yangi) */
  focus?: { zones: GzShape[]; k: string } | null;
  height?: number | string; full?: boolean; onFull?: (v: boolean) => void; overlay?: ReactNode;
  ghosts?: Ghost[];
  /** chizish / tahrirlash rejimi (G1b-3): boshqa geozonalar bosilmaydi */
  edit?: ZoneEditProps;
  /** jonli texnika qatlami (M2) */
  live?: LiveProps;
  /** tanlangan mashinaning kunlik izi [lat, lng] va yaqinlashish nuqtalari (X1) */
  track?: [number, number][]; go?: { pts: [number, number][]; k: string } | null;
  /** hudud (M): shu tumanlar chegarasidan tashqarida xarita yuklanmaydi; undefined — xodimning barcha tumanlari, null — cheklovsiz */
  districts?: number[] | null;
  /** o'ng tomonda karta ochiq bo'lsa — uning kengligi (px) */
  padRight?: number;
}) {
  const sel = useMemo(() => zones.find((z) => z.id === selected) ?? null, [zones, selected]);
  const [vehBox, setVehBox] = useState("");
  const content = useMemo(() => {
    const p = [...zones, ...(focus?.zones ?? []), ...(ghosts ?? []).map((g) => g.shape)].flatMap(pointsOf);
    if (track) p.push(...track);
    if (go) p.push(...go.pts);
    if (vehBox) { const [s, w, n, e] = vehBox.split(",").map(Number); p.push([s, w], [n, e]); }
    return p;
  }, [zones, focus, vehBox, ghosts, track, go]);
  const pick = useRef(onPick);
  pick.current = edit ? () => undefined : onPick;
  const center = zones.length ? pointsOf(zones[0])[0] : ([41.3, 64.5] as [number, number]);
  // mashina yangilanganda geozonalar qayta chizilmasin
  const drawn = useMemo(() => zones.map((z) => {
        const on = z.id === selected;
        const color = on ? "#1f5fbf" : z.gone ? "#c2410c" : GZ_COLOR[z.layer];
        const opt = { color, weight: on ? 4 : z.layer === "stick" ? 5 : 2, opacity: 0.9, dashArray: z.gone ? "6 5" : undefined,
          fillOpacity: on ? 0.3 : z.node ? 0.04 : 0.12 };  // tugun chizmasi (papka) — ichidagilar ko'rinsin
        const tip = <Tooltip sticky>{z.name ?? `#${z.id}`}</Tooltip>;
        const ev = { click: () => pick.current(z.id) };
        if (z.kind === "circle") return <Circle key={z.id} center={ll(z.coords as number[])} radius={z.radius ?? z.width ?? 10} pathOptions={opt} eventHandlers={ev}>{tip}</Circle>;
        if (z.kind === "line") return <Polyline key={z.id} positions={pointsOf(z)} pathOptions={opt} eventHandlers={ev}>{tip}</Polyline>;
        return <Polygon key={z.id} positions={pointsOf(z)} pathOptions={opt} eventHandlers={ev}>{tip}</Polygon>;
      }), [zones, selected]);
  return (
    <MapFrame height={height} full={full} onFull={onFull} overlay={overlay} id="gz-map">
    <MapContainer center={center} zoom={zones.length ? 13 : 6} preferCanvas style={{ height: "100%", width: "100%" }} scrollWheelZoom>
      <MapFrameSync />
      <BaseMap districts={districts} content={content} />
      <Fit zones={zones} k={fitKey} />
      {drawn}
      {ghosts?.map((g) => {
        const opt = { color: g.color, weight: 3, dashArray: g.dashed ? "7 6" : undefined, fillOpacity: g.dashed ? 0.05 : 0.18 };
        const tip = <Tooltip sticky>{g.label}</Tooltip>;
        const ev = { click: () => { if (!edit) g.onClick?.(); } };
        const k = `gh${g.id}-${g.color}-${g.dashed ? 1 : 0}`;
        if (g.shape.kind === "circle") return <Circle key={k} center={ll(g.shape.coords as number[])} radius={g.shape.radius ?? 10} pathOptions={opt} eventHandlers={ev}>{tip}</Circle>;
        if (g.shape.kind === "line") return <Polyline key={k} positions={pointsOf(g.shape)} pathOptions={{ ...opt, weight: 5 }} eventHandlers={ev}>{tip}</Polyline>;
        return <Polygon key={k} positions={pointsOf(g.shape)} pathOptions={opt} eventHandlers={ev}>{tip}</Polygon>;
      })}
      {edit && <ZoneEdit key={edit.kind} {...edit} />}
      {track && track.length > 1 && <Polyline positions={track} pathOptions={{ color: "#7b1fa2", weight: 4, opacity: 0.85, interactive: false }} />}
      {live && <LiveLayer {...live} onBox={setVehBox} />}
      {sel && focusKey && <FitShapes zones={[sel]} k={focusKey} padRight={padRight} />}
      {go && <Go {...go} />}
      {focus && <FitShapes zones={focus.zones} k={focus.k} padRight={padRight} />}
    </MapContainer>
    </MapFrame>
  );
}
