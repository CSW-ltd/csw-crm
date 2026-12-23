/** Obyekt xaritasi (Leaflet + OSM / sun'iy yo'ldosh): nuqta, radius (doira) yoki poligon geofence.
 * onChange bo'lmasa — faqat ko'rish. `pointOnly` (L, legal) — faqat nuqta: xaritani bosish yoki sudrash, chegara yo'q.
 * `others` (L, GPS navbati) — boshqa kutilayotgan nuqtalar (sariq), bosilsa `onPickOther`.
 * `zones` (2026-12-22) — SmartGPS'dagi mavjud geozonalar (kulrang, band — qizil uzuq chiziq), bosilsa `onPickZone`; tanlangani — `pickedZone`. Chizish Geoman orqali (pm:create → qiymat → qatlam olib tashlanadi, xarita props'dan chiziladi). */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Alert, Button, Stack, TextField, Typography } from "@mui/material";
import UndoIcon from "@mui/icons-material/Undo";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "@geoman-io/leaflet-geoman-free";
import "@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css";
import iconUrl from "leaflet/dist/images/marker-icon.png";
import iconRetinaUrl from "leaflet/dist/images/marker-icon-2x.png";
import shadowUrl from "leaflet/dist/images/marker-shadow.png";
import { Circle, CircleMarker, MapContainer, Marker, Polygon, Tooltip, useMap, useMapEvents } from "react-leaflet";
import { useI18n } from "@/i18n/I18nContext";
import type { Geofence } from "@/types";
import { FloatPanel, MapFrame, MapFrameSync } from "@/components/map/MapFrame";
import { BaseMap } from "@/components/map/BaseMap";
import { insideClip, useClip } from "@/components/map/clip";

// Vite import qilgan URL'lar to'liq — Leaflet o'z yo'lini (CSS'dan aniqlangan) oldiga qo'shmasin (aks holda «…/images//…» buzuq rasm)
L.Icon.Default.imagePath = "";
L.Icon.Default.mergeOptions({ iconUrl, iconRetinaUrl, shadowUrl });

export interface MapValue { lat: number | null; lng: number | null; geofence: Geofence | null }
export interface MapOther { id: number; lat: number; lng: number; label: string }
export interface MapZone { id: number; name: string; lat: number; lng: number; geofence: Geofence; taken?: boolean }
interface Props { value: MapValue; onChange?: (v: MapValue) => void; height?: number; error?: string; pointOnly?: boolean;
  others?: MapOther[]; onPickOther?: (id: number) => void; hint?: string;
  zones?: MapZone[]; onPickZone?: (id: number) => void; pickedZone?: number | null;
  /** hudud (M): shu tumanlar chegarasidan tashqarida xarita yuklanmaydi; undefined — xodimning barcha tumanlari, null — cheklovsiz */
  districts?: number[] | null;
  /** to'liq ekran (2026-12-22): boshqariladigan holat (berilmasa — ichki) va to'liq ekrandagi qo'shimcha panellar */
  full?: boolean; onFull?: (v: boolean) => void; overlay?: ReactNode }

/** pointOnly: xaritani bosish — nuqta shu yerga. */
function ClickPoint({ onPick }: { onPick: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (e) => onPick(+e.latlng.lat.toFixed(6), +e.latlng.lng.toFixed(6)) });
  return null;
}

const UZ: [number, number] = [41.3, 64.5];

function centroid(pts: [number, number][]): [number, number] {
  const n = pts.length || 1;
  return [pts.reduce((s, p) => s + p[0], 0) / n, pts.reduce((s, p) => s + p[1], 0) / n];
}

/** Geoman: chizish rejimlari va natijani qiymatga aylantirish. */
function Draw({ value, onChange, onDrawing }: { value: MapValue; onChange: (v: MapValue) => void; onDrawing: (shape: string | null) => void }) {
  const map = useMap();
  const ref = useRef(value);
  ref.current = value;
  const cb = useRef(onChange);
  cb.current = onChange;
  useEffect(() => {
    map.pm.setGlobalOptions({ snappable: false });
    const onCreate = (e: { shape: string; layer: L.Layer }) => {
      const v = ref.current;
      if (e.shape === "Marker") {
        const p = (e.layer as L.Marker).getLatLng();
        cb.current({ ...v, lat: p.lat, lng: p.lng });
      } else if (e.shape === "Circle") {
        const c = e.layer as L.Circle; const p = c.getLatLng();
        cb.current({ lat: p.lat, lng: p.lng, geofence: { type: "circle", radius: Math.round(c.getRadius()) } });
      } else if (e.shape === "Polygon") {
        const pts = ((e.layer as L.Polygon).getLatLngs()[0] as L.LatLng[]).map((p) => [+p.lat.toFixed(6), +p.lng.toFixed(6)] as [number, number]);
        const c = v.lat != null && v.lng != null ? [v.lat, v.lng] : centroid(pts);
        cb.current({ lat: c[0], lng: c[1], geofence: { type: "polygon", points: pts } });
      }
      map.removeLayer(e.layer);
      map.pm.disableDraw();
    };
    const onStart = (e: { shape: string }) => onDrawing(e.shape);
    const onEnd = () => onDrawing(null);
    map.on("pm:create", onCreate as unknown as L.LeafletEventHandlerFn);
    map.on("pm:drawstart", onStart as unknown as L.LeafletEventHandlerFn);
    map.on("pm:drawend", onEnd);
    return () => {
      map.off("pm:create", onCreate as unknown as L.LeafletEventHandlerFn);
      map.off("pm:drawstart", onStart as unknown as L.LeafletEventHandlerFn);
      map.off("pm:drawend", onEnd);
      map.pm.disableDraw();
    };
  }, [map, onDrawing]);  // onChange — ref orqali: forma qayta chizilganda chizish uzilmasin
  return null;
}

