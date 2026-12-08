import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Box, Button, Chip, Dialog, MenuItem, DialogActions, DialogContent, DialogTitle, InputAdornment, LinearProgress, Paper, Stack, Table,
  TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import SearchIcon from "@mui/icons-material/Search";
import NoteAddIcon from "@mui/icons-material/NoteAdd";
import CheckIcon from "@mui/icons-material/CheckCircle";
import UndoIcon from "@mui/icons-material/Undo";
import UploadIcon from "@mui/icons-material/UploadFile";
import DescriptionIcon from "@mui/icons-material/Description";
import ScanIcon from "@mui/icons-material/DocumentScanner";
import { contractsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { STAGE } from "@/components/Stage";
import { useCan } from "@/hooks/useCan";
import { useI18n } from "@/i18n/I18nContext";
import { useAppSelector } from "@/store";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { formatDateTime } from "@/lib/format";
import type { ContractItem, ContractStatus } from "@/types";
import type { RefData } from "./AdminHome";
import { fmtMoney } from "./CompaniesTab";
import { CONTRACTS_CHANGED, ContractWizard, DeleteContractDialog, saveBlob, StatusChip } from "./ContractWizard";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import { usePersisted } from "@/hooks/usePersisted";
import { PAGE, Pager } from "@/components/Pager";
import { DropZone } from "@/components/DropZone";

const FILTERS: ("all" | ContractStatus)[] = ["all", "draft", "review", "ready", "sent", "signed", "returned", "approved"];
const dt = (s?: string | null) => (s ? formatDateTime(new Date(s + "Z")) : "—");
/** Holat rangi — faqat chap chiziq va belgi uchun (fon o'zgarmaydi: yorug'/qorong'i rejimda ham o'qiladi). */
export const STATUS_EDGE: Record<ContractStatus, string> = { draft: "text.disabled", review: "info.main", ready: "primary.main", sent: "secondary.main",
  signed: STAGE.yellow.border, returned: "error.main", approved: "success.main" };
const openBlob = (p: Promise<Blob>, fail: (e: unknown) => void) => {
  const w = window.open("", "_blank");
  p.then((b) => { const u = URL.createObjectURL(b); if (w) w.location.href = u; }).catch((e) => { w?.close(); fail(e); });
};
/** Mavjud shartnomada legal qo'lda kiritgan narx ta'rifdan farq qilsa — buxgalter uchun belgi va sabab. */
export function PriceOff({ c }: { c: ContractItem }) {
  const { t } = useI18n();
  if (c.type !== "by_volume" || !c.price_reason) return null;
  return <Alert severity="warning" variant="outlined" data-price-off sx={{ py: 0 }}>
    <b>{t("ctr_price_off")}.</b> {t("ctr_price_off_text", { p: fmtMoney(c.price ?? 0), t: c.tariff_price != null ? fmtMoney(c.tariff_price) : "—",
      r: c.price_reason })}</Alert>;
}

export function AwaitChip({ c }: { c: ContractItem }) {
  const { t } = useI18n();
  if (!c.awaiting_scan) return null;
  const pdf = c.source === "manual" || c.source === "import";
  return <Chip size="small" color="warning" variant="outlined" icon={<UploadIcon />} data-awaiting={pdf ? "pdf" : "scan"}
    label={t(pdf ? "ctr_await_pdf" : "ctr_await_scan")} sx={{ fontWeight: 600 }} />;
}

export function UsageBar({ c }: { c: Pick<ContractItem, "used_m3" | "annual_volume" | "usage_pct" | "usage_level"> }) {
  const { t } = useI18n();
  if (!c.annual_volume) return <Typography variant="caption" color="text.secondary">—</Typography>;
  const color = c.usage_level === "over" ? "error" : c.usage_level === "warn" ? "warning" : "success";
  return (
    <Box sx={{ minWidth: 120 }} data-usage={c.usage_level}>
      <Typography variant="caption">{c.used_m3 ?? 0} / {c.annual_volume} m³ ({c.usage_pct ?? 0}%)</Typography>
      <LinearProgress variant="determinate" value={Math.min(100, c.usage_pct ?? 0)} color={color} sx={{ height: 6, borderRadius: 3 }} />
      {c.usage_level !== "ok" && <Typography variant="caption" color={`${color}.main`} fontWeight={600}>{t(c.usage_level === "over" ? "ctr_usage_over" : "ctr_usage_warn")}</Typography>}
    </Box>
  );
}

/** «Shartnomalar»: legal — qilingan shartnomalar (yashil — tasdiqlangan, sariq — kutilmoqda, qizil — qaytarilgan);
 *  buxgalter — tasdiq navbati (standart filtr «Tasdiq kutilmoqda»). */
export function ContractsTab({ districts }: RefData) {
  const { t, tErr } = useI18n();
  const can = useCan();
  const isLegal = can("customers.contract");
  const isAcc = can("accounting.payments");
  const role = useAppSelector((st) => st.auth.user?.role);  // legal uchun «Yangi shartnoma» yorliqlar qatorida turadi
  const accView = isAcc && !isLegal;  // buxgalter: ikki bo'lim, kartalar
  const [filter, setFilter] = usePersisted<(typeof FILTERS)[number]>(`ctr.filter.${isLegal ? "l" : "a"}`, isLegal ? "all" : "signed");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [data, setData] = useState<{ items: ContractItem[]; total: number } | null>(null);
  const [sec, setSec] = useState<Record<"paper" | "electronic", { items: ContractItem[]; total: number }> | null>(null);
  const [counts, setCounts] = useState<Partial<Record<ContractStatus | "all", number>>>({});
  const [district, setDistrict] = usePersisted<number | "">("ctr.district", "");
  const [source, setSource] = usePersisted<"" | "flow" | "existing">("ctr.source", "");
  const [sign, setSign] = usePersisted<"" | "electronic" | "paper">("ctr.sign", "");
  const [page, setPage] = useState(0);
  const [pages, setPages] = useState({ paper: 0, electronic: 0 });
  const [open, setOpen] = useState<number | null>(null);
  const [startReturn, setStartReturn] = useState(false);
  const [wizard, setWizard] = useState<{ id?: number } | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);

  useEffect(() => { const h = window.setTimeout(() => setQuery(q.trim()), 300); return () => window.clearTimeout(h); }, [q]);
  useEffect(() => { setPage(0); setPages({ paper: 0, electronic: 0 }); }, [filter, query, district, source, sign]);
  const load = useCallback(() => {
    const f = { q: query || undefined, district_id: district === "" ? undefined : district, source: source || undefined };
    const st = filter === "all" ? undefined : filter;
    if (accView) {
      Promise.all((["paper", "electronic"] as const).map((m) => contractsApi.list({ ...f, status: st, sign: m, limit: PAGE, offset: pages[m] * PAGE })))
        .then(([paper, electronic]) => setSec({ paper, electronic })).catch(fail);
    } else {
      contractsApi.list({ ...f, sign: sign || undefined, status: st, limit: PAGE, offset: page * PAGE }).then(setData).catch(fail);
    }
    contractsApi.counts({ ...f, sign: accView ? undefined : sign || undefined }).then(setCounts).catch(() => undefined);
  }, [filter, query, district, source, sign, page, pages, accView, fail]);
  useEffect(() => {
    load();
    window.addEventListener(CONTRACTS_CHANGED, load);
    return () => window.removeEventListener(CONTRACTS_CHANGED, load);
  }, [load]);

  const approve = async (c: ContractItem) => {
    setBusyId(c.id);
    try { await contractsApi.approve(c.id); toast(t("ctr_approved_ok"), "success"); load(); } catch (e) { fail(e); } finally { setBusyId(null); }
  };
  const reviewOk = async (c: ContractItem) => {
    setBusyId(c.id);
    try { await contractsApi.reviewOk(c.id); toast(t("ctr_review_ok_done"), "success"); load(); } catch (e) { fail(e); } finally { setBusyId(null); }
  };
  const view = (id: number, ret = false) => { setStartReturn(ret); setOpen(id); };
  const sections = accView && sec ? (["paper", "electronic"] as const).map((m) => ({ m, items: sec[m].items, total: sec[m].total })) : [];

  return (
    <Stack spacing={2} id="contracts">
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} alignItems={{ md: "center" }} useFlexGap flexWrap="wrap">
          <ToggleButtonGroup size="small" exclusive value={filter} onChange={(_, v) => v && setFilter(v)} id="ctr-filter" sx={{ flexWrap: "wrap" }}>
            {FILTERS.map((f) => <ToggleButton key={f} value={f} data-filter={f}>{t(f === "all" ? "gf_all" : `cs_${f}` as MessageKey)}
              {counts[f] ? <Chip size="small" label={counts[f]} data-count={counts[f]} sx={{ ml: 0.75, height: 18 }}
                color={f === "returned" ? "error" : f === "signed" || f === "review" ? "warning" : "default"} /> : null}</ToggleButton>)}
          </ToggleButtonGroup>
          <TextField select size="small" label={t("district")} value={district} id="ctr-f-district" sx={{ minWidth: 170 }}
            onChange={(e) => setDistrict(e.target.value === "" ? "" : Number(e.target.value))}>
            <MenuItem value="">{t("all_districts")}</MenuItem>
            {districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
          </TextField>
          <TextField select size="small" label={t("ctr_fl_source")} value={source} id="ctr-f-source" sx={{ minWidth: 150 }}
            onChange={(e) => setSource(e.target.value as typeof source)}>
            <MenuItem value="">{t("gf_all")}</MenuItem>
            <MenuItem value="flow">{t("ctr_fl_flow")}</MenuItem><MenuItem value="existing">{t("ctr_fl_existing")}</MenuItem>
          </TextField>
          {!accView && <TextField select size="small" label={t("ctr_fl_sign")} value={sign} id="ctr-f-sign" sx={{ minWidth: 150 }}
            onChange={(e) => setSign(e.target.value as typeof sign)}>
            <MenuItem value="">{t("gf_all")}</MenuItem>
            <MenuItem value="electronic">{t("sm_electronic")}</MenuItem><MenuItem value="paper">{t("sm_paper")}</MenuItem>
          </TextField>}
          <TextField size="small" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("ctr_search")} sx={{ minWidth: 260, flex: 1 }}
            InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon /></InputAdornment> }} />
          {isLegal && role !== "legal" && <Button id="ctr-new" size="large" variant="contained" disableElevation startIcon={<NoteAddIcon />} onClick={() => setWizard({})}
            sx={{ bgcolor: STAGE.green.bg, "&:hover": { bgcolor: STAGE.green.border } }}>{t("new_contract")}</Button>}
        </Stack>
      </Paper>
      {accView ? sections.map(({ m, items, total }) => (
        <Paper key={m} variant="outlined" sx={{ p: 2 }} id={`ctr-sec-${m}`} data-section={m}>
          <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
            {m === "paper" ? <ScanIcon color="action" /> : <DescriptionIcon color="action" />}
            <Typography variant="h6" fontWeight={700}>{t(m === "paper" ? "ctr_sec_paper" : "ctr_sec_electronic")}</Typography>
            <Chip size="small" label={total} data-count={total} color={total ? "primary" : "default"} sx={{ fontWeight: 700 }} />
          </Stack>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t(m === "paper" ? "ctr_sec_paper_hint" : "ctr_sec_electronic_hint")}</Typography>
          <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", md: "1fr 1fr", xl: "1fr 1fr 1fr" } }}>
            {items.map((c) => <ContractCard key={c.id} c={c} district={districts.find((d) => d.id === c.customer?.district_id)?.name}
              busy={busyId === c.id} onOpen={() => view(c.id)} onApprove={() => approve(c)} onReviewOk={() => reviewOk(c)} onReturn={() => view(c.id, true)} fail={fail} />)}
          </Box>
          {!items.length && <Typography color="text.secondary">{t("ctr_none")}</Typography>}
          <Pager total={total} page={pages[m]} onPage={(p) => setPages((x) => ({ ...x, [m]: p }))} />
        </Paper>
      )) : <Paper variant="outlined" sx={{ p: 2 }}>
        <TableContainer><Table size="small" id="ctr-table">
          <TableHead><TableRow>
            <TableCell>{t("contract_no")}</TableCell><TableCell>{t("cmp_name")}</TableCell><TableCell>{t("district")}</TableCell>
            <TableCell>{t("contract_type")}</TableCell><TableCell align="right">{t("ctr_total")}</TableCell><TableCell>{t("ctr_period")}</TableCell>
            <TableCell>{t("ctr_usage")}</TableCell><TableCell>{t("inv_status")}</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {data?.items.map((c) => (
              <TableRow key={c.id} hover data-contract={c.number} onClick={() => view(c.id)} sx={{ cursor: "pointer" }}>
                <TableCell sx={{ fontFamily: "ui-monospace, monospace", whiteSpace: "nowrap", borderLeft: 4, borderLeftColor: STATUS_EDGE[c.status] }}>{c.display_number || "—"}
                  {c.platform_id && <Typography variant="caption" display="block" color="text.secondary">{c.number}</Typography>}
                  {c.source && c.source !== "flow" && <Typography variant="caption" display="block" color="text.secondary">{t("ctr_src_" + c.source as MessageKey)}</Typography>}</TableCell>
                <TableCell>{c.customer?.name}{c.customer?.branch_name ? ` — ${c.customer.branch_name}` : ""}{c.customer?.brand ? ` («${c.customer.brand}»)` : ""} <Typography component="span" variant="caption" sx={{ fontFamily: "ui-monospace, monospace" }}>{c.customer?.code}</Typography></TableCell>
                <TableCell>{districts.find((d) => d.id === c.customer?.district_id)?.name}</TableCell>
                <TableCell>{t(`ct_${c.type}` as MessageKey)}</TableCell>
                <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>{fmtMoney(c.total)}</TableCell>
                <TableCell sx={{ whiteSpace: "nowrap" }}>{c.valid_from} — {c.valid_to}</TableCell>
                <TableCell><UsageBar c={c} /></TableCell>
                <TableCell><Stack spacing={0.5} alignItems="flex-start"><StatusChip status={c.status} /><AwaitChip c={c} /></Stack></TableCell>
              </TableRow>
            ))}
            {data && !data.items.length && <TableRow><TableCell colSpan={8}><Typography color="text.secondary">{t("ctr_none")}</Typography></TableCell></TableRow>}
          </TableBody>
        </Table></TableContainer>
        {data && <Pager total={data.total} page={page} onPage={setPage} id="ctr-pager" />}
      </Paper>}
      {open !== null && <ContractView id={open} isLegal={isLegal} isAcc={isAcc} districts={districts} startReturn={startReturn} onClose={() => setOpen(null)}
        onChanged={load} onEdit={(id) => { setOpen(null); setWizard({ id }); }} />}
      {wizard && <ContractWizard districts={districts} contractId={wizard.id} onClose={() => setWizard(null)} onDone={load} />}
    </Stack>
  );
}

