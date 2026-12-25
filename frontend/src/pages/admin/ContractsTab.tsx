import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Box, Button, ButtonBase, Chip, Dialog, MenuItem, DialogActions, DialogContent, DialogTitle, LinearProgress, Paper, Stack, TextField, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import NoteAddIcon from "@mui/icons-material/NoteAdd";
import CheckIcon from "@mui/icons-material/CheckCircle";
import UndoIcon from "@mui/icons-material/Undo";
import UploadIcon from "@mui/icons-material/UploadFile";
import { contractsApi, sitesApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { STAGE } from "@/components/Stage";
import { useCan } from "@/hooks/useCan";
import { useI18n } from "@/i18n/I18nContext";
import { useAppSelector } from "@/store";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { formatDateTime } from "@/lib/format";
import type { ContractItem, ContractStatus, Site } from "@/types";
import type { RefData } from "./AdminHome";
import { fmtMoney } from "./CompaniesTab";
import { CONTRACTS_CHANGED, ContractWizard, DeleteContractDialog, saveBlob, StatusChip } from "./ContractWizard";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import { usePersisted } from "@/hooks/usePersisted";
import { Pager, usePageSize } from "@/components/Pager";
import { SiteDialog } from "@/pages/gps/SitesTab";
import { DropZone } from "@/components/DropZone";
import { PeriodFilter, usePeriod } from "@/components/PeriodFilter";
import { XTable, XTd, XTh } from "@/components/XTable";
import { SortLabel, sortQuery, useSort } from "@/components/ListTools";
import { OkedSearch, type OkedPick } from "@/components/OkedSearch";
import { useClosed } from "@/hooks/useClosed";

const dmy = (s: string) => s.split("-").reverse().join(".");
/** Ikkala sana ham kiradi: 01.01 — 31.12 → 365 kun */
const days = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000) + 1;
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

/** S8 (2026-12-09): toifalar — KPI kartalari va jadval filtri (murojaatlardagi kabi). Rang — faqat chap chiziq va raqam (fon bo'yalmaydi). */
const CATS: { key: string; color: string }[] = [
  { key: "draft", color: "text.disabled" }, { key: "review", color: "info.main" }, { key: "ready", color: "primary.main" },
  { key: "sent", color: "secondary.main" }, { key: "signed_el", color: "warning.main" }, { key: "signed_paper", color: "warning.main" },
  { key: "returned", color: "error.main" }, { key: "scan", color: "warning.main" }, { key: "loc_none", color: "error.main" },
  { key: "loc_pending", color: "info.main" }, { key: "approved", color: "success.main" },
];
type Kpis = Awaited<ReturnType<typeof contractsApi.kpis>>;

/** «Shartnomalar» — barcha rollar uchun bitta panel: tepada davr filtri (Statistikadagi kabi) va tuman, «Kiritilgan» bloki,
 *  bosqich toifalari (bosilsa — jadval shu toifaga), ostida jadval (XTable). Amallar (tasdiq, qaytarish) — shartnoma oynasida. */
export function ContractsTab({ districts }: RefData) {
  return <ContractsPanel districts={districts} />;
}

