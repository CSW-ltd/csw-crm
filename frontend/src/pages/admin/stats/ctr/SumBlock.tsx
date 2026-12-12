/** ③ Shartnomalar summasi (QQS bilan): davr dinamikasi (oldingi davr bilan) va tanlangan oy uchun top-10 tumanlar. */
import { useCallback, useEffect, useState } from "react";
import { Box, Stack, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { topicsApi, type StatQuery } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { LineChart } from "@/components/gps/charts";
import { useStatFmt } from "@/components/gps/statFmt";
import { MonthYearPicker, todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { CtrSum } from "@/types";
import { CTR_COLOR, Delta, Section, n } from "./common";

export function SumBlock({ q, live, onDistrict }: { q: StatQuery; live: number; onDistrict: (id: number) => void }) {
  const { t, tErr } = useI18n();
  const fmt = useStatFmt();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [mode, setMode] = useState<"signed" | "process">("signed");
  const [month, setMonth] = useState(todayIso().slice(0, 7));
  const [data, setData] = useState<CtrSum | null>(null);
  useEffect(() => { topicsApi.ctrSum({ ...q, mode, month }).then(setData).catch(fail); }, [q, mode, month, live, fail]);
  const max = Math.max(1, ...(data?.top ?? []).map((x) => x.sum));
  const names = t("st3_months").split(",");

  return <Section num={3} title={t("ctr_sum_title")} sub={t("ctr_sum_sub")} id="ctr-sum"
    right={<ToggleButtonGroup size="small" exclusive value={mode} onChange={(_, v) => v && setMode(v)} id="ctr-sum-mode">
      <ToggleButton value="signed" sx={{ py: 0.25 }}>{t("ctr_sum_signed")}</ToggleButton>
      <ToggleButton value="process" sx={{ py: 0.25 }}>{t("ctr_sum_process")}</ToggleButton></ToggleButtonGroup>}>
    {data && <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", lg: "3fr 2fr" } }}>
      <Box>
        <Stack direction="row" spacing={3} sx={{ mb: 1 }} useFlexGap flexWrap="wrap">
          <Box><Typography variant="caption" color="text.secondary">{t(mode === "signed" ? "ctr_sum_k_signed" : "ctr_sum_k_process")}</Typography>
            <Typography sx={{ fontFamily: "monospace", fontWeight: 800, fontSize: 24 }} data-sum>{fmt(data.sum, "som")} {t("st3_u_som")}</Typography>
            <Delta cur={data.sum} prev={data.prev} label={t("ctr_vs_prev")} /></Box>
          <Box><Typography variant="caption" color="text.secondary">{t("ctr_sum_count")}</Typography>
            <Typography sx={{ fontFamily: "monospace", fontWeight: 700, fontSize: 18 }}>{n(data.count)}</Typography></Box>
          <Box><Typography variant="caption" color="text.secondary">{t("ctr_sum_avg")}</Typography>
            <Typography sx={{ fontFamily: "monospace", fontWeight: 700, fontSize: 18 }}>{fmt(data.avg, "som")}</Typography></Box>
        </Stack>
        <LineChart s={data.series} color={CTR_COLOR} fmt={fmt} unit="som" />
      </Box>
      <Box>
        <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }} useFlexGap flexWrap="wrap">
          <Typography sx={{ fontWeight: 700 }}>{t("ctr_top10")}</Typography>
          <MonthYearPicker value={month} onChange={setMonth} id="ctr-top" />
        </Stack>
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1 }}>
          {t("ctr_top_hint", { m: `${names[Number(data.month.slice(5, 7)) - 1]} ${data.month.slice(0, 4)}` })}</Typography>
        {!data.top.length ? <Typography variant="body2" color="text.secondary">{t("st3_empty")}</Typography>
          : <Box id="ctr-top-list">{data.top.map((x, i) => <Box key={x.district_id} data-district={x.district_id} onClick={() => onDistrict(x.district_id)}
            sx={{ display: "grid", gridTemplateColumns: "140px 1fr 130px", gap: 1, alignItems: "center", mb: 0.75, cursor: "pointer", "&:hover": { opacity: 0.8 } }}>
            <Typography sx={{ fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{i + 1}. {x.name}</Typography>
            <Box sx={{ height: 16, width: `${(100 * x.sum) / max}%`, bgcolor: CTR_COLOR, borderRadius: 0.5 }} />
            <Typography sx={{ fontFamily: "monospace", fontSize: 12, textAlign: "right" }}>{fmt(x.sum, "som")} · {x.count} {t("ctr_pcs")}</Typography>
          </Box>)}</Box>}
      </Box>
    </Box>}
  </Section>;
}
