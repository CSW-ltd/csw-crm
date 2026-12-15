import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Paper, Stack, Table,
  TableBody, TableCell, TableHead, TableRow, TextField, Tooltip, Typography } from "@mui/material";
import UploadIcon from "@mui/icons-material/UploadFile";
import HistoryIcon from "@mui/icons-material/History";
import { registryApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, sortRows, useList } from "@/components/ListTools";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { confirmDialog, toast } from "@/lib/alerts";
import type { District, RegBatch, RegDistrict, RegField, RegMapping, RegPreview, RegSheet } from "@/types";

/**
 * Admin › Sozlamalar › «Korxonalar reestri» (S1c): tumanlar bo'yicha holat, fayl yuklash → tekshiruv (varaq → tuman, rejim,
 * kerak bo'lsa ustunlarni qo'lda moslash) → import. Haqiqiy reestr faqat prod'da; test serverda — docs/samples/reestr-namuna.xlsx.
 */
const MAP_FIELDS: RegField[] = ["stir", "name", "oked", "sector", "address", "phone", "director", "idle_date", "liq_date"];
type Plan = { on: boolean; district: number | ""; mode: "merge" | "replace" };
const dt = (iso: string) => new Date(iso + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
const n = (v: number) => v.toLocaleString("ru-RU");

export function RegistryPanel({ districts }: { districts: District[] }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [rows, setRows] = useState<RegDistrict[] | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [prev, setPrev] = useState<RegPreview | null>(null);
  const [plans, setPlans] = useState<Record<number, Plan>>({});
  const [mapping, setMapping] = useState<Record<string, RegMapping>>({});
  const [busy, setBusy] = useState<"" | "check" | "import">("");
  const [history, setHistory] = useState<{ d: RegDistrict | null; items: RegBatch[] } | null>(null);
  const dn = (id: number) => districts.find((d) => d.id === id)?.name;
  const pgH = useList(history?.items, { cols: { reg_h_at: (b) => b.at, st3_district: (b) => dn(b.district_id), reg_h_file: (b) => b.file_name, reg_h_mode: (b) => b.mode,
    reg_h_rows: (b) => b.rows, reg_h_added: (b) => b.added, reg_h_updated: (b) => b.updated, reg_h_removed: (b) => b.removed, reg_h_liq: (b) => b.liquidated,
    reg_h_err: (b) => b.errors + b.duplicates, reg_h_by: (b) => b.by, reg_h_live: (b) => (b.deleted_at ? null : b.live) },
    text: (b) => [b.file_name, b.sheet, dn(b.district_id), b.by], reset: history?.d?.district_id });
  const ov = useList(rows, { cols: {}, text: (r) => [r.name, r.soato] });  // tumanlar — sahifalanmaydi, faqat qidiruv va tartib
  const srt = ov.s;
  const ovRows = sortRows(ov.shown, srt.sort, { name: (r) => r.name, soato: (r) => r.soato, foreign: (r) => r.foreign, active: (r) => r.active, idle: (r) => r.idle,
    oked: (r) => r.with_oked, contracts: (r) => r.from_contracts, last: (r) => r.last?.at });
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(() => { registryApi.overview().then(setRows).catch(fail); }, [fail]);
  useEffect(load, [load]);

  const check = async (f: File, m: Record<string, RegMapping>) => {
    setBusy("check");
    try {
      const p = await registryApi.preview(f, m);
      setPrev(p);
      setPlans((old) => Object.fromEntries(p.sheets.map((s) => [s.index, old[s.index]
        ? { ...old[s.index], on: old[s.index].on || (s.recognized && !!m[String(s.index)]) }
        : { on: s.recognized && s.valid > 0, district: s.suggested_district_id ?? "", mode: "merge" as const }])));
    } catch (e) { fail(e); } finally { setBusy(""); }
  };
  const pick = (f: File | undefined) => {
    if (!f) return;
    setFile(f); setMapping({}); setPlans({}); setPrev(null);
    void check(f, {});
  };
  const close = () => { setFile(null); setPrev(null); setPlans({}); setMapping({}); if (input.current) input.current.value = ""; };

  const chosen = prev ? prev.sheets.filter((s) => plans[s.index]?.on) : [];
  const missing = chosen.some((s) => plans[s.index].district === "" || !s.recognized);
  const twice = new Set(chosen.map((s) => plans[s.index].district)).size !== chosen.length;
  const doImport = async () => {
    if (!file || !prev || !chosen.length) return;
    const replace = chosen.filter((s) => plans[s.index].mode === "replace");
    const list = chosen.map((s) => `${s.title} → ${districts.find((d) => d.id === plans[s.index].district)?.name ?? ""} (${t(`reg_mode_${plans[s.index].mode}` as MessageKey)})`).join("\n");
    const ok = await confirmDialog(t("reg_confirm_title"), t("reg_import"), t("cancel"), list + (replace.length ? `\n\n${t("reg_replace_warn")}` : ""), replace.length > 0);
    if (!ok) return;
    setBusy("import");
    try {
      const { batches: res, skipped_other } = await registryApi.import(file, chosen.map((s) => ({ sheet: s.index, district_id: plans[s.index].district as number, mode: plans[s.index].mode })), mapping);
      toast(t("reg_done", { added: n(res.reduce((a, b) => a + b.added, 0)), updated: n(res.reduce((a, b) => a + b.updated, 0)), removed: n(res.reduce((a, b) => a + b.removed, 0)) }),
        "success", { description: [new Set(res.map((b) => b.district_id)).size > 1 ? t("reg_routed", { n: new Set(res.map((b) => b.district_id)).size }) : "",
          skipped_other ? t("reg_skipped_other", { n: n(skipped_other) }) : ""].filter(Boolean).join(" · ") || undefined });
      close(); load();
    } catch (e) { fail(e); } finally { setBusy(""); }
  };

  const openHistory = (d: RegDistrict | null) => registryApi.batches(d?.district_id).then((items) => setHistory({ d, items })).catch(fail);
  const delBatch = async (b: RegBatch) => {
    const dn = districts.find((d) => d.id === b.district_id)?.name ?? "";
    if (!await confirmDialog(t("reg_del_title"), t("reg_del_btn"), t("cancel"), t("reg_del_text", { district: dn, file: `${b.file_name} / ${b.sheet}`, n: n(b.live ?? 0) }))) return;
    try {
      const r = await registryApi.deleteBatch(b.id);
      toast(t("reg_del_done", { n: n(r.deleted_rows) }));
      load(); void openHistory(history?.d ?? null);
    } catch (e) { fail(e); }
  };
  const moveForeign = async (r: RegDistrict) => {
    if (!await confirmDialog(t("reg_move_title", { district: r.name }), t("reg_move_btn"), t("cancel"), t("reg_move_text", { n: n(r.foreign ?? 0), soato: r.soato ?? "" }))) return;
    try {
      const x = await registryApi.moveForeign(r.district_id);
      toast(t("reg_move_done", { moved: n(x.moved), dropped: n(x.dropped) }));
      load();
    } catch (e) { fail(e); }
  };
  const saveSoato = async (r: RegDistrict, v: string) => {
    const val = v.replace(/\D/g, "");
    if ((val || null) === (r.soato ?? null)) return;
    if (val && val.length !== 7) { toast(t("reg_soato_bad"), "error"); return; }
    try { await registryApi.setSoato(r.district_id, val || null); toast(t("saved")); load(); } catch (e) { fail(e); }
  };

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="registry">
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{t("reg_title")}</Typography>
        <Button startIcon={<HistoryIcon />} onClick={() => openHistory(null)}>{t("reg_history")}</Button>
        <Button variant="contained" startIcon={busy === "check" ? <CircularProgress size={16} color="inherit" /> : <UploadIcon />} disabled={!!busy}
          onClick={() => input.current?.click()} id="registry-upload">{t("reg_upload")}</Button>
        <input ref={input} type="file" hidden accept=".xlsx,.xls,.csv" onChange={(e) => pick(e.target.files?.[0])} />
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("reg_hint")}</Typography>
      <Box sx={{ mb: 1 }}>{ov.search}</Box>
      {!rows ? <CircularProgress size={20} /> : <Table size="small" id="registry-districts" sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
        <TableHead><TableRow><TableCell><SortLabel s={srt} k="name">{t("st3_district")}</SortLabel></TableCell>
          <TableCell><Tooltip title={t("reg_soato_hint")}><span><SortLabel s={srt} k="soato">SOATO</SortLabel></span></Tooltip></TableCell>
          <TableCell><Tooltip title={t("reg_foreign_hint")}><span><SortLabel s={srt} k="foreign">{t("reg_foreign")}</SortLabel></span></Tooltip></TableCell>
          <TableCell align="right"><SortLabel s={srt} k="active">{t("reg_active")}</SortLabel></TableCell>
          <TableCell align="right"><SortLabel s={srt} k="idle">{t("reg_idle")}</SortLabel></TableCell><TableCell align="right"><SortLabel s={srt} k="oked">{t("reg_with_oked")}</SortLabel></TableCell>
          <TableCell align="right"><Tooltip title={t("reg_from_contracts_hint")}><span><SortLabel s={srt} k="contracts">{t("reg_from_contracts")}</SortLabel></span></Tooltip></TableCell>
          <TableCell><SortLabel s={srt} k="last">{t("reg_last")}</SortLabel></TableCell></TableRow></TableHead>
        <TableBody>{ovRows.map((r) => <TableRow key={r.district_id} hover sx={{ cursor: r.last ? "pointer" : undefined }} data-row={r.name}
          onClick={() => r.last && openHistory(r)}>
          <TableCell sx={{ fontWeight: 600 }}>{r.name}</TableCell>
          <TableCell onClick={(e) => e.stopPropagation()}>
            <TextField key={`${r.district_id}-${r.soato ?? ""}`} size="small" defaultValue={r.soato ?? ""} placeholder="1722401" variant="standard"
              slotProps={{ htmlInput: { inputMode: "numeric", maxLength: 7, "data-soato": r.name, style: { fontFamily: "monospace", width: 72 } } }}
              onBlur={(e) => saveSoato(r, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
          </TableCell>
          <TableCell onClick={(e) => e.stopPropagation()}>{r.foreign ? <Button size="small" color="warning" variant="outlined"
            data-move={r.name} onClick={() => moveForeign(r)}>{t("reg_foreign_btn", { n: n(r.foreign) })}</Button> : "—"}</TableCell>
          <TableCell align="right" sx={{ fontFamily: "monospace" }}>{r.active ? n(r.active) : "—"}</TableCell>
          <TableCell align="right" sx={{ fontFamily: "monospace" }}>{r.idle ? n(r.idle) : "—"}</TableCell>
          <TableCell align="right" sx={{ fontFamily: "monospace" }}>{r.with_oked ? n(r.with_oked) : "—"}</TableCell>
          <TableCell align="right" sx={{ fontFamily: "monospace" }}>{r.from_contracts ? n(r.from_contracts) : "—"}</TableCell>
          <TableCell>{r.last ? <Typography variant="body2">{dt(r.last.at)} · {r.last.by ?? "—"} · <Box component="span" sx={{ color: "text.secondary" }}>{r.last.file_name}</Box></Typography>
            : <Chip size="small" label={t("reg_not_loaded")} variant="outlined" />}</TableCell>
        </TableRow>)}</TableBody>
      </Table>}

      {/* tekshiruv oynasi */}
      <Dialog open={!!file} onClose={() => !busy && close()} maxWidth="lg" fullWidth>
        <DialogTitle>{t("reg_check_title")}: {file?.name}</DialogTitle>
        <DialogContent dividers>
          {!prev ? <Stack direction="row" spacing={1.5} alignItems="center"><CircularProgress size={22} /><Typography>{t("reg_checking")}</Typography></Stack>
            : <Stack spacing={1.5}>
              {prev.sheets.map((s) => <SheetCard key={s.index} s={s} plan={plans[s.index]} districts={districts} busy={!!busy} soatoOf={prev.district_soato ?? {}}
                setPlan={(p) => setPlans((o) => ({ ...o, [s.index]: { ...o[s.index], ...p } }))}
                onMap={(m) => { const next = { ...mapping, [String(s.index)]: m }; setMapping(next); if (file) void check(file, next); }} />)}
              {twice && <Alert severity="error">{t("err_sheet_district_twice")}</Alert>}
            </Stack>}
        </DialogContent>
        <DialogActions>
          <Typography variant="body2" color="text.secondary" sx={{ flex: 1, pl: 1 }}>
            {prev && t("reg_selected", { n: chosen.length, rows: n(chosen.reduce((a, s) => a + s.valid, 0)) })}</Typography>
          <Button onClick={close} disabled={!!busy}>{t("cancel")}</Button>
          <Button variant="contained" onClick={doImport} disabled={!!busy || !chosen.length || missing || twice} id="registry-import"
            startIcon={busy === "import" ? <CircularProgress size={16} color="inherit" /> : undefined}>{t("reg_import")}</Button>
        </DialogActions>
      </Dialog>

      {/* yuklashlar tarixi */}
      <Dialog open={!!history} onClose={() => setHistory(null)} maxWidth="lg" fullWidth>
        <DialogTitle>{t("reg_history")}{history?.d ? `: ${history.d.name}` : ""}</DialogTitle>
        <DialogContent dividers>
          {!history?.items.length ? <Typography color="text.secondary">{t("st3_empty")}</Typography> :
            <><Box sx={{ mb: 1 }}>{pgH.search}</Box><Table size="small" sx={{ "& th": { fontWeight: 700 } }}><TableHead><TableRow>
              {["reg_h_at", "st3_district", "reg_h_file", "reg_h_mode", "reg_h_rows", "reg_h_added", "reg_h_updated", "reg_h_removed", "reg_h_liq", "reg_h_err", "reg_h_by", "reg_h_live", ""]
                .map((k) => <TableCell key={k}>{k ? <SortLabel s={pgH.s} k={k}>{t(k as MessageKey)}</SortLabel> : ""}</TableCell>)}</TableRow></TableHead>
              <TableBody>{pgH.rows.map((b) => <TableRow key={b.id} data-batch={b.id} sx={b.deleted_at ? { opacity: 0.55 } : undefined}>
                <TableCell>{dt(b.at)}</TableCell><TableCell>{districts.find((d) => d.id === b.district_id)?.name ?? b.district_id}</TableCell>
                <TableCell>{b.file_name}<Box component="span" sx={{ color: "text.secondary" }}> / {b.sheet}</Box></TableCell>
                <TableCell>{t(`reg_mode_${b.mode}` as MessageKey)}</TableCell>
                {[b.rows, b.added, b.updated, b.removed, b.liquidated, b.errors + b.duplicates].map((v, i) => <TableCell key={i} sx={{ fontFamily: "monospace" }}>{n(v)}</TableCell>)}
                <TableCell>{b.by ?? "—"}</TableCell>
                <TableCell sx={{ fontFamily: "monospace" }}>{b.deleted_at ? "—" : n(b.live ?? 0)}</TableCell>
                <TableCell>{b.deleted_at
                  ? <Chip size="small" label={t("reg_deleted", { n: n(b.deleted_rows ?? 0), at: dt(b.deleted_at) })} />
                  : <Button size="small" color="error" onClick={() => delBatch(b)} data-del={b.id}>{t("reg_del_btn")}</Button>}</TableCell>
              </TableRow>)}</TableBody></Table></>}{pgH.pager}
        </DialogContent>
        <DialogActions><Button onClick={() => setHistory(null)}>{t("close")}</Button></DialogActions>
      </Dialog>
    </Paper>
  );
}

function SheetCard({ s, plan, districts, busy, setPlan, onMap, soatoOf }: { s: RegSheet; plan?: Plan; districts: District[]; busy: boolean;
  setPlan: (p: Partial<Plan>) => void; onMap: (m: RegMapping) => void; soatoOf: Record<string, string> }) {
  const { t } = useI18n();
  const [mapOpen, setMapOpen] = useState(false);
  const [hr, setHr] = useState(1);
  const [cols, setCols] = useState<Partial<Record<RegField, number>>>(() => Object.fromEntries(s.columns.filter((c) => c.field).map((c) => [c.field, c.index])));
  if (!plan) return null;
  const stat = (k: string, v: number, color?: "error" | "warning" | "success") => v > 0 &&
    <Chip size="small" variant="outlined" color={color} label={`${t(k as MessageKey)}: ${v.toLocaleString("ru-RU")}`} />;
  const heads = s.recognized ? null : (s.head[hr - 1] ?? []);
  return (
    <Paper variant="outlined" sx={{ p: 1.5, opacity: plan.on ? 1 : 0.7 }} data-sheet={s.title}>
      <Stack direction="row" alignItems="center" spacing={1} useFlexGap flexWrap="wrap">
        <Checkbox checked={plan.on} disabled={!s.recognized || busy} onChange={(e) => setPlan({ on: e.target.checked })} sx={{ ml: -1 }} />
        <Typography sx={{ fontWeight: 700, minWidth: 140 }}>{s.title}</Typography>
        {s.recognized ? <Chip size="small" color="success" label={t("reg_header_at", { n: s.header_row ?? 1 })} />
          : <Chip size="small" color="warning" label={t("reg_not_recognized")} />}
        <Box sx={{ flex: 1 }} />
        <TextField select size="small" label={t("st3_district")} value={plan.district === "" ? "" : String(plan.district)} sx={{ minWidth: 200 }}
          disabled={!plan.on || busy} onChange={(e) => setPlan({ district: e.target.value === "" ? "" : Number(e.target.value) })}>
          <MenuItem value="">—</MenuItem>
          {districts.map((d) => <MenuItem key={d.id} value={String(d.id)}>{d.name}</MenuItem>)}
        </TextField>
        <TextField select size="small" label={t("reg_mode")} value={plan.mode} sx={{ minWidth: 190 }} disabled={!plan.on || busy}
          onChange={(e) => setPlan({ mode: e.target.value as Plan["mode"] })}>
          <MenuItem value="merge">{t("reg_mode_merge")}</MenuItem>
          <MenuItem value="replace">{t("reg_mode_replace")}</MenuItem>
        </TextField>
        <Button size="small" onClick={() => setMapOpen((o) => !o)} disabled={busy}>{t("reg_map")}</Button>
      </Stack>
      {s.recognized && <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" sx={{ mt: 1 }}>
        <Chip size="small" label={`${t("reg_rows")}: ${s.rows.toLocaleString("ru-RU")}`} />
        {stat("reg_valid", s.valid, "success")}{stat("reg_errors", s.errors, "error")}{stat("reg_dups", s.duplicates, "warning")}
        {stat("reg_liq", s.liquidated)}{stat("reg_idle", s.idle)}{stat("reg_with_oked", s.with_oked)}{stat("reg_with_sector", s.with_sector)}
      </Stack>}
      {s.recognized && s.soato && (s.soato.by_district.length > 1 || s.soato.unknown > 0
        || (s.soato.by_district.length === 1 && plan.district !== "" && s.soato.by_district[0].district_id !== plan.district)) &&
        <Alert severity="info" sx={{ mt: 1, py: 0 }} data-split={s.title}>
          {t("reg_split", { list: s.soato.by_district.map((x) => `${districts.find((d) => d.id === x.district_id)?.name ?? x.district_id} — ${x.count.toLocaleString("ru-RU")}`).join(" · ") || "—" })}
          {s.soato.no_soato > 0 && <> · {t("reg_split_none", { n: s.soato.no_soato.toLocaleString("ru-RU") })}</>}
          {s.soato.unknown > 0 && <> · {t(plan.district !== "" && soatoOf[String(plan.district)] ? "reg_split_unknown_skip" : "reg_split_unknown_keep",
            { n: s.soato.unknown.toLocaleString("ru-RU") })}</>}
        </Alert>}
      {s.recognized && s.errors > 0 && <Typography variant="caption" color="text.secondary">{t("reg_error_rows", { rows: s.error_rows.join(", ") + (s.errors > s.error_rows.length ? "…" : "") })}</Typography>}
      {s.recognized && <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 0.5 }}>
        {t("reg_columns")}: {s.columns.filter((c) => c.field).map((c) => `${c.header} → ${t(`reg_f_${c.field}` as MessageKey)}`).join(" · ")}</Typography>}
      {!s.recognized && !mapOpen && s.head.length > 0 && <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{t("reg_need_map")}</Typography>}
      {mapOpen && <Box sx={{ mt: 1.5, p: 1.5, bgcolor: "action.hover", borderRadius: 1 }}>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
          <TextField select size="small" label={t("reg_header_row")} value={hr} onChange={(e) => setHr(Number(e.target.value))} sx={{ width: 140 }}>
            {Array.from({ length: Math.max(1, s.head.length || 10) }, (_, i) => <MenuItem key={i} value={i + 1}>{i + 1}</MenuItem>)}
          </TextField>
          {MAP_FIELDS.map((f) => <TextField key={f} select size="small" label={t(`reg_f_${f}` as MessageKey)} sx={{ minWidth: 150 }}
            value={cols[f] ?? ""} onChange={(e) => setCols((c) => ({ ...c, [f]: e.target.value === "" ? undefined : Number(e.target.value) }))}>
            <MenuItem value="">—</MenuItem>
            {(heads ?? s.columns.map((c) => c.header)).map((h, i) => {
              const idx = heads ? i : s.columns[i].index;
              return <MenuItem key={idx} value={idx}>{`${colName(idx)}: ${h || "—"}`}</MenuItem>;
            })}
          </TextField>)}
          <Button variant="outlined" disabled={cols.stir == null || busy} onClick={() => onMap({ header_row: s.recognized ? (s.header_row ?? 1) : hr, cols })}>{t("reg_recheck")}</Button>
        </Stack>
      </Box>}
    </Paper>
  );
}

function colName(i: number): string {
  let s = "", x = i + 1;
  while (x > 0) { const m = (x - 1) % 26; s = String.fromCharCode(65 + m) + s; x = Math.floor((x - 1) / 26); }
  return s;
}