/** ext — Statistika › Shartnomalar ichida: davr va tuman tepadagi umumiy filtrdan (o'z filtrlari yashiriladi). */
export function ContractsPanel({ districts, ext }: { districts: RefData["districts"];
  ext?: { params: { period: string; from?: string; to?: string }; district: number | "" } }) {
  const { t, tErr } = useI18n();
  const can = useCan();
  const isLegal = can("customers.contract");
  const isAcc = can("accounting.payments");
  const balance = can("accounting.view");  // debet / kredit ustunlari
  const role = useAppSelector((st) => st.auth.user?.role);  // legal uchun «Yangi shartnoma» yorliqlar qatorida turadi
  const ownPer = usePeriod("month");
  const params = ext?.params ?? ownPer.params;
  const [cat, setCat] = usePersisted<string>("ctr.cat", "");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [data, setData] = useState<{ items: ContractItem[]; total: number } | null>(null);
  const [kp, setKp] = useState<Kpis | null>(null);
  const [ownDistrict, setDistrict] = usePersisted<number | "">("ctr.district", "");
  const district = ext ? ext.district : ownDistrict;
  const [source, setSource] = usePersisted<"" | "flow" | "existing">("ctr.source", "");
  const [sign, setSign] = usePersisted<"" | "electronic" | "paper">("ctr.sign", "");
  const [page, setPage] = useState(0);
  const size = usePageSize();
  const srt = useSort();
  const [oked, setOked] = useState<OkedPick>(null);
  const seq = useRef(0);  // kechikib kelgan eski javob yangisini bosib ketmasin
  const [open, setOpen] = useState<number | null>(null);
  const [wizard, setWizard] = useState<{ id?: number } | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);

  useEffect(() => { const h = window.setTimeout(() => setQuery(q.trim()), 300); return () => window.clearTimeout(h); }, [q]);
  useEffect(() => { setPage(0); }, [cat, query, district, source, sign, params, oked, srt.sort]);
  const load = useCallback(() => {
    const f = { q: query || undefined, district_id: district === "" ? undefined : district, source: source || undefined, sign: sign || undefined, oked: oked?.oked };
    const my = ++seq.current;
    contractsApi.list({ ...f, ...params, cat: cat || undefined, limit: size, offset: page * size, ...sortQuery(srt.sort) })
      .then((r) => { if (my === seq.current) setData(r); }).catch(fail);
    contractsApi.kpis({ ...f, ...params }).then((r) => { if (my === seq.current) setKp(r); }).catch(() => undefined);
  }, [cat, query, district, source, sign, page, size, params, oked, srt.sort, fail]);
  useEffect(() => {
    load();
    window.addEventListener(CONTRACTS_CHANGED, load);
    return () => window.removeEventListener(CONTRACTS_CHANGED, load);
  }, [load]);

  const n = (v?: number) => (v ?? 0).toLocaleString("ru-RU");
  const th = (k: string, label: MessageKey, num?: boolean) => <XTh num={num}><SortLabel s={srt} k={k}>{t(label)}</SortLabel></XTh>;
  return (
    <Stack spacing={2} id="contracts">
      {/* filtrlar: davr (Statistikadagi kabi), tuman, manba, imzo, qidiruv */}
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
        {!ext && <PeriodFilter p={ownPer} id="ctr-period" />}
        {!ext && <TextField select size="small" label={t("district")} value={district} id="ctr-f-district" sx={{ minWidth: 170 }}
          onChange={(e) => setDistrict(e.target.value === "" ? "" : Number(e.target.value))}>
          <MenuItem value="">{t("all_districts")}</MenuItem>
          {districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
        </TextField>}
        <TextField select size="small" label={t("ctr_fl_source")} value={source} id="ctr-f-source" sx={{ minWidth: 140 }}
          onChange={(e) => setSource(e.target.value as typeof source)}>
          <MenuItem value="">{t("gf_all")}</MenuItem>
          <MenuItem value="flow">{t("ctr_fl_flow")}</MenuItem><MenuItem value="existing">{t("ctr_fl_existing")}</MenuItem>
        </TextField>
        <TextField select size="small" label={t("ctr_fl_sign")} value={sign} id="ctr-f-sign" sx={{ minWidth: 140 }}
          onChange={(e) => setSign(e.target.value as typeof sign)}>
          <MenuItem value="">{t("gf_all")}</MenuItem>
          <MenuItem value="electronic">{t("sm_electronic")}</MenuItem><MenuItem value="paper">{t("sm_paper")}</MenuItem>
        </TextField>
        <Box sx={{ flex: 1 }} />
        {isLegal && role !== "legal" && <Button id="ctr-new" variant="contained" disableElevation startIcon={<NoteAddIcon />} onClick={() => setWizard({})}
          sx={{ bgcolor: STAGE.green.bg, "&:hover": { bgcolor: STAGE.green.border } }}>{t("new_contract")}</Button>}
      </Stack>

      {/* «Kiritilgan»: joriy hafta / oy / yil (davr filtrisiz, tuman va boshqa filtrlar bilan); Statistika ichida — yuqoridagi kartalar (K4) */}
      {!ext && <Paper variant="outlined" sx={{ p: 1.5 }} id="ctr-entered">
        <Typography variant="caption" color="text.secondary" sx={{ textTransform: "uppercase", fontWeight: 700, letterSpacing: ".04em" }}>{t("ctr_entered")}</Typography>
        <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: "repeat(3, minmax(0,1fr))", mt: 0.5 }}>
          {(["week", "month", "year"] as const).map((k) => <Box key={k} data-entered={k}>
            <Typography sx={{ fontSize: 28, fontWeight: 800, lineHeight: 1.1, fontVariantNumeric: "tabular-nums" }}>{kp ? n(kp.entered[k]) : "—"}</Typography>
            <Typography variant="body2" color="text.secondary">{t(`ctr_entered_${k}` as MessageKey)}</Typography>
          </Box>)}
        </Box>
      </Paper>}

      {/* bosqich toifalari — bosilsa jadval shu toifaga; qayta bosilsa — hammasi */}
      <Box id="ctr-kpis" sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "repeat(2, minmax(0,1fr))", md: "repeat(4, minmax(0,1fr))", xl: "repeat(6, minmax(0,1fr))" } }}>
        <KpiTile label={t("ctr_cat_all")} value={kp ? n(kp.cats.all) : "—"} color="text.primary" on={cat === ""} onClick={() => setCat("")} k="all" />
        {CATS.map((c) => <KpiTile key={c.key} k={c.key} label={t(`ctr_cat_${c.key}` as MessageKey)} value={kp ? n(kp.cats[c.key]) : "—"} color={c.color}
          on={cat === c.key} onClick={() => setCat(cat === c.key ? "" : c.key)} />)}
      </Box>

      <Paper variant="outlined" sx={{ p: 1.5 }}>
        <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 1.5 }} flexWrap="wrap" useFlexGap>
          <Typography variant="subtitle1" fontWeight={700}>{t(cat ? `ctr_cat_${cat}` as MessageKey : "ctr_cat_all")}</Typography>
          {kp && <Typography variant="body2" color="text.secondary">{kp.from.split("-").reverse().join(".")} — {kp.to.split("-").reverse().join(".")}</Typography>}
          <Box sx={{ flex: 1 }} />
          <OkedSearch q={q} onQ={setQ} pick={oked} onPick={setOked} query={{ ...params, district_id: district === "" ? undefined : district,
            source: source || undefined, sign: sign || undefined, cat: cat || undefined }} />
        </Stack>
        <XTable id="ctr-table" minWidth={1280}>
          <thead><tr>
            {th("number", "contract_no")}{th("customer", "cmp_name")}{th("district", "district")}{th("type", "contract_type")}{th("total", "ctr_sum_som", true)}
            {th("valid_from", "ctr_from")}{th("valid_to", "ctr_to")}{th("duration", "ctr_duration", true)}
            {balance && <>{th("debit", "ctr_debit", true)}{th("credit", "ctr_credit", true)}</>}
            <XTh>{t("ctr_usage")}</XTh>{th("status", "inv_status")}
          </tr></thead>
          <tbody>
            {data?.items.map((c) => (
              <Box component="tr" key={c.id} data-contract={c.number} onClick={() => setOpen(c.id)} sx={{ cursor: "pointer" }}>
                <XTd sx={{ fontFamily: "ui-monospace, monospace", whiteSpace: "nowrap", borderLeft: 4, borderLeftColor: STATUS_EDGE[c.status] }}>{c.display_number || "—"}
                  {c.platform_id && <Typography variant="caption" display="block" color="text.secondary">{c.number}</Typography>}
                  {c.source && c.source !== "flow" && <Typography variant="caption" display="block" color="text.secondary">{t("ctr_src_" + c.source as MessageKey)}</Typography>}</XTd>
                <XTd>{c.customer?.name}{c.customer?.branch_name ? ` — ${c.customer.branch_name}` : ""}{c.customer?.brand ? ` («${c.customer.brand}»)` : ""} <Typography component="span" variant="caption" sx={{ fontFamily: "ui-monospace, monospace" }}>{c.customer?.code}</Typography></XTd>
                <XTd>{districts.find((d) => d.id === c.customer?.district_id)?.name}</XTd>
                <XTd>{t(`ct_${c.type}` as MessageKey)}</XTd>
                <XTd num>{n(Math.round(c.total))}</XTd>
                <XTd sx={{ whiteSpace: "nowrap" }}>{dmy(c.valid_from)}</XTd><XTd sx={{ whiteSpace: "nowrap" }}>{dmy(c.valid_to)}</XTd>
                <XTd num>{t("ctr_days", { n: days(c.valid_from, c.valid_to) })}</XTd>
                {balance && <><XTd num sx={c.debit ? { color: "error.main", fontWeight: 600 } : undefined}>{c.debit ? n(Math.round(c.debit)) : "—"}</XTd>
                  <XTd num sx={c.credit ? { color: "success.main", fontWeight: 600 } : undefined}>{c.credit ? n(Math.round(c.credit)) : "—"}</XTd></>}
                <XTd><UsageBar c={c} /></XTd>
                <XTd><Stack spacing={0.5} alignItems="flex-start"><StatusChip status={c.status} /><AwaitChip c={c} /></Stack></XTd>
              </Box>
            ))}
            {data && !data.items.length && <tr><XTd cs={balance ? 12 : 10} sx={{ color: "text.secondary", textAlign: "center", py: 2 }}>{t("ctr_none")}</XTd></tr>}
          </tbody>
        </XTable>
        {data && <Pager total={data.total} page={page} onPage={setPage} id="ctr-pager" />}
        {balance && <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5 }}>{t("ctr_balance_hint")}</Typography>}
      </Paper>
      {open !== null && <ContractView id={open} isLegal={isLegal} isAcc={isAcc} districts={districts} startReturn={false} onClose={() => setOpen(null)}
        onChanged={load} onEdit={(id) => { setOpen(null); setWizard({ id }); }} />}
      {wizard && <ContractWizard districts={districts} contractId={wizard.id} onClose={() => setWizard(null)} onDone={load} />}
    </Stack>
  );
}