/** Buxgalter navbatidagi karta: mavzuga mos fon, chapda holat rangi, katta yozuv, amallar kartaning o'zida. */
function ContractCard({ c, district, busy, onOpen, onApprove, onReviewOk, onReturn, fail }: { c: ContractItem; district?: string; busy: boolean;
  onOpen: () => void; onApprove: () => void; onReviewOk: () => void; onReturn: () => void; fail: (e: unknown) => void }) {
  const { t } = useI18n();
  const kv = (k: MessageKey, v?: string | number | null) => <Box sx={{ minWidth: 0 }}>
    <Typography variant="caption" color="text.secondary" display="block">{t(k)}</Typography>
    <Typography variant="body1" fontWeight={600} sx={{ overflowWrap: "anywhere" }}>{v ?? "—"}</Typography></Box>;
  return (
    <Paper variant="outlined" data-card-contract={c.display_number} data-status={c.status}
      sx={{ p: 2, bgcolor: "background.paper", color: "text.primary", borderLeft: 6, borderLeftColor: STATUS_EDGE[c.status], display: "flex", flexDirection: "column", gap: 1.25 }}>
      <Stack direction="row" spacing={1} alignItems="flex-start" justifyContent="space-between">
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="h6" fontWeight={700} lineHeight={1.25} sx={{ overflowWrap: "anywhere" }}>{c.customer?.name}
            {c.customer?.branch_name && <Typography component="span" color="info.main" fontWeight={600}> — {c.customer.branch_name}</Typography>}
            {c.customer?.brand && <Typography component="span" color="text.secondary" fontWeight={500}> («{c.customer.brand}»)</Typography>}</Typography>
          <Typography variant="body2" color="text.secondary">
            <Box component="span" sx={{ fontFamily: "ui-monospace, monospace" }}>{c.customer?.code}</Box>{district ? ` · ${district}` : ""}</Typography>
        </Box>
        <StatusChip status={c.status} />
      </Stack>
      <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: "1fr 1fr" }}>
        {kv(c.platform_id ? "ctr_platform_id" : "contract_no", c.platform_id ? `${c.platform_id}${c.platform ? ` (${t(`ctr_pl_${c.platform}` as MessageKey)})` : ""}` : c.display_number || "—")}
        {kv("ctr_internal_no", c.number)}
        {kv("contract_type", t(`ct_${c.type}` as MessageKey))}{kv("ctr_annual_volume", c.annual_volume != null ? `${c.annual_volume} m³` : null)}
        {kv("ctr_total", fmtMoney(c.total))}{kv("ctr_period", `${c.valid_from} — ${c.valid_to}`)}
        {kv("signed_on", c.signed_on ? `${c.signed_on} · ${t(c.sign_method === "electronic" ? "sm_electronic" : "sm_paper")}` : null)}
        {kv("ctr_submitted", c.submitted_by ? `${c.submitted_by}${c.signed_at ? ` · ${dt(c.signed_at)}` : ""}` : null)}
      </Box>
      {c.source && c.source !== "flow" && <Typography variant="caption" color="text.secondary">{t("ctr_src_" + c.source as MessageKey)}</Typography>}
      <PriceOff c={c} />
      {c.status === "returned" && c.return_comment && <Alert severity="error" variant="outlined" sx={{ py: 0 }}>{c.return_comment}</Alert>}
      <PaperReasonNote c={c} />
      {c.status === "sent" && <Typography variant="body2" color="text.secondary">{t("ctr_sent_wait", { at: dt(c.sent_at) })}</Typography>}
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mt: "auto", pt: 0.5 }}>
        {c.status === "review" && <>
          <Button size="medium" variant="contained" disableElevation startIcon={<CheckIcon />} disabled={busy} data-act="review-ok" onClick={onReviewOk}>{t("ctr_review_ok")}</Button>
          <Button size="medium" color="error" variant="outlined" startIcon={<UndoIcon />} disabled={busy} data-act="return" onClick={onReturn}>{t("ctr_return")}</Button>
        </>}
        {c.status === "signed" && <>
          <Button size="medium" variant="contained" disableElevation startIcon={<CheckIcon />} disabled={busy} data-act="approve" onClick={onApprove}
            sx={{ bgcolor: STAGE.green.bg, "&:hover": { bgcolor: STAGE.green.border } }}>{t("ctr_approve")}</Button>
          <Button size="medium" color="error" variant="outlined" startIcon={<UndoIcon />} disabled={busy} data-act="return" onClick={onReturn}>{t("ctr_return")}</Button>
        </>}
        <Button size="medium" variant="outlined" startIcon={<DescriptionIcon />} data-act="doc" onClick={() => openBlob(contractsApi.document(c.id, "pdf"), fail)}>{t("ctr_doc")}</Button>
        {c.has_scan && <Button size="medium" variant="outlined" startIcon={<ScanIcon />} data-act="scan" onClick={() => openBlob(contractsApi.scan(c.id), fail)}>{t("ctr_scan")}</Button>}
        <Button size="medium" data-act="open" onClick={onOpen}>{t("ctr_open")}</Button>
      </Stack>
    </Paper>
  );
}

