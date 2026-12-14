import axios, { AxiosError, type InternalAxiosRequestConfig } from "axios";
import type { ApiErrorBody } from "@/types";
import { getTokens, isTabMode, saveTokens } from "@/lib/session";
import { bodyLimitMb, opKey } from "@/api/ops";

export const api = axios.create({
  baseURL: "/api/v1",
  withCredentials: true,
  // Backend CSRF himoyasi shu sarlavhani talab qiladi
  headers: { "X-Requested-With": "csw" },
  timeout: 60_000,
});

// Tab rejimi: har so'rovga shu tabning tokeni
api.interceptors.request.use((cfg) => {
  if (isTabMode()) {
    cfg.headers.set("X-Session-Mode", "tab");
    const tk = getTokens();
    if (tk && !cfg.url?.startsWith("/auth/login") && !cfg.url?.startsWith("/auth/refresh")) cfg.headers.set("Authorization", `Bearer ${tk.access_token}`);
  }
  return cfg;
});

let refreshing: Promise<void> | null = null;

// Access token muddati tugasa (15 daqiqa) — bir marta refresh qilib, so'rovni qaytaramiz
api.interceptors.response.use(undefined, async (error: AxiosError<ApiErrorBody>) => {
  const cfg = error.config as (InternalAxiosRequestConfig & { _retried?: boolean }) | undefined;
  const isAuthCall = cfg?.url?.startsWith("/auth/");
  if (error.response?.status === 401 && cfg && !cfg._retried && !isAuthCall) {
    cfg._retried = true;
    refreshing ??= api.post("/auth/refresh", isTabMode() ? { refresh_token: getTokens()?.refresh_token } : undefined)
      .then((r) => saveTokens(r.data)).finally(() => (refreshing = null));
    try {
      await refreshing;
      return api(cfg);
    } catch {
      window.dispatchEvent(new Event("csw:logout"));
    }
  }
  return Promise.reject(error);
});

/** Baza cheklovi xatolari (middleware.db_error): errorMessage maydon nomini qaytaradi. */
export const DB_CODES = new Set(["duplicate", "in_use", "reference_missing", "value_required", "value_too_long", "value_out_of_range", "value_invalid"]);

/** E2: kutilmagan xato turlari — xabar «{op}: sabab» ko'rinishida (amal nomi so'rov yo'lidan), «administratorga yuboring» emas. */
export const OP_CODES = new Set(["server_bug", "db_busy", "db_unavailable", "storage_unavailable", "file_unreadable", "external_unavailable",
  "body_too_large", "server_restarting", "gateway_timeout", "timeout_client", "http_status"]);
/** errorMessage → tErr: OP_CODES uchun bir nechta qiymat bitta satrda (ajratgich — \u0001). */
export const ERR_SEP = "\u0001";

/** Backend xatosidan barqaror kodni oladi (tarjima uchun). JSON javobsiz holatlar (nginx, tarmoq) ham aniq kod oladi. */
export function errorCode(e: unknown): string {
  const ax = e as AxiosError<ApiErrorBody>;
  if (!ax.response) {
    if (ax.code === "ECONNABORTED" || ax.code === "ETIMEDOUT") return "timeout_client";
    if (typeof navigator !== "undefined" && navigator.onLine === false) return "offline";
    return ax.isAxiosError ? "network" : "unknown";
  }
  const code = ax.response.data?.error?.code;
  if (code) return code;
  const st = ax.response.status;
  return st === 413 ? "body_too_large" : st === 502 || st === 503 ? "server_restarting" : st === 504 ? "gateway_timeout"
    : st === 422 ? "value_invalid" : "http_status";
}

/** Xato tafsilotlari (masalan wrong_portal → {home: "legal.csw.uz"}). */
export function errorDetails(e: unknown): Record<string, unknown> | undefined {
  return (e as AxiosError<ApiErrorBody>).response?.data?.error?.details;
}

export function errorMessage(e: unknown): string | undefined {
  const ax = e as AxiosError<ApiErrorBody>;
  const err = ax.response?.data?.error;
  const code = errorCode(e);
  if (OP_CODES.has(code)) {
    // amal kaliti, son (MB / soniya / HTTP holat), texnik tafsilot (faqat admin / rol rahbariga keladi)
    const cfg = ax.config;
    const num = code === "body_too_large" ? bodyLimitMb(cfg?.url) : code === "timeout_client" ? Math.round((cfg?.timeout ?? 60_000) / 1000)
      : ax.response?.status ?? "";
    const tech = err?.details?.tech as { type?: string; text?: string; where?: string } | undefined;
    const rid = err?.details?.rid;
    const techS = tech ? `${tech.type}: ${tech.text ?? ""} (${tech.where ?? ""}) · rid ${rid ?? "—"}` : "";
    return [opKey(cfg?.url, cfg?.method), String(num), techS].join(ERR_SEP);
  }
  // E1/E2: baza cheklovi va tekshiruv — tErr uchun maydon nomi (duplicate / value_* → «… : STIR»)
  if (err?.code && DB_CODES.has(err.code)) return String(err.details?.field ?? "");
  return err?.message;
}
