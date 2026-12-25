/** «Mening mashinalarim» (5-bosqich, 2026-12-16; wireframe tasdiqlangan): «Yillik hisob» (firmalar bo'yicha yoki tuman jadvali) va «Holat»
 * (signal, grafik) tablari, GPS rol rahbari / admin'da «To'xtab qolgan» (2026-12-25) — tepada qizil kartochka bilan; davlat raqami bosilsa — texnika pasporti kartalari. Tablar yopilmaydi — filtr va sahifa saqlanadi. */
import { useCallback, useEffect, useMemo, useState, type ComponentProps } from "react";
import { Box, Button, Chip, Paper, Stack, Tab, Tabs, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import IdleIcon from "@mui/icons-material/CarCrash";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { IdleVehicles, idleGroups, type IdleViewKey } from "@/components/gps/IdleVehicles";
import { FleetYear } from "@/components/gps/FleetYear";
import { MyVehicles } from "@/components/gps/MyVehicles";
import { PassportDialog } from "@/components/gps/Passport";
import { VehicleCard } from "@/components/gps/VehicleCard";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { useAppSelector } from "@/store";
import type { IdleList } from "@/types";

type Props = Omit<ComponentProps<typeof MyVehicles>, "onOpen" | "onEdit"> & {
  /** Texnika pasportini tahrirlash (GPS xodimi); berilmasa — faqat o'qiladi */
  canPassport?: (district: number) => boolean;
  /** to'xtab qolgan texnika soni o'zgardi (menyudagi belgi) */
  onIdle?: (n: number) => void };

export function MyFleet({ canPassport, onIdle, reload = 0, ...rest }: Props) {
  const { t, tErr } = useI18n();
  const user = useAppSelector((s) => s.auth.user);
  const canIdle = user?.role === "admin" || (user?.role === "gps" && !!user.is_head);  // server ham faqat ularga beradi (idle_view._head)
  const [tab, setTab] = useState<"year" | "state" | "idle">("year");
  const [idle, setIdle] = useState<IdleList | null>(null);
  const [view, setView] = useState<IdleViewKey>("off");
  const [adding, setAdding] = useState(false);
  const { district } = rest;
  const loadIdle = useCallback(async () => {
    if (!canIdle) return;
    try { const d = await gpsApi.idleList(district); setIdle(d); onIdle?.(idleGroups(d).off.length); }
    catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canIdle, district, tErr]);
  const by = useMemo(() => idleGroups(idle), [idle]);
  const openIdle = (v: IdleViewKey) => { setView(v); setTab("idle"); };
  const [card, setCard] = useState<{ id: number; year?: number } | null>(null);
  const [edit, setEdit] = useState<number | null>(null);
  const [bump, setBump] = useState(0);
  useEffect(() => { loadIdle(); }, [loadIdle, reload, bump]);
  const canEdit = canPassport ?? (() => false);
  return <Box id="my-fleet">
    {card && <VehicleCard key={card.id} id={card.id} year={card.year} canEdit={canEdit} onMap={rest.onMap} bump={bump} onBack={() => setCard(null)} onEdit={() => setEdit(card.id)} />}
    <Box sx={{ display: card ? "none" : "block" }}>
      {canIdle && tab !== "idle" && by.off.length > 0 && <Paper variant="outlined" id="mf-idle-card" sx={{ p: 2, mb: 2, borderColor: "error.main", bgcolor: "rgba(211,47,47,.06)" }}>
        <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} alignItems={{ md: "center" }}>
          <IdleIcon color="error" sx={{ fontSize: 36 }} />
          <Box sx={{ flex: 1 }}>
            <Typography variant="h6" color="error.main" sx={{ lineHeight: 1.3 }}>{t("iv_card", { n: by.off.length })}</Typography>
            <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" sx={{ mt: 0.5 }}>
              {(["signal", "unknown", "nogps"] as const).filter((k) => by[k].length).map((k) => <Chip key={k} size="small" variant="outlined" clickable data-idle-view={k}
                onClick={() => openIdle(k)} label={`${t(`iv_${k}` as MessageKey)} · ${by[k].length}`} />)}
            </Stack>
          </Box>
          <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
            <Button variant="contained" color="error" disableElevation id="mf-idle-open" onClick={() => openIdle("off")}>{t("iv_open")}</Button>
            <Button variant="outlined" color="error" startIcon={<AddIcon />} id="mf-idle-add" onClick={() => { openIdle("off"); setAdding(true); }}>{t("iv_add")}</Button>
          </Stack>
        </Stack>
      </Paper>}
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 1.5 }}>
        <Tab id="mf-year" value="year" label={t("fy_tab")} /><Tab id="mf-state" value="state" label={t("status")} />
        {canIdle && <Tab id="mf-idle" value="idle" label={<Stack direction="row" spacing={0.75} alignItems="center"><span>{t("iv_tab")}</span>
          {by.off.length > 0 && <Chip size="small" color="error" label={by.off.length} sx={{ height: 20, cursor: "inherit" }} />}</Stack>} />}</Tabs>
      <Box sx={{ display: tab === "year" ? "block" : "none" }}><FleetYear district={rest.district} reload={reload + bump} onOpen={(id, year) => setCard({ id, year })} /></Box>
      {tab === "state" && <MyVehicles {...rest} reload={reload + bump} onOpen={(id) => setCard({ id })} onEdit={setEdit} />}
      {tab === "idle" && <IdleVehicles district={district} d={idle} load={loadIdle} view={view} setView={setView} adding={adding} onAdding={setAdding} />}
    </Box>
    {edit != null && <PassportDialog key={edit} id={edit} canEdit={canEdit} onClose={() => setEdit(null)} onSaved={() => setBump((x) => x + 1)} />}
  </Box>;
}