function ContractView({ id, isLegal, isAcc, districts, startReturn, onClose, onChanged, onEdit }: { id: number; isLegal: boolean; isAcc: boolean;
  districts: RefData["districts"]; startReturn?: boolean; onClose: () => void; onChanged: () => void; onEdit: (id: number) => void }) {
  const { t, tErr } = useI18n();
  const [c, setC] = useState<ContractItem | null>(null);
  const [ret, setRet] = useState<string | null>(startReturn ? "" : null);
  const pdfRef = useRef<HTMLInputElement>(null);
  const [askDelete, setAskDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  // Elektron yangi shartnoma: buxgalter Didox'dagi imzoni tekshirib platforma, ID va sanani kiritadi
  const [apr, setApr] = useState<{ platform: string; platform_id: string; signed_on: string } | null>(null);
  const [didoxId, setDidoxId] = useState("");
  const [markOn, setMarkOn] = useState(new Date().toISOString().slice(0, 10));
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  useEffect(() => { contractsApi.get(id).then(setC).catch(fail); }, [id, fail]);
  const act = async (fn: () => Promise<ContractItem>, msg: MessageKey) => {
    setBusy(true);
    try { setC(await fn()); toast(t(msg), "success"); setRet(null); onChanged(); window.dispatchEvent(new Event(CONTRACTS_CHANGED)); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const openDoc = (p: Promise<Blob>) => openBlob(p, fail);
  if (!c) return null;
  const needPdf = c.awaiting_scan && (c.source === "manual" || c.source === "import");
  const needPlatform = c.sign_method === "electronic" && c.source !== "manual" && c.source !== "import" && !c.platform_id;
  const cu = c.customer;
  const row = (k: MessageKey, v?: string | number | null) => <Box><Typography variant="caption" color="text.secondary">{t(k)}</Typography>
    <Typography variant="body2">{v ?? "—"}</Typography></Box>;
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" id="ctr-view">
      <DialogTitle sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        {t("ctr_title_n", { n: c.display_number })} <StatusChip status={c.status} /> <AwaitChip c={c} />
      </DialogTitle>
      <DialogContent dividers>
        <Stack spacing={2}>
          {c.status === "returned" && c.return_comment && <Alert severity="error"><b>{t("ctr_returned_by")}</b> {c.return_comment}</Alert>}
          {c.status === "signed" && <Alert severity="warning" variant="outlined">{t(c.didox_state === "signed" ? "ctr_didox_signed_hint" : "ctr_pending_hint")}</Alert>}
          {c.status === "review" && <Alert severity="info" variant="outlined" id="ctr-review-alert">{t(isAcc ? "ctr_review_hint_acc" : "ctr_review_hint")}</Alert>}
          {c.status === "ready" && <Alert severity="success" variant="outlined" id="ctr-ready-alert">{t("ctr_ready_hint")}</Alert>}
          {c.status === "sent" && <Alert severity="info" variant="outlined" id="ctr-sent-alert">
            {t(c.didox_auto ? "ctr_sent_hint_auto" : "ctr_sent_hint_manual", { at: dt(c.didox_checked_at) })}
            {c.didox_state === "unknown" && <Box sx={{ color: "error.main", mt: 0.5 }}>{t("ctr_didox_unknown")}</Box>}</Alert>}
          <PaperReasonNote c={c} />
          {isLegal && c.status === "ready" && <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} id="ctr-send-form"
            sx={{ p: 1.5, border: 2, borderColor: "primary.main", borderRadius: 1 }}>
            <TextField size="small" id="ctr-didox-id" required label={t("ctr_didox_id")} value={didoxId} sx={{ flex: 1 }}
              helperText={t("ctr_didox_id_hint")} onChange={(e) => setDidoxId(e.target.value)} />
            <Button variant="contained" disableElevation disabled={busy || didoxId.trim().length < 6} id="ctr-send"
              onClick={() => act(() => contractsApi.send(c.id, didoxId.trim()), "ctr_sent_ok")}>{t("ctr_send_didox")}</Button>
          </Stack>}
          {isLegal && c.status === "sent" && c.didox_auto === false && <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} id="ctr-mark-form"
            sx={{ p: 1.5, border: 1, borderColor: "divider", borderRadius: 1 }}>
            <TextField size="small" type="date" label={t("signed_on")} value={markOn} InputLabelProps={{ shrink: true }}
              inputProps={{ max: new Date().toISOString().slice(0, 10) }} onChange={(e) => setMarkOn(e.target.value)} />
            <Button variant="outlined" disabled={busy || !markOn} id="ctr-mark-signed"
              onClick={() => act(() => contractsApi.markSigned(c.id, markOn), "ctr_marked_ok")}>{t("ctr_mark_signed")}</Button>
          </Stack>}
          <PriceOff c={c} />
          {c.awaiting_scan && <Alert severity="warning" id="ctr-await-alert">{t(needPdf ? "ex_pdf_hint" : "ctr_paper_wait_hint")}</Alert>}
          <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr 1fr", md: "repeat(4, 1fr)" } }}>
            {row("cmp_name", cu?.name)}{row("stir", cu?.stir)}{row("district", districts.find((d) => d.id === cu?.district_id)?.name)}{row("director", cu?.director)}
            {row("ctr_f_account", cu?.account)}{row("ctr_f_mfo", cu?.mfo)}{row("ctr_f_bank", cu?.bank)}{row("phone", cu?.phone)}
            {row("contract_type", t(`ct_${c.type}` as MessageKey))}{row("ctr_price", c.price != null ? fmtMoney(c.price) : null)}
            {row("ctr_annual_volume", c.annual_volume)}{row("ctr_total", fmtMoney(c.total))}
            {row("ctr_internal_no", c.number)}{row("ctr_platform_id", c.platform_id ? `${c.platform_id} (${t(`ctr_pl_${c.platform}` as MessageKey)})` : null)}
            {row("signed_on", c.signed_on)}{row("ctr_period", `${c.valid_from} — ${c.valid_to}`)}
          </Box>
          <UsageBar c={c} />
          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            <Button size="small" variant="outlined" onClick={() => openDoc(contractsApi.document(c.id, "pdf"))}>{t("ctr_open_pdf")}</Button>
            <Button size="small" variant="outlined" onClick={() => contractsApi.document(c.id, "docx").then((b) => saveBlob(b, `shartnoma_${(c.number ?? "loyiha").replace(/\W+/g, "_")}.docx`)).catch(fail)}>{t("ctr_word")}</Button>
            {c.has_scan && <Button size="small" variant="outlined" id="ctr-scan" onClick={() => openDoc(contractsApi.scan(c.id))}>{t("ctr_scan")}</Button>}
          </Stack>
          <Box>
            <Typography variant="subtitle2" sx={{ mb: 0.5 }}>{t("ctr_history")}</Typography>
            {c.events?.map((e, i) => <Typography key={i} variant="body2" data-event={e.action}>
              {dt(e.at)} · <b>{t(`ce_ev_${e.action}` as MessageKey)}</b> · {e.actor ?? "—"}{e.comment ? ` — «${e.comment}»` : ""}</Typography>)}
          </Box>
          {apr && <Stack spacing={1.5} id="ctr-approve-form" sx={{ p: 1.5, border: 2, borderColor: STAGE.green.bg, borderRadius: 1 }}>
            <Typography fontWeight={700}>{t("ctr_approve_title")}</Typography>
            <Typography variant="body2" color="text.secondary">{t("ctr_approve_hint")}</Typography>
            <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
              <TextField size="small" select label={t("ctr_platform")} value={apr.platform} sx={{ minWidth: 160 }}
                onChange={(e) => setApr({ ...apr, platform: e.target.value })}>
                {(["didox", "hujjat", "soliq", "other"] as const).map((p) => <MenuItem key={p} value={p}>{t(`ctr_pl_${p}` as MessageKey)}</MenuItem>)}
              </TextField>
              <TextField size="small" id="ctr-approve-pid" required label={t("ctr_platform_id")} value={apr.platform_id} sx={{ flex: 1 }}
                onChange={(e) => setApr({ ...apr, platform_id: e.target.value })} />
              <TextField size="small" type="date" label={t("signed_on")} value={apr.signed_on} InputLabelProps={{ shrink: true }}
                inputProps={{ max: new Date().toISOString().slice(0, 10) }} onChange={(e) => setApr({ ...apr, signed_on: e.target.value })} />
            </Stack>
          </Stack>}
          {isLegal && needPdf && <DropZone id="ctr-pdf-drop" exts={[".pdf"]} mimes={["application/pdf"]} label={t("ctr_upload_pdf")} disabled={busy}
            onFile={(f) => act(() => contractsApi.uploadScan(c.id, f), "ctr_pdf_uploaded")} />}
          {ret !== null && <TextField id="ctr-return-comment" autoFocus multiline minRows={2} label={t("ctr_return_comment")} value={ret}
            onChange={(e) => setRet(e.target.value)} helperText={t("ctr_return_hint")} />}
        </Stack>
      </DialogContent>
      <DialogActions sx={{ flexWrap: "wrap", gap: 1 }}>
        {isLegal && c.status === "draft" && <Button id="ctr-view-delete" color="error" startIcon={<DeleteIcon />} disabled={busy}
          onClick={() => setAskDelete(true)}>{t("ctr_delete")}</Button>}
        {askDelete && <DeleteContractDialog ct={c} onClose={() => setAskDelete(false)} onDeleted={() => { setAskDelete(false); onChanged(); onClose(); }} />}
        {isLegal && needPdf && <>
          <input ref={pdfRef} type="file" hidden accept="application/pdf,.pdf" id="ctr-pdf-file" onChange={(e) => {
            const f = e.target.files?.[0]; e.target.value = "";
            if (f) act(() => contractsApi.uploadScan(c.id, f), "ctr_pdf_uploaded");
          }} />
          <Button id="ctr-upload-pdf" variant="contained" color="warning" disableElevation startIcon={<UploadIcon />} disabled={busy}
            onClick={() => pdfRef.current?.click()}>{t("ctr_upload_pdf")}</Button>
        </>}
        {isLegal && !needPdf && (c.status === "draft" || c.status === "returned") && <Button id="ctr-continue" variant="contained" disableElevation onClick={() => onEdit(c.id)}>
          {t(c.status === "returned" ? "ctr_fix" : "ctr_continue")}</Button>}
        <Box sx={{ flex: 1 }} />
        {isAcc && c.status === "review" && ret === null && <>
          <Button id="ctr-return" color="error" variant="outlined" startIcon={<UndoIcon />} onClick={() => setRet("")} disabled={busy}>{t("ctr_return")}</Button>
          <Button id="ctr-review-ok" variant="contained" disableElevation startIcon={<CheckIcon />} disabled={busy}
            onClick={() => act(() => contractsApi.reviewOk(c.id), "ctr_review_ok_done")}>{t("ctr_review_ok")}</Button>
        </>}
        {isAcc && c.status === "review" && ret !== null && <>
          <Button onClick={() => setRet(null)} disabled={busy}>{t("cancel")}</Button>
          <Button id="ctr-return-send" color="error" variant="contained" disableElevation disabled={busy || ret.trim().length < 3}
            onClick={() => act(() => contractsApi.returnBack(c.id, ret.trim()), "ctr_returned_ok")}>{t("ctr_return_send")}</Button>
        </>}
        {isAcc && c.status === "signed" && (ret === null
          ? <>
            {!apr && <Button id="ctr-return" color="error" variant="outlined" startIcon={<UndoIcon />} onClick={() => setRet("")} disabled={busy}>{t("ctr_return")}</Button>}
            {apr && <Button onClick={() => setApr(null)} disabled={busy}>{t("cancel")}</Button>}
            <Button id="ctr-approve" variant="contained" disableElevation startIcon={<CheckIcon />}
              disabled={busy || (!!apr && !apr.platform_id.trim())}
              onClick={() => {
                if (needPlatform && !apr) { setApr({ platform: "didox", platform_id: "", signed_on: new Date().toISOString().slice(0, 10) }); return; }
                act(() => contractsApi.approve(c.id, apr ? { platform: apr.platform, platform_id: apr.platform_id.trim(), signed_on: apr.signed_on } : undefined),
                  "ctr_approved_ok").then(() => setApr(null));
              }} sx={{ bgcolor: STAGE.green.bg, "&:hover": { bgcolor: STAGE.green.border } }}>
              {t("ctr_approve")}</Button>
          </>
          : <>
            <Button onClick={() => setRet(null)} disabled={busy}>{t("cancel")}</Button>
            <Button id="ctr-return-send" color="error" variant="contained" disableElevation disabled={busy || ret.trim().length < 3}
              onClick={() => act(() => contractsApi.returnBack(c.id, ret.trim()), "ctr_returned_ok")}>{t("ctr_return_send")}</Button>
          </>)}
        <Button onClick={onClose}>{t("close")}</Button>
      </DialogActions>
    </Dialog>
  );
}

/** Qog'oz imzo — istisno: sabab va izoh (B2). */
function PaperReasonNote({ c }: { c: ContractItem }) {
  const { t } = useI18n();
  if (!c.paper_reason) return null;
  return <Typography variant="body2" color="warning.main" data-paper-reason={c.paper_reason}>
    {t("ctr_paper_reason")}: <b>{t(`pr_${c.paper_reason}` as MessageKey)}</b>{c.paper_note ? ` — ${c.paper_note}` : ""}</Typography>;
}
