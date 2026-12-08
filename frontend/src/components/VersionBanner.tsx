/** Deploydan keyin ochiq qolgan tab eski frontendda qolmasin (qaror 2026-12-09): har 2 daqiqada va oyna fokusga qaytganda
 * /api/v1/health versiyasi ilova yig'ilgan versiya (VITE_APP_VERSION — CI commit SHA) bilan solishtiriladi; farq bo'lsa — «Yangilash» paneli.
 * Lokal ishlab chiqishda (versiya «dev» yoki yo'q) tekshirilmaydi. */
import { useEffect, useState } from "react";
import { Alert, Button } from "@mui/material";
import { useI18n } from "@/i18n/I18nContext";

const MINE = import.meta.env.VITE_APP_VERSION as string | undefined;

export function VersionBanner() {
  const { t } = useI18n();
  const [stale, setStale] = useState(false);
  useEffect(() => {
    if (!MINE || MINE === "dev") return;
    let alive = true;
    const check = () => fetch("/api/v1/health", { cache: "no-store" }).then((r) => r.json())
      .then((h: { version?: string }) => { if (alive && h.version && h.version !== "dev" && h.version !== MINE) setStale(true); })
      .catch(() => undefined);
    check();
    const id = window.setInterval(check, 120_000);
    const onFocus = () => { if (document.visibilityState === "visible") check(); };
    document.addEventListener("visibilitychange", onFocus);
    window.addEventListener("focus", onFocus);
    return () => { alive = false; window.clearInterval(id); document.removeEventListener("visibilitychange", onFocus); window.removeEventListener("focus", onFocus); };
  }, []);
  if (!stale) return null;
  return <Alert severity="info" id="version-banner" square sx={{ position: "sticky", top: 0, zIndex: 1300, alignItems: "center" }}
    action={<Button color="inherit" variant="outlined" size="small" onClick={() => window.location.reload()}>{t("ver_reload")}</Button>}>
    {t("ver_new")}
  </Alert>;
}