/** Toifa kartasi: fon bo'yalmaydi — chapda rangli chiziq, raqam rangli; tanlangan — ramka. */
function KpiTile({ k, label, value, color, on, onClick }: { k: string; label: string; value: string; color: string; on: boolean; onClick: () => void }) {
  return <ButtonBase onClick={onClick} focusRipple data-cat={k}
    sx={{ display: "block", textAlign: "left", p: 1.25, borderRadius: 1.5, border: 1, borderColor: on ? "primary.main" : "divider",
      borderLeft: 4, borderLeftColor: color, bgcolor: on ? (th) => alpha(th.palette.primary.main, 0.1) : "background.paper",
      outline: on ? "2px solid" : "none", outlineColor: "primary.main", "&:hover": { borderColor: "primary.main" } }}>
    <Typography sx={{ fontSize: 26, fontWeight: 800, lineHeight: 1.1, color: value === "0" ? "text.disabled" : color === "text.primary" ? undefined : color,
      fontVariantNumeric: "tabular-nums" }} data-count>{value}</Typography>
    <Typography variant="body2" color="text.secondary" sx={{ lineHeight: 1.25, mt: 0.25 }}>{label}</Typography>
  </ButtonBase>;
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
  const fnShut = useClosed();  // R2b: rol rahbari yopgan amallar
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
          {isLegal && !fnShut("legal_sign", c.customer?.district_id) && c.status === "ready" && <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} id="ctr-send-form"
            sx={{ p: 1.5, border: 2, borderColor: "primary.main", borderRadius: 1 }}>
            <TextField size="small" id="ctr-didox-id" required label={t("ctr_didox_id")} value={didoxId} sx={{ flex: 1 }}
              helperText={t("ctr_didox_id_hint")} onChange={(e) => setDidoxId(e.target.value)} />
            <Button variant="contained" disableElevation disabled={busy || didoxId.trim().length < 6} id="ctr-send"
              onClick={() => act(() => contractsApi.send(c.id, didoxId.trim()), "ctr_sent_ok")}>{t("ctr_send_didox")}</Button>
          </Stack>}
          {isLegal && !fnShut("legal_sign", c.customer?.district_id) && c.status === "sent" && c.didox_auto === false && <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} id="ctr-mark-form"
            sx={{ p: 1.5, border: 1, borderColor: "divider", borderRadius: 1 }}>
            <TextField size="small" type="date" label={t("signed_on")} value={markOn} InputLabelProps={{ shrink: true }}
              inputProps={{ max: new Date().toISOString().slice(0, 10) }} onChange={(e) => setMarkOn(e.target.value)} />
            <Button variant="outlined" disabled={busy || !markOn} id="ctr-mark-signed"
              onClick={() => act(() => contractsApi.markSigned(c.id, markOn), "ctr_marked_ok")}>{t("ctr_mark_signed")}</Button>
          </Stack>}
          {((isLegal && (c.status === "ready" || c.status === "sent") && fnShut("legal_sign", c.customer?.district_id))
            || (isAcc && (c.status === "review" || c.status === "signed") && fnShut("acc_contract_review", c.customer?.district_id))) &&
            <Alert severity="info">{t("fn_action_closed", { reason: (fnShut("legal_sign", c.customer?.district_id) ?? fnShut("acc_contract_review", c.customer?.district_id))! })}</Alert>}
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
          {isLegal && cu && !fnShut("legal_links", cu.district_id) && <LinksBlock c={c} districts={districts} reload={() => contractsApi.get(c.id).then(setC).catch(fail)} />}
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
        {isAcc && !fnShut("acc_contract_review", c.customer?.district_id) && c.status === "review" && ret === null && <>
          <Button id="ctr-return" color="error" variant="outlined" startIcon={<UndoIcon />} onClick={() => setRet("")} disabled={busy}>{t("ctr_return")}</Button>
          <Button id="ctr-review-ok" variant="contained" disableElevation startIcon={<CheckIcon />} disabled={busy}
            onClick={() => act(() => contractsApi.reviewOk(c.id), "ctr_review_ok_done")}>{t("ctr_review_ok")}</Button>
        </>}
        {isAcc && !fnShut("acc_contract_review", c.customer?.district_id) && c.status === "review" && ret !== null && <>
          <Button onClick={() => setRet(null)} disabled={busy}>{t("cancel")}</Button>
          <Button id="ctr-return-send" color="error" variant="contained" disableElevation disabled={busy || ret.trim().length < 3}
            onClick={() => act(() => contractsApi.returnBack(c.id, ret.trim()), "ctr_returned_ok")}>{t("ctr_return_send")}</Button>
        </>}
        {isAcc && !fnShut("acc_contract_review", c.customer?.district_id) && c.status === "signed" && (ret === null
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

const LINK_NOTE_MIN = 10;
/** Mavjud shartnomalar uchun filial va bozor (2026-12-21): shartnoma har qanday holatda — o'zgarmaydi, faqat korxona bozori /
 * bosh tashkiloti; har amalda izoh ≥10. Bozordan chiqarilsa joylashuv «kutilmoqda» (GPS qayta tasdiqlaydi). */
function LinksBlock({ c, districts, reload }: { c: ContractItem; districts: RefData["districts"]; reload: () => void }) {
  const { t, tErr } = useI18n();
  const cu = c.customer!;
  const [sites, setSites] = useState<Site[]>([]);
  const [mode, setMode] = useState<null | "site" | "site_out" | "parent" | "parent_out">(null);
  const [siteId, setSiteId] = useState<number | "">("");
  const [stir, setStir] = useState("");
  const [head, setHead] = useState<{ name: string; is_branch: boolean } | null | "none">(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { sitesApi.list(cu.district_id).then(setSites).catch(() => setSites([])); }, [cu.district_id]);
  useEffect(() => {
    setHead(null);
    if (!/^(\d{9}|\d{14})$/.test(stir)) return;
    contractsApi.head(stir).then((h) => setHead(h)).catch(() => setHead("none"));
  }, [stir]);
  const site = sites.find((x) => x.id === cu.site_id);
  const isMarket = !!site && site.customer_id === cu.id;  // T1c: shartnoma bozorning o'zi bilan
  const free = sites.filter((x) => x.customer_id == null);  // GPS chizgan, shartnomasi hali ko'rsatilmagan bozorlar
  const [openSite, setOpenSite] = useState(false);
  const [marketId, setMarketId] = useState<number | "new">("new");
  const loadSites = () => sitesApi.list(cu.district_id).then(setSites).catch(() => setSites([]));
  const openMarket = async () => {
    setBusy(true);
    try { await contractsApi.openMarket(cu.id, marketId === "new" ? null : marketId); toast(t("mk_opened"), "success"); await loadSites(); reload(); }
    catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  const canParent = !cu.parent_id && !cu.stir && !cu.pinfl;  // o'z STIRi bor korxona — alohida kontragent
  const close = () => { setMode(null); setNote(""); setSiteId(""); setStir(""); };
  const ok = note.trim().length >= LINK_NOTE_MIN && (mode !== "site" || siteId !== "")
    && (mode !== "parent" || (head !== null && head !== "none" && !head.is_branch));
  const go = async () => {
    setBusy(true);
    try {
      if (mode === "site" || mode === "site_out") await contractsApi.linkSite(cu.id, mode === "site" ? Number(siteId) : null, note.trim());
      else await contractsApi.linkParent(cu.id, mode === "parent" ? stir : null, note.trim());
      toast(t(`lnk_done_${mode}` as MessageKey), "success"); close(); reload();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  return (
    <Box id="ctr-links" sx={{ p: 1.5, border: 1, borderColor: "divider", borderRadius: 1 }}>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={2} alignItems={{ sm: "center" }} flexWrap="wrap" useFlexGap>
        <Box sx={{ flex: 1, minWidth: 200 }}>
          <Typography variant="caption" color="text.secondary">{t("site_pick")}</Typography>
          <Typography variant="body2" id="lnk-site">{site?.name ?? (cu.site_id ? `#${cu.site_id}` : t("lnk_no_site"))}</Typography>
        </Box>
        {isMarket ? <Button size="small" variant="outlined" id="mk-members" onClick={() => setOpenSite(true)}>{t("mk_members_btn", { n: site.customers })}</Button>
          : cu.site_id ? <Button size="small" color="warning" id="lnk-site-out" onClick={() => setMode("site_out")}>{t("lnk_site_out")}</Button>
          : <Button size="small" id="lnk-site-in" disabled={!sites.length} onClick={() => setMode("site")}>{t(sites.length ? "lnk_site_in" : "site_pick_none")}</Button>}
        <Box sx={{ flex: 1, minWidth: 200 }}>
          <Typography variant="caption" color="text.secondary">{t("lnk_head")}</Typography>
          <Typography variant="body2" id="lnk-head">{cu.parent_id ? `${cu.name} → ${cu.branch_name}` : t("lnk_no_head")}</Typography>
        </Box>
        {cu.parent_id ? <Button size="small" color="warning" id="lnk-parent-out" onClick={() => setMode("parent_out")}>{t("lnk_parent_out")}</Button>
          : canParent && <Button size="small" id="lnk-parent-in" onClick={() => setMode("parent")}>{t("lnk_parent_in")}</Button>}
      </Stack>
      {isMarket && <Alert severity={site.status === "pending" ? "warning" : "success"} variant="outlined" sx={{ mt: 1.5 }} id="mk-state">
        {t(site.status === "pending" ? "mk_state_pending" : "mk_state_ok")}</Alert>}
      {!cu.site_id && !mode && <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} alignItems={{ sm: "center" }} sx={{ mt: 1.5 }} id="mk-open">
        <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>{t("mk_open_hint")}</Typography>
        {free.length > 0 && <TextField select size="small" label={t("site_pick")} value={marketId} sx={{ minWidth: 200 }}
          onChange={(e) => setMarketId(e.target.value === "new" ? "new" : Number(e.target.value))}>
          <MenuItem value="new">{t("mk_new")}</MenuItem>
          {free.map((x) => <MenuItem key={x.id} value={x.id}>{x.name}</MenuItem>)}
        </TextField>}
        <Button size="small" variant="outlined" id="mk-open-btn" disabled={busy} onClick={openMarket}>{t("mk_open_btn")}</Button>
      </Stack>}
      {openSite && site && <SiteDialog site={site} districtId={cu.district_id} districts={districts} canEdit={false} legal
        onClose={() => { setOpenSite(false); loadSites(); reload(); }} onSaved={() => undefined} />}
      {mode && <Stack spacing={1.5} sx={{ mt: 1.5 }} id="lnk-form">
        <Typography variant="subtitle2">{t(`lnk_title_${mode}` as MessageKey)}</Typography>
        {mode === "site" && <TextField select size="small" id="lnk-site-pick" label={t("site_pick")} value={siteId}
          onChange={(e) => setSiteId(Number(e.target.value))}>
          {sites.map((x) => <MenuItem key={x.id} value={x.id}>{x.name}</MenuItem>)}
        </TextField>}
        {mode === "site" && <Typography variant="caption" color="text.secondary">{t("site_loc_from")}</Typography>}
        {mode === "site_out" && <Alert severity="warning" variant="outlined">{t("lnk_site_out_hint")}</Alert>}
        {mode === "parent" && <>
          <TextField size="small" id="lnk-stir" label={t("lnk_head_stir")} value={stir}
            onChange={(e) => setStir(e.target.value.replace(/\D/g, "").slice(0, 14))} />
          {head === "none" && <Typography variant="body2" color="error">{t("lnk_head_none")}</Typography>}
          {head && head !== "none" && <Typography variant="body2" color={head.is_branch ? "error" : "success.main"} id="lnk-head-name">
            {head.is_branch ? t("err_head_is_branch") : head.name}</Typography>}
          <Typography variant="caption" color="text.secondary">{t("lnk_parent_hint")}</Typography>
        </>}
        {mode === "parent_out" && <Alert severity="warning" variant="outlined">{t("lnk_parent_out_hint")}</Alert>}
        <TextField size="small" id="lnk-note" required multiline minRows={2} label={t("lnk_note")} value={note}
          helperText={t("lnk_note_min", { n: LINK_NOTE_MIN })} onChange={(e) => setNote(e.target.value)} inputProps={{ maxLength: 500 }} />
        <Stack direction="row" spacing={1} justifyContent="flex-end">
          <Button onClick={close} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation id="lnk-save" disabled={busy || !ok} onClick={go}>{t("save")}</Button>
        </Stack>
      </Stack>}
    </Box>
  );
}

/** Qog'oz imzo — istisno: sabab va izoh (B2). */
function PaperReasonNote({ c }: { c: ContractItem }) {
  const { t } = useI18n();
  if (!c.paper_reason) return null;
  return <Typography variant="body2" color="warning.main" data-paper-reason={c.paper_reason}>
    {t("ctr_paper_reason")}: <b>{t(`pr_${c.paper_reason}` as MessageKey)}</b>{c.paper_note ? ` — ${c.paper_note}` : ""}</Typography>;
}
