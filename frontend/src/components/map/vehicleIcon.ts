/** Mashina belgisi (Leaflet): holat rangida doira, yo'nalish strelkasi. Jonli xarita va Geozonalar uchun umumiy. */
import L from "leaflet";
import { STATE_COLOR, type VehicleState } from "@/components/liveMapShared";

export function vehicleIcon(state: VehicleState, course: number | null, selected: boolean): L.DivIcon {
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
