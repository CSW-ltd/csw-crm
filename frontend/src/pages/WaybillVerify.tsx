import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { Alert, Box, Chip, CircularProgress, Paper, Stack, Typography } from "@mui/material";
import { gpsApi } from "@/api/endpoints";
import { errorCode } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import type { WaybillCheck } from "@/types";

/** W: yo'l varaqasi QR tekshiruvi — kirishsiz; faqat raqam, sana, mashina, tuman va holat (haydovchi ismi yo'q). */
export default function WaybillVerify() {
  const { token = "" } = useParams();
  const { t } = useI18n();
  const [w, setW] = useState<WaybillCheck | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { gpsApi.verifyWaybill(token).then(setW).catch((e) => setErr(errorCode(e))); }, [token]);
  const dmy = (iso: string) => iso.split("-").reverse().join(".");
  return <Box sx={{ minHeight: "100vh", display: "grid", placeItems: "center", p: 2, bgcolor: "background.default" }}>
    <Paper variant="outlined" sx={{ p: 3, width: "100%", maxWidth: 420 }} id="wb-verify">
      <Typography variant="h6" sx={{ mb: 2 }}>{t("wbv_title")}</Typography>
      {err ? <Alert severity="error">{t("wbv_not_found")}</Alert> : !w ? <CircularProgress size={24} /> : <Stack spacing={1}>
        <Chip color={w.status === "active" ? "success" : "error"} sx={{ alignSelf: "flex-start", fontWeight: 700 }} data-status={w.status}
          label={w.status === "active" ? t("wbv_active") : t("wbv_annulled", { at: (w.annulled_at ?? "").replace("T", " ") })} />
        <Typography>№ <b>{w.number}</b> ({w.year})</Typography>
        <Typography>{t("wbv_day")}: <b>{dmy(w.day)}</b></Typography>
        <Typography>{t("wbv_plate")}: <b>{w.plate}</b></Typography>
        <Typography>{t("wbv_district")}: <b>{w.district}</b>{w.region ? `, ${w.region}` : ""}</Typography>
      </Stack>}
    </Paper>
  </Box>;
}
