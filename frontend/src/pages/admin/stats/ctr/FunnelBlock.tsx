/** ④ Jarayon voronkasi va bosqich muddatlari: davrda yaratilganlar qaysi bosqichgacha yetdi; o'rtacha / eng uzoq, kutayotgan, chegaradan oshgan. */
import { useCallback, useEffect, useState } from "react";
import { Box, Typography } from "@mui/material";
import { topicsApi, type StatQuery } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useStatFmt } from "@/components/gps/statFmt";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { CtrFunnel } from "@/types";
import { Section, n } from "./common";

const F_COLOR: Record<string, string> = { created: "#607d8b", review: "#0288d1", review_ok: "#3949ab", sent: "#8e24aa", signed: "#f9a825", approved: "#2e9b58" };

export function FunnelBlock({ q, live }: { q: StatQuery; live: number }) {
  const { t, tErr } = useI18n();
  const fmt = useStatFmt();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [data, setData] = useState<CtrFunnel | null>(null);
  useEffect(() => { topicsApi.ctrFunnel(q).then(setData).catch(fail); }, [q, live, fail]);
  const top = Math.max(1, data?.funnel[0]?.value ?? 1);
  const late = (v: number | null) => v == null ? "—" : v ? <Box component="span" sx={{ color: "error.main", fontWeight: 700 }}>{v}</Box> : "0";

  return <Section num={4} title={t("ctr_f_title")} sub={t("ctr_f_sub")} id="ctr-funnel">
    {data && <Box sx={{ display: "grid", gap: 3, gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" } }}>
      <Box id="ctr-funnel-bars">
        {data.funnel.map((f, i) => <Box key={f.key} data-stage={f.key} sx={{ display: "grid", gridTemplateColumns: "170px 1fr 56px", gap: 1.25, alignItems: "center", mb: 1 }}>
          <Typography sx={{ fontSize: 13 }}>{t(`ctr_f_${f.key}` as MessageKey)}</Typography>
          <Box sx={{ height: 26, width: `${Math.max(2, (100 * f.value) / top)}%`, bgcolor: F_COLOR[f.key], borderRadius: 0.5, color: "#fff", display: "flex",
            alignItems: "center", pl: 1, fontFamily: "monospace", fontWeight: 700, fontSize: 12 }}>{n(f.value)}</Box>
          <Typography sx={{ fontFamily: "monospace", fontSize: 12, color: "text.secondary", textAlign: "right" }}>
            {i && data.funnel[i - 1].value ? `${Math.round((100 * f.value) / data.funnel[i - 1].value)}%` : ""}</Typography>
        </Box>)}
        <Box sx={{ display: "grid", gridTemplateColumns: "170px 1fr 56px", gap: 1.25, alignItems: "center" }}>
          <Typography sx={{ fontSize: 13, color: "error.main" }}>{t("ctr_f_returned")}</Typography>
          <Box sx={{ height: 26, width: `${Math.max(2, (100 * data.returned) / top)}%`, bgcolor: "error.main", borderRadius: 0.5, color: "#fff", display: "flex",
            alignItems: "center", pl: 1, fontFamily: "monospace", fontWeight: 700, fontSize: 12 }}>{n(data.returned)}</Box>
          <Typography sx={{ fontFamily: "monospace", fontSize: 12, color: "text.secondary", textAlign: "right" }}>
            {top ? `${((100 * data.returned) / top).toFixed(1)}%` : ""}</Typography>
        </Box>
      </Box>
      <Box>
        <XTable id="ctr-stages"><thead><tr><XTh>{t("ctr_f_stage")}</XTh><XTh num>{t("ctr_f_avg")}</XTh><XTh num>{t("ctr_f_max")}</XTh>
          <XTh num>{t("ctr_f_waiting")}</XTh><XTh num>{t("ctr_f_late")}</XTh></tr></thead>
          <tbody>
            {data.stages.map((s) => <tr key={s.key} data-stage={s.key}>
              <XTd>{t(`ctr_${s.key}` as MessageKey)}{s.limit ? <Typography component="span" variant="caption" color="text.secondary"> · ≤ {s.limit} {t("st3_u_day")}</Typography> : null}</XTd>
              <XTd num>{fmt(s.avg, "day")}</XTd><XTd num>{fmt(s.max, "day")}</XTd><XTd num>{n(s.waiting)}</XTd><XTd num>{late(s.late)}</XTd>
            </tr>)}
            <tr className="xt-total"><XTd>{t("ctr_f_total")}</XTd><XTd num>{fmt(data.total.avg, "day")}</XTd><XTd num>{fmt(data.total.max, "day")}</XTd>
              <XTd num>{n(data.total.waiting)}</XTd><XTd num>{late(data.total.late)}</XTd></tr>
          </tbody></XTable>
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.75 }}>{t("ctr_f_hint")}</Typography>
      </Box>
    </Box>}
  </Section>;
}