function Fit({ value }: { value: MapValue }) {
  const map = useMap();
  const key = `${value.lat},${value.lng},${JSON.stringify(value.geofence)}`;
  const done = useRef<string | null>(null);
  useEffect(() => {
    if (done.current === key) return;
    done.current = key;
    if (value.geofence?.type === "polygon") map.fitBounds(L.latLngBounds(value.geofence.points), { padding: [30, 30], maxZoom: 18 });
    else if (value.lat != null && value.lng != null) map.setView([value.lat, value.lng], Math.max(map.getZoom(), 16));
  }, [map, key, value]);
  return null;
}

/** Nuqta yo'q bo'lsa — boshqa kutilayotgan nuqtalar ko'rinadigan qilib (bir marta). */
function FitOthers({ others }: { others: MapOther[] }) {
  const map = useMap();
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !others.length) return;
    done.current = true;
    map.fitBounds(L.latLngBounds(others.map((o) => [o.lat, o.lng] as [number, number])), { padding: [40, 40], maxZoom: 15 });
  }, [map, others]);
  return null;
}

/** Nuqta yo'q bo'lsa — SmartGPS geozonalari ko'rinadigan qilib (bir marta). */
function FitZones({ zones }: { zones: MapZone[] }) {
  const map = useMap();
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !zones.length) return;
    done.current = true;
    map.fitBounds(L.latLngBounds(zones.map((z) => [z.lat, z.lng] as [number, number])), { padding: [40, 40], maxZoom: 16 });
  }, [map, zones]);
  return null;
}

