/** Barcha xaritalarning asosi (M, 2026-12-23): xarita / sun'iy yo'ldosh qatlami, hudud chegarasi va surish / kichraytirish chegarasi.
 * MapContainer ichida BIRINCHI turadi (Fit'lardan oldin). Chegara — tuman chizmasi yoki (yo'q bo'lsa) mahallalari; birorta
 * tumanda ham bo'lmasa — oddiy to'liq xarita. Bir nechta tumanda har birining nomi yoziladi.
 * `content` — xaritadagi narsalar nuqtalari: hududdan tashqaridagi iz / belgi bo'sh fonda ko'rinadi, unga surib borish mumkin. */
import { useEffect, useMemo, useRef } from "react";
import L from "leaflet";
import { useMap } from "react-leaflet";
import { useI18n } from "@/i18n/I18nContext";
import { tileLayer, useClip } from "./clip";

const OSM = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const SAT = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";

export function BaseMap({ districts, content }: { districts: number[] | null | undefined; content?: [number, number][] }) {
  const map = useMap();
  const { t } = useI18n();
  const clip = useClip(districts);
  const sat = useRef(false);
  const box = useMemo(() => {  // [janub, g'arb, shimol, sharq] — har daqiqada emas, faqat sezilarli o'zgarganda yangilanadi
    if (!content?.length) return "";
    let s = 90, w = 180, n = -90, e = -180;
    for (const [la, ln] of content) { if (la < s) s = la; if (la > n) n = la; if (ln < w) w = ln; if (ln > e) e = ln; }
    return [Math.floor(s * 100) / 100, Math.floor(w * 100) / 100, Math.ceil(n * 100) / 100, Math.ceil(e * 100) / 100].join(",");
  }, [content]);

  useEffect(() => {  // surish / kichraytirish chegarasi: hudud + mazmun
    if (!clip) return;
    const b = L.latLngBounds(clip.bounds.getSouthWest(), clip.bounds.getNorthEast());
    if (box) { const [s, w, n, e] = box.split(",").map(Number); b.extend([s, w]).extend([n, e]); }
    const lim = b.pad(0.15);
    const apply = () => {
      if (!map.getSize().x) return;
      map.setMinZoom(0);
      const z = Math.min(map.getBoundsZoom(lim), 18);
      if (map.getZoom() < z) map.fitBounds(clip.bounds, { animate: false });
      map.setMinZoom(z);
    };
    map.options.maxBoundsViscosity = 1;
    apply();
    map.setMaxBounds(lim);
    map.on("resize", apply);
    return () => { map.off("resize", apply); map.setMinZoom(0); map.setMaxBounds(undefined as unknown as L.LatLngBoundsExpression); };
  }, [map, clip, box]);

  useEffect(() => {
    if (clip === undefined) return;  // chegara hali yuklanmoqda — ortiqcha bo'laklar so'ralmasin
    const osm = tileLayer(OSM, { maxZoom: 19, attribution: "&copy; OpenStreetMap" }, clip);
    const esri = tileLayer(SAT, { maxZoom: 19, attribution: "&copy; Esri" }, clip);
    (sat.current ? esri : osm).addTo(map);
    const ctl = L.control.layers({ [t("map_layer_map")]: osm, [t("map_layer_sat")]: esri }, undefined, { position: "topright" }).addTo(map);
    const onBase = (e: L.LayersControlEvent) => { sat.current = e.layer === esri; };
    map.on("baselayerchange", onBase);
    const extra = L.layerGroup().addTo(map);
    for (const a of clip?.areas ?? []) {
      const own = a.source === "shape";  // mahallalardan olingan hudud — ingichka chiziqlar
      L.polygon(a.rings.map((r) => [r]), { color: "#1f5135", weight: own ? 2 : 1, opacity: own ? 0.8 : 0.45, dashArray: "8 5", fill: false, interactive: false, pmIgnore: true }).addTo(extra);
      if (clip!.areas.length > 1 && a.name) {
        const b = L.latLngBounds(a.rings.flat());
        L.tooltip({ permanent: true, direction: "top", interactive: false, className: "csw-area-name" }).setLatLng([b.getNorth(), b.getCenter().lng]).setContent(L.Util.template("{n}", { n: a.name.replace(/[<>&]/g, "") })).addTo(extra);
      }
    }
    const note = clip?.missing.length ? new L.Control({ position: "bottomleft" }) : null;
    if (note) {
      note.onAdd = () => {
        const d = L.DomUtil.create("div");
        d.dataset.mapMissing = String(clip!.missing.length);
        d.style.cssText = "background:rgba(255,255,255,.9);padding:4px 8px;border-radius:6px;font-size:12px;max-width:320px";
        const m = clip!.missing;
        d.textContent = t("map_missing", { list: m.slice(0, 3).join(", ") + (m.length > 3 ? ` +${m.length - 3}` : "") });
        return d;
      };
      note.addTo(map);
    }
    const el = map.getContainer(), bg = el.style.background;
    if (clip) el.style.background = "#f3f4f2";
    el.dataset.mapClip = clip ? "on" : "off";
    return () => { map.off("baselayerchange", onBase); ctl.remove(); osm.remove(); esri.remove(); extra.remove(); note?.remove(); el.style.background = bg; };
  }, [map, clip, t]);
  return null;
}
