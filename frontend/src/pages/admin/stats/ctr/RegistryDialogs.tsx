/** Shartnoma ↔ reestr (qaror 2026-12-15): qatordagi holat chipi, shartnoma bo'yicha solishtirma jadval, hudud / xodim bo'yicha yig'ma. */
import { useEffect, useState } from "react";
import { Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Link, Typography } from "@mui/material";
import { Link as RouterLink } from "react-router-dom";
import { topicsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { CtrEnteredRow, CtrRegistry, RegState } from "@/types";
import { n } from "./common";

const COLOR: Record<RegState, "success" | "warning" | "default"> = { match: "success", diff: "warning", none: "default" };

export function RegChip({ state, onClick }: { state: RegState; onClick?: () => void }) {
  const { t } = useI18n();
  return <Chip size="small" variant="outlined" color={COLOR[state]} label={t(`reg_${state}` as MessageKey)} data-reg={state} onClick={onClick} />;
}

export function RegistryDialog({ id, onClose }: { id: number; onClose: () => void }) {
  const { t, tErr } = useI18n();
  const [d, setD] = useState<CtrRegistry | null>(null);
  useEffect(() => { topicsApi.ctrRegistry(id).then(setD).catch((e) => { toast(tErr(errorCode(e), errorMessage(e)), "error"); onClose(); }); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const val = (k: string, v: string | null) => (v == null ? "—" : k === "status" ? t(v === "active" ? "reg_st_active" : "reg_st_idle") : v);
  return <Dialog open onClose={onClose} maxWidth="md" fullWidth id="ctr-reg-dialog">
    <DialogTitle sx={{ display: "flex", gap: 1.5, alignItems: "center" }}>{t("reg_cmp_title", { n: d?.number || `#${id}` })}{d && <RegChip state={d.state} />}</DialogTitle>
    <DialogContent>
      {!d ? <CircularProgress size={24} /> : <>
        {d.state === "none" && <Typography color="text.secondary" sx={{ mb: 1 }}>{t("reg_none_hint")}</Typography>}
        <XTable id="ctr-reg-table"><thead><tr><XTh w={150}>{t("reg_field")}</XTh><XTh>{t("reg_in_contract")}</XTh><XTh>{t("reg_in_registry")}</XTh><XTh w={90}>{t("reg_result")}</XTh></tr></thead>
          <tbody>{d.fields.map((f) => <tr key={f.key} data-field={f.key} data-diff={f.diff || undefined}>
            <XTd sx={{ fontWeight: 600 }}>{t(`rcm_f_${f.key}` as MessageKey)}</XTd>
            <XTd>{val(f.key, f.contract)}</XTd>
            <XTd sx={f.diff ? { color: f.main ? "error.main" : "warning.dark", fontWeight: 600 } : undefined}>{val(f.key, f.registry)}</XTd>
            <XTd>{f.contract == null || f.registry == null ? "—" : f.diff ? <Box component="span" sx={{ color: f.main ? "error.main" : "warning.dark", fontWeight: 600 }}>{t("reg_differs")}</Box>
              : <Box component="span" sx={{ color: "success.main" }}>✓</Box>}</XTd></tr>)}</tbody></XTable>
        <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1 }}>{t("reg_cmp_hint")}</Typography>
      </>}
    </DialogContent>
    <DialogActions>{d && <Link component={RouterLink} to={`/admin/korxona/${d.customer_id}`} sx={{ mr: "auto", ml: 1 }}>{t("reg_open_company")}</Link>}<Button onClick={onClose}>{t("close")}</Button></DialogActions>
  </Dialog>;
}

export function RegistrySummary({ row, onClose }: { row: Pick<CtrEnteredRow, "name" | "n" | "registry" | "reg_match" | "reg_diff" | "reg_none">; onClose: () => void }) {
  const { t } = useI18n();
  const pct = (v: number) => (row.n ? `${((100 * v) / row.n).toFixed(1)}%` : "—");
  return <Dialog open onClose={onClose} maxWidth="sm" fullWidth id="ctr-reg-summary">
    <DialogTitle>{t("reg_sum_title", { name: row.name })}</DialogTitle>
    <DialogContent>
      <XTable><thead><tr><XTh>{t("reg_result")}</XTh><XTh num>{t("ctr_e_n")}</XTh><XTh num>%</XTh></tr></thead>
        <tbody>
          {(["match", "diff", "none"] as const).map((k) => <tr key={k}><XTd><RegChip state={k} /></XTd><XTd num>{n(row[`reg_${k}`])}</XTd><XTd num>{pct(row[`reg_${k}`])}</XTd></tr>)}
          <tr className="xt-total"><XTd>{t("reg_sum_entered")}</XTd><XTd num>{n(row.n)}</XTd><XTd /></tr>
          {row.registry != null && <tr><XTd sx={{ fontWeight: 600 }}>{t("reg_sum_registry")}</XTd><XTd num sx={{ fontWeight: 600 }}>{n(row.registry)}</XTd><XTd /></tr>}
        </tbody></XTable>
      <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1 }}>{t("reg_sum_hint")}</Typography>
    </DialogContent>
    <DialogActions><Button onClick={onClose}>{t("close")}</Button></DialogActions>
  </Dialog>;
}