export default function MapEditor({ value, onChange, height = 360, error, pointOnly, others, onPickOther, hint, zones, onPickZone, pickedZone, full: fullProp,
  onFull, overlay, districts }: Props) {
  const [ownFull, setOwnFull] = useState(false);
  const full = fullProp ?? ownFull;
  const setFull = onFull ?? setOwnFull;
  const { t } = useI18n();
  const mapRef = useRef<L.Map | null>(null);
  const editable = !!onChange;
  // «Bekor qilish»: har o'zgarishdan oldingi holat stekda; poligon chizilayotganda — oxirgi nuqta olib tashlanadi
  const history = useRef<MapValue[]>([]);
  const [canUndo, setCanUndo] = useState(false);
  const [drawing, setDrawing] = useState<string | null>(null);
  const current = useRef(value);
  current.current = value;
  const change = useCallback((v: MapValue) => {
    history.current.push(current.current);
    if (history.current.length > 50) history.current.shift();
    setCanUndo(true);
    onChange?.(v);
  }, [onChange]);
  const undo = useCallback(() => {
    const draw = (mapRef.current?.pm as unknown as { Draw?: Record<string, { _removeLastVertex?: () => void; _layer?: L.Polyline }> })?.Draw;
    const poly = draw?.Polygon;
    if (drawing === "Polygon" && poly?._layer && (poly._layer.getLatLngs() as L.LatLng[]).length > 0) {
      poly._removeLastVertex?.();
      return;
    }
    if (drawing) { mapRef.current?.pm.disableDraw(); return; }
    const prev = history.current.pop();
    setCanUndo(history.current.length > 0);
    if (prev) onChange?.(prev);
  }, [drawing, onChange]);
  useEffect(() => {
    if (!editable) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.shiftKey) {
        const el = document.activeElement;
        if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) return;  // matn maydonida o'z undo'si
        e.preventDefault(); undo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editable, undo]);
  const center = useMemo<[number, number]>(() => (value.lat != null && value.lng != null ? [value.lat, value.lng] : UZ), []);  // eslint-disable-line react-hooks/exhaustive-deps
  const draw = (shape: "Marker" | "Circle" | "Polygon") => mapRef.current?.pm.enableDraw(shape, { finishOn: shape === "Polygon" ? "dblclick" : undefined });
  const gf = value.geofence;
  const pos = value.lat != null && value.lng != null ? [value.lat, value.lng] as [number, number] : null;
  const clip = useClip(districts);
  const outside = !!clip && value.lat != null && value.lng != null && !insideClip(clip, value.lat, value.lng);
  const content = useMemo(() => {
    const out: [number, number][] = [...(others ?? []), ...(zones ?? [])].map((o) => [o.lat, o.lng]);
    if (value.lat != null && value.lng != null) out.push([value.lat, value.lng]);
    if (value.geofence?.type === "polygon") out.push(...value.geofence.points);
    return out;
  }, [others, zones, value]);
  const tools = editable && <>
        <Button size="small" variant="outlined" startIcon={<UndoIcon />} onClick={undo} disabled={!canUndo && !drawing} id="map-undo"
          title="Ctrl/Cmd+Z">{t("map_undo")}</Button>
        {!pointOnly && <>
          <Button size="small" variant="outlined" onClick={() => draw("Marker")} id="map-point">{t("map_point")}</Button>
          <Button size="small" variant="outlined" onClick={() => draw("Circle")} id="map-circle">{t("map_circle")}</Button>
          <Button size="small" variant="outlined" onClick={() => draw("Polygon")} id="map-polygon">{t("map_polygon")}</Button>
        </>}
        {gf?.type === "circle" && <TextField size="small" type="number" label={t("map_radius_m")} value={gf.radius} sx={{ width: 140 }}
          inputProps={{ min: 10, max: 3000 }} onChange={(e) => change({ ...value, geofence: { type: "circle", radius: Math.max(0, Number(e.target.value) || 0) } })} />}
        {(pos || gf) && <Button size="small" color="error" onClick={() => change({ lat: null, lng: null, geofence: null })} id="map-clear">{t("map_clear")}</Button>}
  </>;
  return (
    <Stack spacing={1} sx={{ gridColumn: "1 / -1" }} id="map-editor">
      {editable && !full && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
        {tools}
        <Typography variant="caption" color="text.secondary">{hint ?? t(pointOnly ? "map_hint_point" : "map_hint")}</Typography>
      </Stack>}
      <MapFrame height={height} full={full} onFull={setFull} sx={error ? { borderColor: "error.main" } : undefined}
        overlay={<>{editable && <FloatPanel storageKey="map-tools" initial={{ x: 420, y: 12 }} id="map-tools">{tools}</FloatPanel>}
          {outside && <Alert severity="warning" data-map-outside sx={{ position: "absolute", top: 72, left: 420, zIndex: 1000, maxWidth: 460 }}>{t("map_outside")}</Alert>}{overlay}</>}>
        <MapContainer center={center} zoom={pos ? 16 : 6} style={{ height: "100%", width: "100%" }} ref={mapRef} scrollWheelZoom>
          <BaseMap districts={districts} content={content} />
          {zones?.filter((z) => z.id !== pickedZone).map((z) => {
            const po = { color: z.taken ? "#d32f2f" : "#555", weight: 1.5, dashArray: z.taken ? "4 4" : undefined, fillOpacity: 0.08 };
            const ev = onPickZone ? { click: () => onPickZone(z.id) } : undefined;
            const tip = <Tooltip sticky>{z.name}</Tooltip>;
            return z.geofence.type === "polygon"
              ? <Polygon key={`z${z.id}`} positions={z.geofence.points} pathOptions={po} eventHandlers={ev}>{tip}</Polygon>
              : <Circle key={`z${z.id}`} center={[z.lat, z.lng]} radius={z.geofence.radius} pathOptions={po} eventHandlers={ev}>{tip}</Circle>;
          })}
          {pos && <Marker position={pos} draggable={editable}
            eventHandlers={editable ? { dragend: (e) => { const p = (e.target as L.Marker).getLatLng(); change({ ...value, lat: p.lat, lng: p.lng }); } } : undefined} />}
          {pos && gf?.type === "circle" && <Circle center={pos} radius={gf.radius} pathOptions={{ color: "#1E6FD9" }} />}
          {gf?.type === "polygon" && <Polygon positions={gf.points} pathOptions={{ color: "#1E6FD9" }} />}
          {others?.map((o) => <CircleMarker key={o.id} center={[o.lat, o.lng]} radius={8}
            pathOptions={{ color: "#fff", weight: 2, fillColor: "#e0a800", fillOpacity: 1 }}
            eventHandlers={onPickOther ? { click: () => onPickOther(o.id) } : undefined}><Tooltip>{o.label}</Tooltip></CircleMarker>)}
          {editable && !pointOnly && <Draw value={value} onChange={change} onDrawing={setDrawing} />}
          {editable && pointOnly && <ClickPoint onPick={(lat, lng) => change({ lat, lng, geofence: null })} />}
          <Fit value={value} />
          {!pos && others && <FitOthers others={others} />}
          {!pos && zones && <FitZones zones={zones} />}
          <MapFrameSync />
        </MapContainer>
      </MapFrame>
      {outside && !full && <Alert severity="warning" data-map-outside>{t("map_outside")}</Alert>}
      {error && <Typography variant="caption" color="error">{error}</Typography>}
    </Stack>
  );
}
