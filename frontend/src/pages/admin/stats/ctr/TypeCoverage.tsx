/** ② Korxona turlari bo'yicha qamrov: Respublika → Viloyat → Tuman → turlar progress-barlari; tur bosilsa — korxonalar ro'yxati. */
import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { topicsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pager, usePageSize } from "@/components/Pager";
import { SearchBox, SortLabel, sortQuery, sortRows, useSort } from "@/components/ListTools";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { CtrTypeList, CtrTypeRow, CtrTypes, CtrUnitRow } from "@/types";
import { CovBar, CovLegend, CovPct, Crumbs, Section, n } from "./common";

const UNIT_COLS: Record<string, (r: CtrUnitRow) => string | number | null> = { name: (r) => r.name, total: (r) => (r.loaded ? r.total : null), signed: (r) => r.signed,
  process: (r) => r.process, none: (r) => r.total - r.signed - r.process, cov: (r) => (r.loaded && r.total ? r.signed / r.total : null) };
type Lvl = { r?: { id: number; name: string }; d?: { id: number; name: string } };

export function TypeCoverage({ district, live }: { district: number | ""; live: number }) {
  const { t, tErr, lang } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [lvl, setLvl] = useState<Lvl>({});
  const [data, setData] = useState<CtrTypes | null>(null);
  const [open, setOpen] = useState<CtrTypeRow | null>(null);
  const srt = useSort();
  useEffect(() => { setLvl({}); }, [district]);
  const did = lvl.d?.id ?? (district === "" ? undefined : district);
  useEffect(() => {
    topicsApi.ctrTypes(did ? { district_id: did } : lvl.r ? { region_id: lvl.r.id } : {}).then(setData).catch(fail);
  }, [did, lvl.r, live, fail]);
  const tname = (r: CtrTypeRow) => (lang === "ru" ? r.name_ru : lang === "en" ? r.name_en : null) || r.name_uz;

  const crumbs = [{ label: t("st3_republic"), onClick: district === "" ? () => setLvl({}) : undefined },
    ...(lvl.r ? [{ label: lvl.r.name, onClick: () => setLvl({ r: lvl.r }) }] : []),
    ...(data?.level === "types" ? [{ label: data.name }] : [])];

  return <Section num={2} title={t("ctr_cov_title")} sub={t("ctr_cov_sub")} right={<CovLegend />} id="ctr-types">
    {district === "" && <Crumbs items={crumbs} />}
    {!data ? null : data.level !== "types" ? <>
      <Alert severity={data.loaded < data.districts ? "warning" : "success"} variant="outlined" sx={{ mb: 1 }} id="ctr-reg-loaded">
        {t("ctr_reg_loaded", { n: data.loaded, all: data.districts })}{data.loaded < data.districts ? ` ${t("ctr_reg_loaded_hint")}` : ""}</Alert>
      <XTable id="ctr-types-units"><thead><tr><XTh><SortLabel s={srt} k="name">{t(data.level === "regions" ? "region" : "district")}</SortLabel></XTh>
        {([["total", "ctr_c_total"], ["signed", "ctr_l_signed"], ["process", "ctr_l_process"], ["none", "ctr_l_none"]] as const).map(([k, l]) =>
          <XTh key={k} num><SortLabel s={srt} k={k}>{t(l)}</SortLabel></XTh>)}<XTh w={320}><SortLabel s={srt} k="cov">{t("ctr_c_cov")}</SortLabel></XTh></tr></thead>
        <tbody>
          {sortRows(data.rows, srt.sort, UNIT_COLS).map((r) => <tr key={r.region_id ?? r.district_id} style={{ cursor: "pointer" }} data-row={r.name}
            onClick={() => (data.level === "regions" ? setLvl({ r: { id: r.region_id!, name: r.name } }) : setLvl({ ...lvl, d: { id: r.district_id!, name: r.name } }))}>
            <XTd sx={{ fontWeight: 600 }}>{r.name}
              {!r.loaded ? <Chip size="small" variant="outlined" color="warning" label={t("ctr_reg_none")} sx={{ ml: 1, height: 20 }} />
                : r.loaded < r.districts ? <Typography component="span" variant="caption" color="text.secondary"> · {t("ctr_reg_part", { n: r.loaded, all: r.districts })}</Typography> : null}</XTd>
            <XTd num>{r.loaded ? n(r.total) : "—"}</XTd><XTd num>{n(r.signed)}</XTd><XTd num>{n(r.process)}</XTd>
            <XTd num>{n(r.total - r.signed - r.process)}</XTd>
            <XTd><Stack direction="row" alignItems="center" spacing={1}><CovBar {...r} /><CovPct {...r} na={!r.loaded} /></Stack></XTd>
          </tr>)}
          <tr className="xt-total"><XTd>{t("st3_total")}</XTd><XTd num>{n(data.total)}</XTd><XTd num>{n(data.signed)}</XTd><XTd num>{n(data.process)}</XTd>
            <XTd num>{n(data.total - data.signed - data.process)}</XTd>
            <XTd><Stack direction="row" alignItems="center" spacing={1}><CovBar {...data} /><CovPct {...data} /></Stack></XTd></tr>
        </tbody></XTable>
      <Typography variant="caption" color="text.secondary">{t("ctr_cov_units_hint")}</Typography>
    </> : <>
      {!data.loaded && <Alert severity="warning" variant="outlined" sx={{ mb: 1 }} id="ctr-reg-not-loaded">{t("ctr_reg_not_loaded", { name: data.name })}</Alert>}
      <Paper variant="outlined" sx={{ p: 1.5, mb: 1.5, display: "flex", alignItems: "center", gap: 3, bgcolor: "action.hover" }}>
        <Box><Typography variant="caption" color="text.secondary">{t("ctr_cov_district", { name: data.name })}</Typography>
          <Typography sx={{ fontFamily: "monospace", fontWeight: 800, fontSize: 26 }}>{data.total && data.loaded ? `${((100 * data.signed) / data.total).toFixed(1)}%` : "—"}</Typography></Box>
        <CovBar {...data} h={22} />
        <Box sx={{ fontFamily: "monospace", fontSize: 13, textAlign: "right" }}>{n(data.signed)} / {n(data.total)}<br />
          <Box component="span" sx={{ color: "warning.dark" }}>+{n(data.process)} {t("ctr_l_process").toLowerCase()}</Box></Box>
      </Paper>
      {data.total === 0 ? <Alert severity="info" variant="outlined">{t("ctr_cov_no_reg")}</Alert>
        : <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" }, columnGap: 3, rowGap: 0.5 }} id="ctr-types-grid">
          {data.rows.map((r) => <Box key={r.type_id} data-type={r.name_uz} onClick={() => setOpen(r)}
            sx={{ display: "grid", gridTemplateColumns: "200px 1fr 56px 110px", gap: 1.25, alignItems: "center", px: 1, py: 0.75, borderRadius: 1, cursor: "pointer",
              "&:hover": { bgcolor: "action.hover" } }}>
            <Typography sx={{ fontWeight: 600, fontSize: 14, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={tname(r)}>{tname(r)}</Typography>
            <CovBar {...r} h={18} /><CovPct {...r} na={!data.loaded} />
            <Typography sx={{ fontFamily: "monospace", fontSize: 12, color: "text.secondary", textAlign: "right" }}>{n(r.signed)} / {n(r.total)}</Typography>
          </Box>)}
        </Box>}
      <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1 }}>{t("ctr_cov_types_hint")}</Typography>
      {open && <TypeListDialog district={data.district_id} districtName={data.name} type={open} name={tname(open)} onClose={() => setOpen(null)} />}
    </>}
  </Section>;
}

