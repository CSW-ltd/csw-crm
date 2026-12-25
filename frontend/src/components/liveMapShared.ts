/** Jonli xarita uchun umumiy qiymatlar — Leaflet'siz (LiveMap lazy bo'lagi asosiy bo'lakka tushmasligi uchun). */
import type { LiveVehicle } from "@/types";

export type VehicleState = "moving" | "stopped" | "offline";
export const STATE_COLOR: Record<VehicleState, string> = { moving: "#2e7d32", stopped: "#ed6c02", offline: "#9e9e9e" };
export const BOUNDARY_COLOR = "#2f6fd6";  // GeozoneMap GZ_COLOR bilan bir xil (X1)
export const STICK_COLOR = "#2e9e5b";

/** offline — nuqta yo'q yoki eskirgan; moving — tezlik 3 km/soat dan yuqori. */
export function vehicleState(v: LiveVehicle, now: number, staleMs: number): VehicleState {
  const p = v.position;
  if (!p || now - Date.parse(p.at) > staleMs) return "offline";
  return (p.speed ?? 0) > 3 ? "moving" : "stopped";
}
