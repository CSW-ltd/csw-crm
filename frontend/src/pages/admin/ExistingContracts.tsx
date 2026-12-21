import { useRef, useState } from "react";
import { Alert, Box, Button, Chip, Divider, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, ToggleButton, ToggleButtonGroup,
  Typography } from "@mui/material";
import BusinessIcon from "@mui/icons-material/Business";
import PersonIcon from "@mui/icons-material/Person";
import UploadIcon from "@mui/icons-material/UploadFile";
import DownloadIcon from "@mui/icons-material/Download";
import { contractsApi, type ImportKind } from "@/api/endpoints";
import { STAGE } from "@/components/Stage";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { confirmDialog, toast } from "@/lib/alerts";
import type { ExistingImportResult, FixDistrictsResult } from "@/types";
import { saveBlob } from "./ContractWizard";

const n = (v: number) => v.toLocaleString("ru-RU");

/** Excel orqali ko'plab mavjud shartnomani kiritish: shablon → sinov (xatolar, tumanlar kesimi) → import;
 *  I: noto'g'ri tumanga tushganlarni to'g'rilangan Excel bilan ko'chirish. */
export function ExistingImport({ fail, onDone }: { fail: (e: unknown) => void; onDone: () => void }) {
  const { t } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [res, setRes] = useState<ExistingImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState<ImportKind>("legal");
  const ref = useRef<HTMLInputElement>(null);
  const se = kind === "self_employed";
  const run = async (dry: boolean) => {
    if (!file) return;
    if (!dry && res) {
      const list = (res.by_district ?? []).map((x) => `${x.district} — ${n(x.count)}`).join("\n");
      if (!await confirmDialog(t("ex_confirm_title"), t("ex_run", { n: res.ok }), t("cancel"),
        list + (res.one_district_warn ? `\n\n${t("ex_one_district_warn")}` : ""), !!res.one_district_warn)) return;
    }
    setBusy(true);
    try {
      const r = await contractsApi.importExisting(file, dry, kind);
      setRes(r);
      if (!dry) { toast(t("ex_imported", { n: r.created }), "success"); onDone(); }
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <Stack spacing={2} id="ex-import">
      <ToggleButtonGroup exclusive size="small" color="primary" value={kind} id="ex-kind"
        onChange={(_, v: ImportKind | null) => { if (v) { setKind(v); setFile(null); setRes(null); if (ref.current) ref.current.value = ""; } }}>
        <ToggleButton value="legal" id="ex-kind-legal"><BusinessIcon fontSize="small" sx={{ mr: 0.75 }} />{t("ex_kind_legal")}</ToggleButton>
        <ToggleButton value="self_employed" id="ex-kind-se"><PersonIcon fontSize="small" sx={{ mr: 0.75 }} />{t("ex_kind_se")}</ToggleButton>
      </ToggleButtonGroup>
      <Alert severity="info" variant="outlined">{t(se ? "ex_import_hint_se" : "ex_import_hint")}</Alert>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
        <Button variant="outlined" startIcon={<DownloadIcon />} id="ex-template"
          onClick={() => contractsApi.existingTemplate(kind).then((b) => saveBlob(b, se ? "ozini_ozi_band_shablon.xlsx" : "mavjud_shartnomalar_shablon.xlsx")).catch(fail)}>
          {t(se ? "ex_template_se" : "ex_template")}</Button>
        <input ref={ref} type="file" hidden accept=".xlsx,.xls,.csv" id="ex-file" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setRes(null); }} />
        <Button variant="outlined" startIcon={<UploadIcon />} onClick={() => ref.current?.click()}>{file ? file.name : t("ex_choose_file")}</Button>
        <Button id="ex-dry" variant="contained" disableElevation disabled={!file || busy} onClick={() => run(true)}>{t("ex_dry")}</Button>
      </Stack>
      {res && <Paper variant="outlined" sx={{ p: 2 }}>
        <Typography data-ex-summary>{t("ex_summary", { ok: res.ok, err: res.errors.length, total: res.total })}</Typography>
        {(res.by_district?.length ?? 0) > 0 && <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" alignItems="center" sx={{ mt: 1 }} id="ex-by-district">
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{t("ex_by_district")}:</Typography>
          {res.by_district!.map((x) => <Chip key={x.district_id} size="small" variant="outlined" color="primary" label={`${x.district} — ${n(x.count)}`} />)}
        </Stack>}
        {!!res.branches && <Typography variant="body2" sx={{ mt: 1 }} id="ex-branches">{t("ex_branch_rows", { n: res.branches, rows: res.branch_rows ?? 0 })}</Typography>}
        {res.one_district_warn && <Alert severity="warning" sx={{ mt: 1 }} id="ex-one-district">{t("ex_one_district_warn")}</Alert>}
        {res.errors.length > 0 && <Table size="small" sx={{ mt: 1 }}>
          <TableHead><TableRow><TableCell>{t("ex_line")}</TableCell><TableCell>{t("ex_value")}</TableCell><TableCell>{t("ex_error")}</TableCell></TableRow></TableHead>
          <TableBody>{res.errors.slice(0, 200).map((e, i) => <TableRow key={i} data-ex-error={e.error}><TableCell>{e.line}</TableCell><TableCell>{e.value}</TableCell>
            <TableCell>{t(`exe_${e.error}` as MessageKey, { field: e.field ? t(`fld_${e.field}` as MessageKey) : "", max: e.max ?? "", line: e.other_line ?? "" })}</TableCell></TableRow>)}</TableBody>
        </Table>}
        {(res.warnings?.length ?? 0) > 0 && <>
          <Typography variant="body2" sx={{ mt: 1.5, fontWeight: 600 }}>{t("ex_warnings", { n: res.warnings_total ?? res.warnings!.length })}</Typography>
          <Table size="small" id="ex-warnings">
            <TableBody>{res.warnings!.slice(0, 100).map((w, i) => <TableRow key={i}><TableCell sx={{ width: 70 }}>{w.line}</TableCell><TableCell>{w.value}</TableCell>
              <TableCell>{t("ex_w_address", { district: w.district, other: w.other })}</TableCell></TableRow>)}</TableBody>
          </Table></>}
        {res.dry_run && res.ok > 0 && <Button id="ex-run" sx={{ mt: 1.5, bgcolor: STAGE.green.bg, "&:hover": { bgcolor: STAGE.green.border } }} variant="contained"
          disableElevation disabled={busy} onClick={() => run(false)}>{t("ex_run", { n: res.ok })}</Button>}
      </Paper>}
      <Divider />
      <FixDistricts fail={fail} onDone={onDone} />
    </Stack>
  );
}

