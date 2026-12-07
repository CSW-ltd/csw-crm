import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Menu, MenuItem, Paper, Stack,
  Table, TableBody, TableCell, TableHead, TableRow, TextField, Tooltip, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import ArrowDownwardIcon from "@mui/icons-material/ArrowDownward";
import ArrowUpwardIcon from "@mui/icons-material/ArrowUpward";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutline";
import { providersApi, tplApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { ProviderReq, TplBlock, TplItem, TplList } from "@/types";

/**
 * Shartnoma shablonlari (B1, qaror 2026-12-07): viloyat + tur, versiyalar bilan. «Saqlash» — yangi versiya (faol);
 * imzoga yuborilgan shartnomalar o'z versiyasida qoladi. Matnda `{kalit}` o'rinbosarlari — shartnoma ma'lumotidan qo'yiladi.
 */
const TYPES = ["title", "h", "p", "pair", "table", "req", "sign"] as const;
const PH = /\{(\w+)\}/g;
type Table = { head: string[]; rows: string[][]; foot?: string[]; widths?: number[] };
type Req = { left_title: string; right_title: string; left: [string, string][]; right: [string, string][] };

function newBlock(t: string): TplBlock {
  if (t === "pair") return ["pair", "", ""];
  if (t === "table") return ["table", { head: ["№", ""], rows: [["1", ""]] }];
  if (t === "req") return ["req", { left_title: "", right_title: "", left: [["", ""]], right: [["", ""]] }];
  if (t === "sign") return ["sign"];
  return [t, ""];
}

export function ContractTemplatesPanel() {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [data, setData] = useState<TplList | null>(null);
  const [providers, setProviders] = useState<ProviderReq[]>([]);
  const [edit, setEdit] = useState<{ tpl: TplItem; version: number; blocks: TplBlock[] } | null>(null);
  const [create, setCreate] = useState(false);
  const load = useCallback(() => tplApi.list().then(setData).catch(fail), [fail]);
  useEffect(() => { load(); providersApi.list().then(setProviders).catch(() => undefined); }, [load]);

  const open = async (tpl: TplItem, vid: number) => {
    try { const v = await tplApi.version(vid); setEdit({ tpl, version: v.version, blocks: v.blocks }); } catch (e) { fail(e); }
  };
  const activate = async (tpl: TplItem, vid: number) => {
    try { await tplApi.activate(tpl.id, vid); toast(t("saved")); load(); } catch (e) { fail(e); }
  };

  return (
    <Paper variant="outlined" sx={{ p: 3 }} id="contract-templates">
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
        <Typography variant="subtitle1" fontWeight={600} sx={{ flex: 1 }}>{t("tpl_title")}</Typography>
        <Button startIcon={<AddIcon />} onClick={() => setCreate(true)} id="tpl-new">{t("tpl_new")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("tpl_hint")}</Typography>
      {!data ? <CircularProgress size={22} /> : data.templates.map((tpl) => (
        <Box key={tpl.id} sx={{ mb: 2 }} data-tpl={tpl.id}>
          <Typography fontWeight={600}>{tpl.name} <Chip size="small" sx={{ ml: 1 }} label={tpl.provider ?? t("tpl_default")} />
            <Chip size="small" variant="outlined" sx={{ ml: 0.5 }} label={t(`tpl_kind_${tpl.kind}` as MessageKey)} /></Typography>
          <Table size="small" sx={{ mt: 0.5 }}>
            <TableHead><TableRow>{["ver", "note", "by", "at", "contracts", ""].map((c) => <TableCell key={c}>{c ? t(`tpl_c_${c}` as MessageKey) : ""}</TableCell>)}</TableRow></TableHead>
            <TableBody>{tpl.versions.map((v) => <TableRow key={v.id} data-version={v.version}>
              <TableCell>{v.version}{v.active && <Chip size="small" color="success" label={t("tpl_active")} sx={{ ml: 1 }} />}</TableCell>
              <TableCell>{v.note ?? ""}</TableCell><TableCell>{v.by ?? "—"}</TableCell>
              <TableCell sx={{ whiteSpace: "nowrap" }}>{new Date(v.at + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent" })}</TableCell>
              <TableCell>{v.contracts}</TableCell>
              <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                <Button size="small" onClick={() => open(tpl, v.id)}>{t(v.active ? "tpl_edit" : "tpl_open")}</Button>
                {!v.active && <Button size="small" onClick={() => activate(tpl, v.id)}>{t("tpl_activate")}</Button>}
              </TableCell>
            </TableRow>)}</TableBody>
          </Table>
        </Box>))}
      {edit && data && <Editor tpl={edit.tpl} base={edit.version} initial={edit.blocks} keys={data.placeholders}
        onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
      {create && <CreateDialog providers={providers} onClose={() => setCreate(false)} onDone={() => { setCreate(false); load(); }} />}
    </Paper>
  );
}

function CreateDialog({ providers, onClose, onDone }: { providers: ProviderReq[]; onClose: () => void; onDone: () => void }) {
  const { t, tErr } = useI18n();
  const [pid, setPid] = useState<string>("");
  const [kind, setKind] = useState("main");
  const [name, setName] = useState("");
  const go = async () => {
    try { await tplApi.create({ provider_id: pid ? Number(pid) : null, kind, name }); toast(t("saved")); onDone(); }
    catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); }
  };
  return <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
    <DialogTitle>{t("tpl_new")}</DialogTitle>
    <DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
      <TextField select label={t("tpl_provider")} value={pid} onChange={(e) => setPid(e.target.value)} SelectProps={{ displayEmpty: true }} InputLabelProps={{ shrink: true }}>
        <MenuItem value="">{t("tpl_default")}</MenuItem>
        {providers.map((p) => <MenuItem key={p.id} value={String(p.id)}>{p.name}</MenuItem>)}
      </TextField>
      <TextField select label={t("tpl_kind")} value={kind} onChange={(e) => setKind(e.target.value)}>
        {["main", "amendment"].map((k) => <MenuItem key={k} value={k}>{t(`tpl_kind_${k}` as MessageKey)}</MenuItem>)}
      </TextField>
      <TextField label={t("tpl_name")} value={name} onChange={(e) => setName(e.target.value)} />
      <Typography variant="caption" color="text.secondary">{t("tpl_new_hint")}</Typography>
    </Stack></DialogContent>
    <DialogActions><Button onClick={onClose}>{t("cancel")}</Button><Button variant="contained" disabled={name.trim().length < 2} onClick={go}>{t("save")}</Button></DialogActions>
  </Dialog>;
}

function Editor({ tpl, base, initial, keys, onClose, onSaved }: { tpl: TplItem; base: number; initial: TplBlock[]; keys: string[];
  onClose: () => void; onSaved: () => void }) {
  const { t, tErr } = useI18n();
  const [blocks, setBlocks] = useState<TplBlock[]>(initial);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [menu, setMenu] = useState<{ el: HTMLElement; at: number } | null>(null);
  const known = useMemo(() => new Set(keys), [keys]);
  const unknown = useMemo(() => {
    const s = new Set<string>();
    JSON.stringify(blocks).replace(PH, (m, k) => { if (!known.has(k)) s.add(m); return m; });
    return [...s];
  }, [blocks, known]);
  const set = (i: number, b: TplBlock) => setBlocks((bs) => bs.map((x, j) => (j === i ? b : x)));
  const move = (i: number, d: number) => setBlocks((bs) => { const c = [...bs]; const [x] = c.splice(i, 1); c.splice(i + d, 0, x); return c; });
  const err = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const save = async () => {
    setBusy(true);
    try { const r = await tplApi.save(tpl.id, blocks, note); toast(t("tpl_saved", { v: r.version })); onSaved(); } catch (e) { err(e); } finally { setBusy(false); }
  };
  const copy = (k: string) => { navigator.clipboard?.writeText(`{${k}}`); toast(t("tpl_copied", { k: `{${k}}` })); };

  return <Dialog open fullScreen onClose={onClose}>
    <DialogTitle>{tpl.name} — {t("tpl_based_on", { v: base })}</DialogTitle>
    <DialogContent dividers sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", md: "minmax(0,1fr) 300px" }, gap: 2 }}>
      <Stack spacing={1.25} id="tpl-blocks">
        {unknown.length > 0 && <Alert severity="error">{t("tpl_unknown", { k: unknown.join(", ") })}</Alert>}
        {blocks.map((b, i) => <Paper key={i} variant="outlined" sx={{ p: 1.25 }} data-block={b[0]}>
          <Stack direction="row" alignItems="center" spacing={0.5} sx={{ mb: 0.75 }}>
            <Chip size="small" label={`${i + 1}. ${t(`tpl_b_${b[0]}` as MessageKey)}`} />
            <Box sx={{ flex: 1 }} />
            <IconButton size="small" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUpwardIcon fontSize="small" /></IconButton>
            <IconButton size="small" disabled={i === blocks.length - 1} onClick={() => move(i, 1)}><ArrowDownwardIcon fontSize="small" /></IconButton>
            <Tooltip title={t("tpl_add_after")}><IconButton size="small" onClick={(e) => setMenu({ el: e.currentTarget, at: i + 1 })}><AddIcon fontSize="small" /></IconButton></Tooltip>
            <IconButton size="small" onClick={() => setBlocks((bs) => bs.filter((_, j) => j !== i))}><DeleteOutlineIcon fontSize="small" /></IconButton>
          </Stack>
          <BlockFields b={b} set={(x) => set(i, x)} />
        </Paper>)}
        <Box><Button startIcon={<AddIcon />} onClick={(e) => setMenu({ el: e.currentTarget, at: blocks.length })}>{t("tpl_add")}</Button></Box>
        <Menu open={!!menu} anchorEl={menu?.el} onClose={() => setMenu(null)}>
          {TYPES.map((x) => <MenuItem key={x} onClick={() => { const at = menu!.at; setBlocks((bs) => [...bs.slice(0, at), newBlock(x), ...bs.slice(at)]); setMenu(null); }}>
            {t(`tpl_b_${x}` as MessageKey)}</MenuItem>)}
        </Menu>
      </Stack>
      <Box sx={{ position: { md: "sticky" }, top: 0, alignSelf: "start" }}>
        <Typography fontWeight={600} sx={{ mb: 0.5 }}>{t("tpl_placeholders")}</Typography>
        <Typography variant="caption" color="text.secondary">{t("tpl_ph_hint")}</Typography>
        <Stack spacing={0.25} sx={{ mt: 1, maxHeight: "70vh", overflowY: "auto" }} id="tpl-placeholders">
          {keys.map((k) => <Box key={k} onClick={() => copy(k)} sx={{ cursor: "pointer", px: 0.75, py: 0.25, borderRadius: 1, "&:hover": { bgcolor: "action.hover" } }}>
            <Typography sx={{ fontFamily: "monospace", fontSize: 12.5 }}>{`{${k}}`}</Typography>
            <Typography variant="caption" color="text.secondary">{t(`tpl_ph_${k}` as MessageKey)}</Typography>
          </Box>)}
        </Stack>
      </Box>
    </DialogContent>
    <DialogActions sx={{ gap: 1 }}>
      <TextField size="small" label={t("tpl_note")} value={note} onChange={(e) => setNote(e.target.value)} sx={{ flex: 1, maxWidth: 480 }} />
      <Button onClick={() => tplApi.preview(blocks).catch(err)} disabled={unknown.length > 0} id="tpl-preview">{t("tpl_preview")}</Button>
      <Button onClick={onClose}>{t("cancel")}</Button>
      <Button variant="contained" onClick={save} disabled={busy || unknown.length > 0 || !blocks.length} id="tpl-save">{t("tpl_save")}</Button>
    </DialogActions>
  </Dialog>;
}

function BlockFields({ b, set }: { b: TplBlock; set: (b: TplBlock) => void }) {
  const { t } = useI18n();
  const ml = { size: "small" as const, fullWidth: true, multiline: true, minRows: 1 };
  if (b[0] === "sign") return <Typography variant="body2" color="text.secondary">{t("tpl_sign_hint")}</Typography>;
  if (b[0] === "pair") return <Stack direction="row" spacing={1}>
    <TextField {...ml} label={t("tpl_left")} value={b[1] as string} onChange={(e) => set(["pair", e.target.value, b[2] as string])} />
    <TextField {...ml} label={t("tpl_right")} value={b[2] as string} onChange={(e) => set(["pair", b[1] as string, e.target.value])} />
  </Stack>;
  if (b[0] === "table") {
    const s = b[1] as Table;
    const n = s.head.length;
    const upd = (x: Partial<Table>) => set(["table", { ...s, ...x }]);
    const cell = (v: string, on: (v: string) => void, bold = false) => <TextField size="small" value={v} onChange={(e) => on(e.target.value)} multiline
      sx={{ minWidth: 110, "& textarea": { fontWeight: bold ? 700 : 400, fontSize: 12.5 } }} />;
    const rowEd = (r: string[], on: (r: string[]) => void) => r.map((v, j) => <TableCell key={j} sx={{ p: 0.25 }}>{cell(v, (x) => on(r.map((y, k) => (k === j ? x : y))))}</TableCell>);
    return <Box sx={{ overflowX: "auto" }}>
      <Table size="small"><TableBody>
        <TableRow>{s.head.map((v, j) => <TableCell key={j} sx={{ p: 0.25 }}>{cell(v, (x) => upd({ head: s.head.map((y, k) => (k === j ? x : y)) }), true)}</TableCell>)}</TableRow>
        {s.rows.map((r, i) => <TableRow key={i}>{rowEd(r, (x) => upd({ rows: s.rows.map((y, k) => (k === i ? x : y)) }))}
          <TableCell sx={{ p: 0 }}><IconButton size="small" onClick={() => upd({ rows: s.rows.filter((_, k) => k !== i) })}><DeleteOutlineIcon fontSize="small" /></IconButton></TableCell></TableRow>)}
        {s.foot && <TableRow>{rowEd(s.foot, (x) => upd({ foot: x }))}</TableRow>}
      </TableBody></Table>
      <Stack direction="row" spacing={1} sx={{ mt: 0.5 }}>
        <Button size="small" onClick={() => upd({ rows: [...s.rows, Array(n).fill("")] })}>{t("tpl_row_add")}</Button>
        <Button size="small" onClick={() => upd({ head: [...s.head, ""], rows: s.rows.map((r) => [...r, ""]), foot: s.foot && [...s.foot, ""],
          widths: s.widths && [...s.widths, 10] })}>{t("tpl_col_add")}</Button>
        <Button size="small" disabled={n < 2} onClick={() => upd({ head: s.head.slice(0, -1), rows: s.rows.map((r) => r.slice(0, -1)), foot: s.foot?.slice(0, -1),
          widths: s.widths?.slice(0, -1) })}>{t("tpl_col_del")}</Button>
        <Button size="small" onClick={() => upd({ foot: s.foot ? undefined : Array(n).fill("") })}>{t(s.foot ? "tpl_foot_del" : "tpl_foot_add")}</Button>
      </Stack>
    </Box>;
  }
  if (b[0] === "req") {
    const s = b[1] as Req;
    const upd = (x: Partial<Req>) => set(["req", { ...s, ...x }]);
    const side = (k: "left" | "right") => <Stack spacing={0.5} sx={{ flex: 1 }}>
      <TextField size="small" label={t(k === "left" ? "tpl_left" : "tpl_right")} value={s[`${k}_title`]} onChange={(e) => upd({ [`${k}_title`]: e.target.value })} />
      {s[k].map(([a, v], i) => <Stack key={i} direction="row" spacing={0.5}>
        <TextField size="small" value={a} placeholder={t("tpl_req_name")} onChange={(e) => upd({ [k]: s[k].map((p, j) => (j === i ? [e.target.value, p[1]] : p)) })} sx={{ width: "40%" }} />
        <TextField size="small" value={v} placeholder={t("tpl_req_value")} onChange={(e) => upd({ [k]: s[k].map((p, j) => (j === i ? [p[0], e.target.value] : p)) })} sx={{ flex: 1 }} />
        <IconButton size="small" onClick={() => upd({ [k]: s[k].filter((_, j) => j !== i) })}><DeleteOutlineIcon fontSize="small" /></IconButton>
      </Stack>)}
      <Box><Button size="small" onClick={() => upd({ [k]: [...s[k], ["", ""]] })}>{t("tpl_row_add")}</Button></Box>
    </Stack>;
    return <Stack direction={{ xs: "column", md: "row" }} spacing={2}>{side("left")}{side("right")}</Stack>;
  }
  return <TextField {...ml} minRows={b[0] === "p" ? 2 : 1} value={b[1] as string} onChange={(e) => set([b[0], e.target.value])} />;
}
