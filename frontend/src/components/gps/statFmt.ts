/** Statistika qiymatlarini birlik bo'yicha formatlash — admin Statistika va GPS «kitob» (W1) uchun yagona. */
import { useCallback } from "react";
import { useI18n } from "@/i18n/I18nContext";
import type { StatUnit } from "@/types";

export type Fmt = (v: number | null | undefined, unit: StatUnit | "h") => string;

export function useStatFmt(): Fmt {
  const { t } = useI18n();
  return useCallback((v, unit) => {
    if (v == null) return "—";
    if (unit === "pct") return `${v}%`;
    if (unit === "day") return `${v} ${t("st3_u_day")}`;
    if (unit === "h") return String(v);
    if (unit === "dur") { const m = Math.round(v / 60); return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`; }
    if (unit === "n1" || unit === "km" || unit === "l") return (Math.round(v * 10) / 10).toLocaleString("ru-RU");
    if (unit === "som") {
      const a = Math.abs(v);
      return a >= 1e9 ? `${(v / 1e9).toFixed(2)} ${t("st3_u_mlrd")}` : a >= 1e6 ? `${(v / 1e6).toFixed(1)} ${t("st3_u_mln")}` : Math.round(v).toLocaleString("ru-RU");
    }
    return Math.round(v).toLocaleString("ru-RU");
  }, [t]);
}