/** I: noto'g'ri tumanga tushgan import shartnomalari — «Tuman / shahar» ustuni to'g'rilangan o'sha Excel bilan ko'chirish. */
function FixDistricts({ fail, onDone }: { fail: (e: unknown) => void; onDone: () => void }) {
  const { t } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [res, setRes] = useState<FixDistrictsResult | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLInputElement>(null);
  const run = async (dry: boolean) => {
    if (!file) return;
    setBusy(true);
    try {
      const r = await contractsApi.fixDistricts(file, dry, dry ? undefined : reason.trim());
      setRes(r);
      if (!dry) { toast(t("fx_done", { n: r.contracts }), "success"); onDone(); setReason(""); }
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <Box id="ex-fix">
      <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{t("fx_title")}</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{t("fx_hint")}</Typography>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
        <input ref={ref} type="file" hidden accept=".xlsx,.xls,.csv" id="fx-file" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setRes(null); }} />
        <Button variant="outlined" startIcon={<UploadIcon />} onClick={() => ref.current?.click()}>{file ? file.name : t("ex_choose_file")}</Button>
        <Button id="fx-dry" variant="contained" disableElevation disabled={!file || busy} onClick={() => run(true)}>{t("ex_dry")}</Button>
      </Stack>
      {res && <Paper variant="outlined" sx={{ p: 2, mt: 1.5 }}>
        <Typography data-fx-summary>{t("fx_summary", { n: res.contracts, c: res.customers, err: res.errors_total })}</Typography>
        {res.moves.map((m, i) => <Typography key={i} variant="body2">• {m.from} → <b>{m.to}</b>: {n(m.count)}</Typography>)}
        {res.errors.length > 0 && <Table size="small" sx={{ mt: 1 }}>
          <TableHead><TableRow><TableCell>{t("ex_line")}</TableCell><TableCell>{t("ex_value")}</TableCell><TableCell>{t("ex_error")}</TableCell></TableRow></TableHead>
          <TableBody>{res.errors.slice(0, 200).map((e, i) => <TableRow key={i} data-fx-error={e.error}><TableCell>{e.line}</TableCell><TableCell>{e.value}</TableCell>
            <TableCell>{t(`exe_${e.error}` as MessageKey)}</TableCell></TableRow>)}</TableBody>
        </Table>}
        {res.dry_run && res.contracts > 0 && <Stack direction={{ xs: "column", sm: "row" }} spacing={1} sx={{ mt: 1.5 }} alignItems="flex-start">
          <TextField size="small" label={t("fx_reason")} value={reason} onChange={(e) => setReason(e.target.value)} sx={{ minWidth: 360 }} id="fx-reason"
            helperText={t("fx_reason_hint")} />
          <Button id="fx-run" variant="contained" color="warning" disableElevation disabled={busy || reason.trim().length < 10}
            onClick={() => run(false)}>{t("fx_run", { n: res.contracts })}</Button>
        </Stack>}
      </Paper>}
    </Box>
  );
}