function TypeListDialog({ district, districtName, type, name, onClose }: { district: number; districtName: string; type: CtrTypeRow; name: string; onClose: () => void }) {
  const { t, tErr } = useI18n();
  const [status, setStatus] = useState<"none" | "process" | "signed">("none");
  const [page, setPage] = useState(0);
  const size = usePageSize();
  const [data, setData] = useState<CtrTypeList | null>(null);
  const srt = useSort();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => { const h = window.setTimeout(() => { setQuery(q.trim()); setPage(0); }, 300); return () => window.clearTimeout(h); }, [q]);
  useEffect(() => { setPage(0); }, [srt.sort]);
  useEffect(() => {
    topicsApi.ctrTypeList({ district_id: district, type_id: type.type_id, status, limit: size, offset: page * size, q: query || undefined, ...sortQuery(srt.sort) }).then(setData)
      .catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"));
  }, [district, type.type_id, status, page, size, query, srt.sort, tErr]);
  return <Dialog open onClose={onClose} maxWidth="lg" fullWidth>
    <DialogTitle>{districtName} · {name}</DialogTitle>
    <DialogContent>
      <ToggleButtonGroup size="small" exclusive value={status} onChange={(_, v) => { if (v) { setStatus(v); setPage(0); } }} sx={{ mb: 1.5 }} id="ctr-type-status">
        {(["none", "process", "signed"] as const).map((k) => <ToggleButton key={k} value={k} sx={{ py: 0.25 }}>
          {t(k === "none" ? "ctr_l_none" : k === "process" ? "ctr_l_process" : "ctr_l_signed")} ({n(data?.counts[k] ?? 0)})</ToggleButton>)}
      </ToggleButtonGroup>
      <Box sx={{ mb: 1 }}><SearchBox id="ctr-type-search" value={q} onChange={setQ} /></Box>
      {data && <>
        <XTable id="ctr-type-list"><thead><tr>{["stir", "name", "oked", "address", "phone", "director"].map((k) => <XTh key={k}><SortLabel s={srt} k={k}>{t(`st3_u_${k}` as "st3_u_stir")}</SortLabel></XTh>)}</tr></thead>
          <tbody>{data.rows.map((r) => <tr key={r.id}>
            <XTd sx={{ fontFamily: "monospace" }}>{r.stir}</XTd><XTd>{r.name}</XTd><XTd sx={{ fontFamily: "monospace" }}>{r.oked ?? "—"}</XTd>
            <XTd>{r.address ?? "—"}</XTd><XTd>{r.phone ?? "—"}</XTd><XTd>{r.director ?? "—"}</XTd></tr>)}
            {!data.rows.length && <tr><XTd cs={6} sx={{ color: "text.secondary" }}>{t("st3_empty")}</XTd></tr>}</tbody></XTable>
        <Pager total={data.total} page={page} onPage={setPage} />
      </>}
    </DialogContent>
    <DialogActions><Button onClick={onClose}>{t("close")}</Button></DialogActions>
  </Dialog>;
}
