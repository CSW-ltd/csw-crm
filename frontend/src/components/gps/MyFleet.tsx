/** «Mening mashinalarim» (5-bosqich, 2026-12-16; wireframe tasdiqlangan): «Yillik hisob» (firmalar bo'yicha yoki tuman jadvali) va «Holat»
 * (signal, grafik) tablari; davlat raqami bosilsa — texnika pasporti kartalari. Tablar yopilmaydi — filtr va sahifa saqlanadi. */
import { useState, type ComponentProps } from "react";
import { Box, Tab, Tabs } from "@mui/material";
import { FleetYear } from "@/components/gps/FleetYear";
import { MyVehicles } from "@/components/gps/MyVehicles";
import { PassportDialog } from "@/components/gps/Passport";
import { VehicleCard } from "@/components/gps/VehicleCard";
import { useI18n } from "@/i18n/I18nContext";

type Props = Omit<ComponentProps<typeof MyVehicles>, "onOpen" | "onEdit"> & {
  /** Texnika pasportini tahrirlash (GPS xodimi); berilmasa — faqat o'qiladi */
  canPassport?: (district: number) => boolean };

export function MyFleet({ canPassport, reload = 0, ...rest }: Props) {
  const { t } = useI18n();
  const [tab, setTab] = useState<"year" | "state">("year");
  const [card, setCard] = useState<{ id: number; year?: number } | null>(null);
  const [edit, setEdit] = useState<number | null>(null);
  const [bump, setBump] = useState(0);
  const canEdit = canPassport ?? (() => false);
  return <Box id="my-fleet">
    {card && <VehicleCard key={card.id} id={card.id} year={card.year} canEdit={canEdit} onMap={rest.onMap} bump={bump} onBack={() => setCard(null)} onEdit={() => setEdit(card.id)} />}
    <Box sx={{ display: card ? "none" : "block" }}>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 1.5 }}>
        <Tab id="mf-year" value="year" label={t("fy_tab")} /><Tab id="mf-state" value="state" label={t("status")} /></Tabs>
      <Box sx={{ display: tab === "year" ? "block" : "none" }}><FleetYear district={rest.district} reload={reload + bump} onOpen={(id, year) => setCard({ id, year })} /></Box>
      {tab === "state" && <MyVehicles {...rest} reload={reload + bump} onOpen={(id) => setCard({ id })} onEdit={setEdit} />}
    </Box>
    {edit != null && <PassportDialog key={edit} id={edit} canEdit={canEdit} onClose={() => setEdit(null)} onSaved={() => setBump((x) => x + 1)} />}
  </Box>;
}
