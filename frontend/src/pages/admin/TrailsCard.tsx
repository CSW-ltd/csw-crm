/** Admin › GPS geozonalar › «Treklar» (G2): to'liq iz yig'iladigan tumanlar va SmartGPS'ga tushayotgan yuklama. */
import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Checkbox, Paper, Typography } from "@mui/material";
import { dispatchApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { formatDateTime } from "@/lib/format";
import type { TrailStatus } from "@/types";

const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
export function TrailsCard() {
  const { t, tErr } = useI18n();
  const [d, setD] = useState<TrailStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  useEffect(() => {
    dispatchApi.trails().then(setD).catch(fail);
    const h = setInterval(() => dispatchApi.trails().then(setD).catch(() => undefined), 30_000);
    return () => clearInterval(h);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const l = useList(d?.rows, { cols: { district: (r) => r.district, ok: (r) => r.ok, empty: (r) => r.empty, error: (r) => r.error, bytes: (r) => r.bytes }, text: (r) => [r.district] });
  if (!d) return null;
  const toggle = async (id: number, on: boolean) => {
    const cur = d.rows.filter((r) => r.on).map((r) => r.district_id);
    setBusy(true);
    try { setD(await dispatchApi.saveTrails(on ? [...cur, id] : cur.filter((x) => x !== id))); toast(t("saved")); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return <Paper variant="outlined" sx={{ p: 2 }} id="gps-trails">
    <Typography variant="subtitle1" fontWeight={600}>{t("trl_title")}</Typography>
    <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("trl_adm_hint", { n: d.days_back })}</Typography>
    {d.halted_until && <Alert severity="warning" sx={{ mb: 1.5 }}>{t("trl_halted", { at: formatDateTime(new Date(d.halted_until.slice(0, 19) + "Z")), e: d.halt_error ?? "" })}</Alert>}
    {d.rows.length > 5 && <Box sx={{ mb: 1 }}>{l.search}</Box>}
    <XTable><thead><tr><XTh w={60}>{t("arc_col_on")}</XTh><XTh><SortLabel s={l.s} k="district">{t("district")}</SortLabel></XTh><XTh>{t("arc_col_days")}</XTh>
      <XTh num><SortLabel s={l.s} k="ok">{t("trl_a_ok")}</SortLabel></XTh><XTh num><SortLabel s={l.s} k="empty">{t("arc_col_empty")}</SortLabel></XTh><XTh num><SortLabel s={l.s} k="error">{t("arc_col_error")}</SortLabel></XTh>
      <XTh num><SortLabel s={l.s} k="bytes">{t("arc_col_size")}</SortLabel></XTh><XTh>{t("trl_a_last")}</XTh><XTh num>{t("trl_a_req")}</XTh></tr></thead>
      <tbody>{l.rows.map((r) => <tr key={r.district_id} data-trails={r.district_id}>
        <XTd><Checkbox size="small" checked={r.on} disabled={busy} onChange={(e) => toggle(r.district_id, e.target.checked)} inputProps={{ "aria-label": r.district }} /></XTd>
        <XTd>{r.district}</XTd><XTd>{r.from && r.to ? `${dmy(r.from)} – ${dmy(r.to)}` : "—"}</XTd><XTd num>{r.ok}</XTd><XTd num>{r.empty}</XTd>
        <XTd num sx={r.error ? { color: "error.main", fontWeight: 700 } : undefined}>{r.error}</XTd><XTd num>{(r.bytes / 1e6).toFixed(1)} MB</XTd>
        <XTd title={r.load?.error ?? undefined}>{r.load ? t("trl_a_load", { a: r.load.asked, u: r.load.units, s: r.load.seconds }) : "—"}{r.load?.errors ? ` · ${t("arc_col_error")}: ${r.load.errors}` : ""}</XTd>
        <XTd num>{r.load?.requests ?? "—"}</XTd></tr>)}</tbody></XTable>
    {l.pager}
  </Paper>;
}
