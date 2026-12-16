/** Ogohlantirishlar — hudud manageri oynasi (qaror 2026-12-16): o'z tumanlari, kun bo'yicha; «Ko'rdim» izoh bilan.
 * `useOpenAlerts` — bugungi ochiq va ko'rilmaganlar soni (menyu belgisi), socket `gps:alerts` bilan yangilanadi. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Chip, CircularProgress, MenuItem, Stack, TextField } from "@mui/material";
import VolumeOffIcon from "@mui/icons-material/VolumeOff";
import VolumeUpIcon from "@mui/icons-material/VolumeUp";
import { gpsApi } from "@/api/endpoints";
import { beep } from "@/components/Stage";
import { usePersisted } from "@/hooks/usePersisted";
import { useI18n } from "@/i18n/I18nContext";
import { getSocket } from "@/lib/socket";
import { AlertsTab, todayLocal } from "@/pages/gps/AlertsTab";

type D = { id: number; name: string };

/** `ids` — kuzatiladigan tumanlar (bo'sh — so'rov yo'q); `onMore` — ochiqlar soni oshganda. */
export function useOpenAlerts(ids: number[], onMore?: () => void): number {
  const [open, setOpen] = useState(0);
  const prev = useRef<number | null>(null);
  const more = useRef(onMore);
  more.current = onMore;
  const key = ids.join(",");
  useEffect(() => {
    prev.current = null;
    if (!key) { setOpen(0); return; }
    let on = true;
    const list = key.split(",").map(Number);
    const load = () => Promise.all(list.map((id) => gpsApi.alerts(todayLocal(), id))).then((rs) => {
      if (!on) return;
      const n = rs.reduce((a, r) => a + r.open, 0);
      if (prev.current != null && n > prev.current) more.current?.();
      prev.current = n;
      setOpen(n);
    }).catch(() => undefined);
    load();
    const s = getSocket();
    const ev = (e: { district_id: number }) => { if (list.includes(e.district_id)) load(); };
    s.on("gps:alerts", ev);
    const poll = window.setInterval(load, 60_000);
    return () => { on = false; s.off("gps:alerts", ev); window.clearInterval(poll); };
  }, [key]);
  return open;
}

const SOUND = "gps.alerts.sound";

/** Manager menyusi uchun: doirasidagi tumanlar bo'yicha ochiqlar soni va (yoqilgan bo'lsa) ovoz. */
export function useManagerAlerts(enabled: boolean): number {
  const [ids, setIds] = useState<number[]>([]);
  useEffect(() => { if (enabled) gpsApi.districts().then((ds) => setIds(ds.map((d) => d.id))).catch(() => undefined); }, [enabled]);
  const ring = useCallback(() => {
    try { if (JSON.parse(sessionStorage.getItem(`csw:ui:${SOUND}`) ?? "false")) beep("red"); } catch { /* xotira yopiq */ }
  }, []);
  return useOpenAlerts(enabled ? ids : [], ring);
}

export function AlertsBoard({ onGo }: { onGo: (target: "mahalla" | "vehicle") => void }) {
  const { t } = useI18n();
  const [districts, setDistricts] = useState<D[] | null>(null);
  const [sel, setSel] = usePersisted<number | "all">("gps.alerts.district", "all");
  const [sound, setSound] = usePersisted<boolean>(SOUND, false);
  useEffect(() => { gpsApi.districts().then(setDistricts).catch(() => setDistricts([])); }, []);
  if (!districts) return <CircularProgress size={24} />;
  if (!districts.length) return <Alert severity="info">{t("al_no_district")}</Alert>;
  const many = districts.length > 1;
  const shown = many && sel !== "all" && districts.some((d) => d.id === sel) ? districts.filter((d) => d.id === sel) : districts;
  return <Stack spacing={2} id="manager-alerts" sx={{ maxWidth: 1100 }}>
    <Stack direction="row" spacing={1} alignItems="center" justifyContent="flex-end" useFlexGap flexWrap="wrap">
      {many && <TextField select size="small" id="alerts-district" label={t("gps_district")} value={String(shown.length === 1 ? shown[0].id : "all")}
        onChange={(e) => setSel(e.target.value === "all" ? "all" : Number(e.target.value))} sx={{ minWidth: 220, mr: "auto" }}>
        <MenuItem value="all">{t("gps_all_districts", { n: districts.length })}</MenuItem>
        {districts.map((d) => <MenuItem key={d.id} value={String(d.id)}>{d.name}</MenuItem>)}
      </TextField>}
      <Chip id="alert-sound" clickable onClick={() => { setSound(!sound); if (!sound) beep("red"); }} variant={sound ? "filled" : "outlined"}
        color={sound ? "primary" : "default"} icon={sound ? <VolumeUpIcon /> : <VolumeOffIcon />} label={t(sound ? "al_sound_on" : "al_sound_off")} />
    </Stack>
    {shown.map((d) => <AlertsTab key={d.id} district={d.id} title={many ? d.name : undefined} canAck onGo={onGo} />)}
  </Stack>;
}
