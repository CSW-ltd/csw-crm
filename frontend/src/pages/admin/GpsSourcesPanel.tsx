import { useCallback, useEffect, useState } from "react";
import { Alert, Autocomplete, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Menu, MenuItem, Paper, Stack, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import EditIcon from "@mui/icons-material/EditOutlined";
import HistoryIcon from "@mui/icons-material/History";
import LinkIcon from "@mui/icons-material/Link";
import MoreIcon from "@mui/icons-material/MoreVert";
import SyncIcon from "@mui/icons-material/Sync";
import { dispatchApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { ZONE_TYPES } from "@/components/gps/ZoneForm";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { confirmDialog, toast } from "@/lib/alerts";
import type { District, GpsSlot, GpsSourceRow, GpsSourcesOverview, GpsSyncLogRow, GpsTokenStatus, GzType } from "@/types";

const when = (iso: string | null) => (iso ? new Date(iso + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent" }).slice(0, 17) : "—");
const TOKEN_COLOR: Record<GpsTokenStatus, "default" | "warning" | "success" | "error"> = { none: "default", pending: "warning", ok: "success", invalid: "error" };
/** Tuman hisobot shablonlari (PR-E1): Windows agentidagi kabi har tur alohida; nomlar bazada, repoda emas. */
const TPL_KEYS = ["mahalla", "msp", "msp_tashrif", "kon", "kon_tashrif", "texnika", "tezlik"] as const;
type Tpl = Record<(typeof TPL_KEYS)[number], string>;
const NO_TPL: Tpl = { mahalla: "", msp: "", msp_tashrif: "", kon: "", kon_tashrif: "", texnika: "", tezlik: "" };
type Form = { id?: number; system: string; server: string; account: string; backup_account: string; district_id: number | ""; unit_group: string;
  templates: Tpl; seen: string[]; reports: string[]; poligon: number[]; write_resource_id: number | ""; resources: { id: number; name: string }[];
  /** 2026-12-21: korxona turi → mavjud SmartGPS guruhi; mos kelmasa — umumiy guruh (majburiy) */
  res0: number | ""; groups: { id: number; name: string; count: number }[]; default_group: number | ""; type_groups: Record<string, number | "">; zone_groups: Partial<Record<GzType, number | "">> };
const EMPTY: Form = { system: "smartgps", server: "", account: "", backup_account: "", district_id: "", unit_group: "", templates: NO_TPL, seen: [], reports: [],
  poligon: [], write_resource_id: "", resources: [], res0: "", groups: [], default_group: "", type_groups: {}, zone_groups: {} };
type Zone = { id: number; name: string | null; kind: string };

/** Har ulanishda ikki token: asosiy va zaxira (boshqa akkauntdan bo'lishi mumkin). Worker har soatda tekshiradi, o'lsa o'zi zaxiraga
 *  o'tadi va adminlarga bildirishnoma yuboradi (qo'ng'iroqchadagi «Ulash» shu panelga olib keladi). */
/** Admin: SmartGPS/Wialon ulanishlari (PR-B). «Ulash» — SmartGPS'ning o'z kirish sahifasi (parol CRM'ga kelmaydi), token faqat
 *  o'qish huquqli va bazada shifrlangan. Tekshiruv va sinxronlash — gps-worker (30 soniya ichida). */
export function GpsSourcesPanel({ districts }: { districts: District[] }) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<GpsSourcesOverview | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [paste, setPaste] = useState<{ id: number; slot: GpsSlot; token: string } | null>(null);
  const [log, setLog] = useState<{ src: GpsSourceRow; rows: GpsSyncLogRow[] } | null>(null);
  const [menu, setMenu] = useState<{ el: HTMLElement; src: GpsSourceRow } | null>(null);
  const [busy, setBusy] = useState(false);
  const [zones, setZones] = useState<Zone[] | null>(null);  // PR-G2: poligon tanlash uchun (tahrirlashda yuklanadi)
  useEffect(() => {
    setZones(null);
    if (form?.id) dispatchApi.sourceZones(form.id).then(setZones).catch(() => setZones([]));
  }, [form?.id]);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const load = useCallback(() => dispatchApi.sources().then(setData).catch(fail), [fail]);
  useEffect(() => { load(); }, [load]);
  const waiting = !!data?.sources.some((s) => s.token_status === "pending" || s.backup_token_status === "pending" || s.sync_requested
    || s.write?.status === "pending" || s.write?.test_requested);
  useEffect(() => {  // qo'ng'iroqchadagi «Ulash» → /admin#geozones: panelga aylantiriladi
    if (data && window.location.hash === "#geozones") document.getElementById("gps-sources")?.scrollIntoView({ block: "start" });
  }, [!!data]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!waiting) return;
    const h = window.setInterval(load, 5000);
    return () => window.clearInterval(h);
  }, [waiting, load]);

  const save = async () => {
    if (!form) return;
    setBusy(true);
    try {
      const body = { district_id: form.district_id === "" ? null : form.district_id, unit_group: form.unit_group.trim() || null,
        templates: Object.fromEntries(TPL_KEYS.map((k) => [k, form.templates[k].trim() || null])) };
      const backup_account = form.backup_account.trim() || null;
      if (form.id) await dispatchApi.updateSource(form.id, { ...body, account: form.account.trim(), backup_account, poligon: form.poligon, report_templates: form.reports,
        ...(form.write_resource_id !== "" ? { write_resource_id: form.write_resource_id } : {}),
        // guruhlar — faqat resurs o'zgarmagan bo'lsa (yangi resurs guruhlarini worker o'qiydi)
        ...(form.groups.length && form.write_resource_id === form.res0 ? { default_group_id: form.default_group === "" ? null : form.default_group,
          type_groups: Object.fromEntries(Object.entries(form.type_groups).filter(([, v]) => v !== "")) as Record<string, number>,
          zone_groups: Object.fromEntries(Object.entries(form.zone_groups).filter(([, v]) => v !== "")) as Partial<Record<GzType, number>> } : {}) });
      else {
        const { id } = await dispatchApi.createSource({ district_id: body.district_id, unit_group: body.unit_group, system: form.system, server: form.server.trim(), account: form.account.trim() });
        await dispatchApi.updateSource(id, { backup_account, templates: body.templates });
      }
      setForm(null);
      await load();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const connect = async (s: GpsSourceRow, slot: GpsSlot | "write" = "main") => {
    try {
      const url = await dispatchApi.connectUrl(s.id, `${window.location.origin}/admin/gps-callback/${s.id}${slot === "main" ? "" : `/${slot}`}`);
      window.location.assign(url);
    } catch (e) { fail(e); }
  };
  const savePasted = async () => {
    if (!paste) return;
    setBusy(true);
    try { await dispatchApi.setToken(paste.id, paste.token.trim(), paste.slot); setPaste(null); toast(t("gpsc_token_saved"), "success"); await load(); }
    catch (e) { fail(e); } finally { setBusy(false); }
  };
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); await load(); } catch (e) { fail(e); } };
  const w = data?.worker;

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="gps-sources">
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1} alignItems={{ sm: "center" }} sx={{ mb: 1 }}>
        <Typography variant="subtitle1" fontWeight={600} sx={{ flex: 1 }}>{t("gpsc_title")}</Typography>
        {w && <Chip size="small" id="gps-worker" variant="outlined" color={!w.enabled ? "default" : w.alive ? "success" : "error"}
          label={!w.enabled ? t("gpsc_worker_off") : w.alive ? t("gpsc_worker_alive") : t("gpsc_worker_dead", { t: when(w.seen_at) })} />}
        <Button size="small" startIcon={<AddIcon />} onClick={() => setForm({ ...EMPTY })}>{t("gpsc_add")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{t("gpsc_hint")}</Typography>
      {data && !data.encryption_ready && <Alert severity="warning" sx={{ mb: 1 }}>{t("gpsc_no_key")}</Alert>}
      {data?.sources.filter((s) => s.is_active && s.alert_state !== "ok").map((s) =>
        <Alert key={s.id} severity={s.alert_state === "down" ? "error" : "warning"} sx={{ mb: 1 }} data-alert={s.id}
          action={<Button color="inherit" size="small" startIcon={<LinkIcon />} onClick={() => connect(s, s.alert_state === "d:backup" ? "backup" : "main")}>
            {t("gpsc_connect")}</Button>}>
          {t(s.alert_state === "down" ? "gpsc_alert_down" : "gpsc_alert_dead", { server: s.server })}</Alert>)}
      <TableContainer><Table size="small">
        <TableHead><TableRow><TableCell>{t("gpsc_server")}</TableCell><TableCell>{t("district")}</TableCell>
          <TableCell>{t("gpsc_unit_group")}</TableCell><TableCell>{t("gpsc_token")}</TableCell><TableCell>{t("gpsc_last_sync")}</TableCell>
          <TableCell align="right" /></TableRow></TableHead>
        <TableBody>
          {data?.sources.map((s) => <TableRow key={s.id} data-source={s.id} sx={{ verticalAlign: "top", opacity: s.is_active ? 1 : 0.5 }}>
            <TableCell><b>{s.server}</b><Typography variant="caption" display="block" color="text.secondary">{s.system} · {s.account}</Typography></TableCell>
            <TableCell>{s.district ?? "—"}</TableCell>
            <TableCell>{s.unit_group ?? <Typography variant="caption" color="text.secondary">{t("gpsc_all_units")}</Typography>}</TableCell>
            <TableCell sx={{ minWidth: 230 }}>
              {(["main", "backup"] as const).map((slot) => {
                const st = slot === "main" ? s.token_status : s.backup_token_status;
                const user = slot === "main" ? s.token_user : s.backup_token_user;
                const at = slot === "main" ? s.token_set_at : s.backup_token_set_at;
                return <Box key={slot} data-slot={slot} sx={{ mb: 0.75 }}>
                  <Stack direction="row" spacing={0.75} alignItems="center">
                    <Typography variant="caption" sx={{ width: 52 }}>{t(slot === "main" ? "gpsc_main" : "gpsc_backup")}</Typography>
                    <Chip size="small" color={TOKEN_COLOR[st]} label={t(`gpsc_tok_${st}`)} />
                    {st === "ok" && s.active_slot === slot && <Chip size="small" variant="outlined" color="success" label={t("gpsc_active")} />}
                  </Stack>
                  {user && <Typography variant="caption" display="block" color="text.secondary" sx={{ pl: "58px" }}>{user} · {when(at)}</Typography>}
                </Box>;
              })}
              {s.token_checked_at && <Typography variant="caption" display="block" color="text.secondary">{t("gpsc_checked", { t: when(s.token_checked_at) })}</Typography>}
              {s.token_status !== "none" && s.backup_token_status === "none" &&
                <Typography variant="caption" display="block" color="warning.main">{t("gpsc_no_backup")}</Typography>}
              {/* Yozish tokeni (2026-12-21): faqat shartnoma geozonalari korxona turi bo'yicha mavjud guruhga */}
              <Box data-slot="write" sx={{ mt: 0.75, pt: 0.75, borderTop: 1, borderColor: "divider" }}>
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <Typography variant="caption" sx={{ width: 52 }}>{t("gpsc_write")}</Typography>
                  <Chip size="small" color={TOKEN_COLOR[s.write.status]} label={t(`gpsc_tok_${s.write.status}`)} />
                </Stack>
                {s.write.status === "ok" && <Typography variant="caption" display="block" color={s.write.resource_id ? "text.secondary" : "warning.main"} sx={{ pl: "58px" }}>
                  {s.write.resource_name ?? t("gpsc_write_no_res")} · {(s.write.groups ?? []).find((g) => g.id === s.write.default_group_id)?.name
                    ?? <Box component="span" sx={{ color: "warning.main" }}>{t("gpsc_write_no_group")}</Box>}</Typography>}
                {s.write.test && <Typography variant="caption" display="block" data-write-test={s.write.test.ok ? "ok" : "fail"}
                  color={s.write.test.ok ? "success.main" : "error"} sx={{ pl: "58px" }}>
                  {s.write.test.ok ? t("gpsc_write_test_ok", { t: when(s.write.test.at) }) : t("gpsc_write_test_fail", { t: when(s.write.test.at), e: s.write.test.error ?? "" })}</Typography>}
                {s.write.test_requested && <Typography variant="caption" display="block" color="text.secondary" sx={{ pl: "58px" }}>{t("gpsc_write_test_wait")}</Typography>}
                {s.write.error && s.write.status !== "ok" && <Typography variant="caption" display="block" color="error" sx={{ pl: "58px" }}>{s.write.error}</Typography>}
              </Box>
            </TableCell>
            <TableCell sx={{ maxWidth: 320 }}>
              <Typography variant="body2">{s.sync_requested ? t("gpsc_sync_queued") : when(s.last_sync_at)}</Typography>
              {s.last_stats && <Typography variant="caption" display="block" color="text.secondary">
                {t("gpsc_stats", { z: s.zones, n: s.last_stats.zones_new, c: s.last_stats.zones_changed, d: s.last_stats.zones_deactivated,
                  g: s.groups, v: s.vehicles_linked })}</Typography>}
              {s.last_stats?.mahallas !== undefined && <Typography variant="caption" display="block" color="text.secondary" data-mahallas>
                {t("gpsc_mahallas", { m: s.last_stats.mahallas, n: s.last_stats.mahallas_created ?? 0, s: s.last_stats.mahallas_no_sticks ?? 0,
                  b: s.last_stats.mahallas_no_boundary ?? 0 })}</Typography>}
              {(s.templates.msp || s.templates.kon) && <Typography variant="caption" display="block" color="text.secondary" data-objects>
                {t("gpsc_objects", { m: s.objects.msp, k: s.objects.kon })}</Typography>}
              {s.last_error && <Typography variant="caption" display="block" color="error">{s.last_error}</Typography>}
              {s.zones_gone && <Alert severity={s.zones_gone.state === "pending" ? "warning" : "info"} sx={{ mt: 1, py: 0 }} data-zones-gone={s.zones_gone.state}>
                {s.zones_gone.state === "pending" ? t("gpsc_gone_pending", { n: s.zones_gone.n, t: when(s.zones_gone.at) })
                  : t("gpsc_gone_kept", { n: s.zones_gone.n, by: s.zones_gone.by ?? "" })}
                <Stack direction="row" spacing={1} sx={{ mt: 0.5 }}>
                  <Button size="small" color="error" variant="outlined" data-action="gone-confirm" onClick={async () => {
                    if (await confirmDialog(t("gpsc_gone_confirm_q", { n: s.zones_gone!.n }), t("gpsc_gone_confirm"), t("cancel"), `${s.server} · ${s.district ?? ""}`))
                      act(() => dispatchApi.zonesGone(s.id, "confirm").then(() => toast(t("gpsc_gone_confirmed"), "success")));
                  }}>{t("gpsc_gone_confirm")}</Button>
                  {s.zones_gone.state === "pending" && <Button size="small" variant="contained" disableElevation data-action="gone-keep"
                    onClick={() => act(() => dispatchApi.zonesGone(s.id, "keep").then(() => toast(t("gpsc_gone_kept_ok"), "success")))}>{t("gpsc_gone_keep")}</Button>}
                </Stack>
              </Alert>}
            </TableCell>
            {/* Amallar: tez-tez kerakli tugmalar ko'rinadi, qolganlari «⋮» menyusida — jadval kengligiga sig'adi */}
            <TableCell align="right" sx={{ width: 230 }}>
              <Stack direction="row" spacing={0.25} justifyContent="flex-end" alignItems="center">
                <Tooltip title={t("gpsc_sync_now")}><span><IconButton size="small" data-action="sync" disabled={s.token_status === "none" || s.sync_requested}
                  onClick={() => act(() => dispatchApi.sync(s.id))}><SyncIcon fontSize="small" /></IconButton></span></Tooltip>
                <Tooltip title={t("gpsc_log")}><IconButton size="small" onClick={() => dispatchApi.log(s.id).then((rows) => setLog({ src: s, rows })).catch(fail)}>
                  <HistoryIcon fontSize="small" /></IconButton></Tooltip>
                <Tooltip title={t("edit")}><IconButton size="small" data-action="edit" onClick={() => setForm({ id: s.id, system: s.system, server: s.server, account: s.account,
                  backup_account: s.backup_account ?? "", district_id: s.district_id ?? "", unit_group: s.unit_group ?? "",
                  templates: { ...NO_TPL, ...s.templates }, seen: s.seen_templates, reports: s.report_templates ?? [], poligon: s.poligon ?? [],
                  write_resource_id: s.write.resource_id ?? "", resources: s.write.resources, res0: s.write.resource_id ?? "", groups: s.write.groups ?? [],
                  default_group: s.write.default_group_id ?? "", type_groups: s.write.type_groups, zone_groups: s.write.zone_groups })}><EditIcon fontSize="small" /></IconButton></Tooltip>
                <Tooltip title={t("more")}><IconButton size="small" data-action="more" onClick={(e) => setMenu({ el: e.currentTarget, src: s })}>
                  <MoreIcon fontSize="small" /></IconButton></Tooltip>
              </Stack>
              <Stack direction="row" spacing={0.5} justifyContent="flex-end" flexWrap="wrap" useFlexGap sx={{ mt: 0.5 }}>
                <Button size="small" variant={s.token_status === "ok" ? "text" : "contained"} disableElevation startIcon={<LinkIcon />}
                  onClick={() => connect(s)} disabled={!data.encryption_ready}>{t("gpsc_connect")}</Button>
                <Button size="small" variant={s.backup_token_status === "invalid" ? "contained" : "text"} color={s.backup_token_status === "invalid" ? "warning" : "primary"}
                  disableElevation startIcon={<LinkIcon />} onClick={() => connect(s, "backup")} disabled={!data.encryption_ready} data-connect="backup">
                  {t("gpsc_connect_backup")}</Button>
                <Button size="small" variant="text" startIcon={<LinkIcon />} onClick={() => connect(s, "write")} disabled={!data.encryption_ready}
                  color={s.write.status === "invalid" ? "warning" : "primary"} data-connect="write">{t("gpsc_connect_write")}</Button>
                {s.write.status === "ok" && s.write.resource_id && <Button size="small" variant="text" data-action="write-test" disabled={s.write.test_requested}
                  onClick={() => act(() => dispatchApi.writeTest(s.id))}>{t("gpsc_write_test")}</Button>}
              </Stack>
            </TableCell>
          </TableRow>)}
          {data && !data.sources.length && <TableRow><TableCell colSpan={6}><Typography color="text.secondary">{t("gpsc_empty")}</Typography></TableCell></TableRow>}
        </TableBody>
      </Table></TableContainer>
      <Menu anchorEl={menu?.el} open={!!menu} onClose={() => setMenu(null)} anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}>
        {menu && [
          <MenuItem key="pm" disabled={!data?.encryption_ready} onClick={() => { setPaste({ id: menu.src.id, slot: "main", token: "" }); setMenu(null); }}>
            {t("gpsc_paste")}</MenuItem>,
          <MenuItem key="pb" disabled={!data?.encryption_ready} onClick={() => { setPaste({ id: menu.src.id, slot: "backup", token: "" }); setMenu(null); }}>
            {t("gpsc_paste_backup")}</MenuItem>,
          menu.src.token_status !== "none" && <MenuItem key="dm" sx={{ color: "error.main" }}
            onClick={() => { act(() => dispatchApi.clearToken(menu.src.id)); setMenu(null); }}>{t("gpsc_disconnect")} ({t("gpsc_main")})</MenuItem>,
          menu.src.write.status !== "none" && <MenuItem key="dw" sx={{ color: "error.main" }}
            onClick={() => { act(() => dispatchApi.clearToken(menu.src.id, "write")); setMenu(null); }}>{t("gpsc_disconnect")} ({t("gpsc_write")})</MenuItem>,
          menu.src.backup_token_status !== "none" && <MenuItem key="db" sx={{ color: "error.main" }}
            onClick={() => { act(() => dispatchApi.clearToken(menu.src.id, "backup")); setMenu(null); }}>{t("gpsc_disconnect")} ({t("gpsc_backup")})</MenuItem>,
          <MenuItem key="pa" onClick={() => { act(() => dispatchApi.updateSource(menu.src.id, { is_active: !menu.src.is_active })); setMenu(null); }}>
            {menu.src.is_active ? t("gpsc_pause") : t("gpsc_resume")}</MenuItem>,
          menu.src.token_status === "none" && menu.src.backup_token_status === "none" && <MenuItem key="rm" id="gpsc-remove" sx={{ color: "error.main" }}
            onClick={async () => {
              const s = menu.src;
              setMenu(null);
              if (await confirmDialog(t("gpsc_remove_q"), t("delete"), t("cancel"), `${s.server} · ${s.account}`)) act(() => dispatchApi.removeSource(s.id));
            }}>{t("gpsc_remove")}</MenuItem>,
        ]}
      </Menu>

      <Dialog open={!!form} onClose={() => setForm(null)} fullWidth maxWidth="xs">
        <DialogTitle>{form?.id ? t("gpsc_edit") : t("gpsc_add")}</DialogTitle>
        {form && <DialogContent><Stack spacing={2} sx={{ mt: 1 }}>
          <TextField select label={t("gpsc_system")} value={form.system} disabled={!!form.id} onChange={(e) => setForm({ ...form, system: e.target.value })}>
            <MenuItem value="smartgps">SmartGPS</MenuItem><MenuItem value="wialon">Wialon</MenuItem></TextField>
          <TextField label={t("gpsc_server")} value={form.server} disabled={!!form.id} placeholder="gps.example.uz" id="gpsc-server"
            onChange={(e) => setForm({ ...form, server: e.target.value })} />
          <TextField label={t("gpsc_account")} value={form.account} helperText={t("gpsc_account_hint")} id="gpsc-account"
            onChange={(e) => setForm({ ...form, account: e.target.value })} />
          <TextField label={t("gpsc_backup_account")} value={form.backup_account} helperText={t("gpsc_backup_account_hint")} id="gpsc-backup-account"
            onChange={(e) => setForm({ ...form, backup_account: e.target.value })} />
          <TextField select label={t("district")} value={form.district_id} onChange={(e) => setForm({ ...form, district_id: e.target.value === "" ? "" : Number(e.target.value) })}>
            <MenuItem value="">{t("gpsc_global")}</MenuItem>
            {districts.filter((d) => d.is_active).map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}</TextField>
          <TextField label={t("gpsc_unit_group")} value={form.unit_group} helperText={t("gpsc_unit_group_hint")}
            onChange={(e) => setForm({ ...form, unit_group: e.target.value })} />
          <Typography variant="subtitle2" sx={{ pt: 1 }}>{t("gpsc_templates")}</Typography>
          <Typography variant="caption" color="text.secondary" sx={{ mt: "4px !important" }}>
            {form.seen.length ? t("gpsc_templates_hint") : t("gpsc_templates_none")}</Typography>
          {TPL_KEYS.map((k) => <Autocomplete key={k} freeSolo options={form.seen} value={form.templates[k]} size="small"
            onInputChange={(_, v) => setForm((f) => f && { ...f, templates: { ...f.templates, [k]: v } })}
            renderInput={(p) => <TextField {...p} label={t(`gpsc_tpl_${k}`)} id={`gpsc-tpl-${k}`} />} />)}
          {form.id && <>
            <Typography variant="subtitle2" sx={{ pt: 1 }}>{t("gpsc_reports")}</Typography>
            <Typography variant="caption" color="text.secondary" sx={{ mt: "4px !important" }}>{t("gpsc_reports_hint")}</Typography>
            <Autocomplete multiple size="small" disableCloseOnSelect options={[...new Set([...form.seen, ...form.reports])]} value={form.reports} id="gpsc-reports"
              onChange={(_, v) => setForm((f) => f && { ...f, reports: v })} renderInput={(p) => <TextField {...p} label={t("gpsc_reports")} />} />
            <Typography variant="subtitle2" sx={{ pt: 1 }}>{t("gpsc_poligon")}</Typography>
            <Typography variant="caption" color="text.secondary" sx={{ mt: "4px !important" }}>{t("gpsc_poligon_hint")}</Typography>
            <Autocomplete multiple size="small" options={zones ?? []} loading={zones == null} id="gpsc-poligon"
              value={(zones ?? []).filter((z) => form.poligon.includes(z.id))}
              getOptionLabel={(z) => z.name || `#${z.id}`} isOptionEqualToValue={(a, b) => a.id === b.id}
              onChange={(_, v) => setForm((f) => f && { ...f, poligon: v.map((z) => z.id) })}
              renderInput={(p) => <TextField {...p} label={t("gpsc_poligon")} />} />
            <Typography variant="subtitle2" sx={{ pt: 1 }}>{t("gpsc_write_title")}</Typography>
            <Typography variant="caption" color="text.secondary" sx={{ mt: "4px !important" }}>{t("gpsc_write_hint")}</Typography>
            <TextField select size="small" label={t("gpsc_write_resource")} value={form.write_resource_id} id="gpsc-write-resource"
              disabled={!form.resources.length} helperText={form.resources.length ? undefined : t("gpsc_write_no_list")}
              onChange={(e) => setForm({ ...form, write_resource_id: Number(e.target.value) })}>
              {form.resources.map((r) => <MenuItem key={r.id} value={r.id}>{r.name}</MenuItem>)}</TextField>
            {form.write_resource_id !== "" && (form.write_resource_id !== form.res0 || !form.groups.length
              ? <Stack direction="row" spacing={1} alignItems="center">
                <Typography variant="caption" color="warning.main" sx={{ flex: 1 }}>{t("gpsc_write_groups_wait")}</Typography>
                {form.id && <Button size="small" onClick={() => form.id && act(() => dispatchApi.updateSource(form.id!, { write_groups_refresh: true }))}>
                  {t("gpsc_write_groups_refresh")}</Button>}
              </Stack>
              : <>
                <Typography variant="caption" color="text.secondary">{t("gpsc_write_groups_hint")}</Typography>
                <TextField select size="small" required label={t("gpsc_write_default_group")} value={form.default_group} id="gpsc-write-group"
                  onChange={(e) => setForm({ ...form, default_group: Number(e.target.value) })}>
                  {form.groups.map((g) => <MenuItem key={g.id} value={g.id}>{g.name} ({g.count})</MenuItem>)}</TextField>
                {(data?.btypes ?? []).filter((b) => !b.other).map((b) => <TextField key={b.id} select size="small" label={b.name}
                  value={form.type_groups[String(b.id)] ?? ""} data-btype={b.id}
                  onChange={(e) => setForm({ ...form, type_groups: { ...form.type_groups, [String(b.id)]: e.target.value === "" ? "" : Number(e.target.value) } })}>
                  <MenuItem value="">{t("gpsc_write_type_default")}</MenuItem>
                  {form.groups.map((g) => <MenuItem key={g.id} value={g.id}>{g.name} ({g.count})</MenuItem>)}</TextField>)}
                <Typography variant="subtitle2" sx={{ pt: 1 }}>{t("gpsc_zone_groups")}</Typography>
                <Typography variant="caption" color="text.secondary" sx={{ mt: "4px !important" }}>{t("gpsc_zone_groups_hint")}</Typography>
                {ZONE_TYPES.map((k) => <TextField key={k} select size="small" label={t(`gze_t_${k}` as MessageKey)} value={form.zone_groups[k] ?? ""} data-ztype={k}
                  onChange={(e) => setForm({ ...form, zone_groups: { ...form.zone_groups, [k]: e.target.value === "" ? "" : Number(e.target.value) } })}>
                  <MenuItem value="">{t("gpsc_zone_group_none")}</MenuItem>
                  {form.groups.map((g) => <MenuItem key={g.id} value={g.id}>{g.name} ({g.count})</MenuItem>)}</TextField>)}
              </>)}
          </>}
        </Stack></DialogContent>}
        <DialogActions><Button onClick={() => setForm(null)}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation onClick={save} id="gpsc-save"
            disabled={busy || !form || !form.account.trim() || (!form.id && !form.server.trim())}>{t("save")}</Button></DialogActions>
      </Dialog>

      <Dialog open={!!paste} onClose={() => setPaste(null)} fullWidth maxWidth="sm">
        <DialogTitle>{t(paste?.slot === "backup" ? "gpsc_paste_backup" : "gpsc_paste")}</DialogTitle>
        <DialogContent><Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("gpsc_paste_hint")}</Typography>
          <TextField fullWidth autoComplete="off" label={t("gpsc_token")} value={paste?.token ?? ""} inputProps={{ spellCheck: false }}
            onChange={(e) => paste && setPaste({ ...paste, token: e.target.value })} /></DialogContent>
        <DialogActions><Button onClick={() => setPaste(null)}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation onClick={savePasted} disabled={busy || !paste?.token.trim()}>{t("save")}</Button></DialogActions>
      </Dialog>

      <Dialog open={!!log} onClose={() => setLog(null)} fullWidth maxWidth="md">
        <DialogTitle>{t("gpsc_log")} — {log?.src.server}</DialogTitle>
        <DialogContent><Table size="small">
          <TableHead><TableRow><TableCell>{t("gpsc_started")}</TableCell><TableCell>{t("gpsc_result")}</TableCell></TableRow></TableHead>
          <TableBody>{log?.rows.map((r) => <TableRow key={r.id}><TableCell sx={{ whiteSpace: "nowrap" }}>{when(r.started_at)}</TableCell>
            <TableCell>{r.ok && r.stats
              ? <>{t("gpsc_stats", { z: r.stats.zones, n: r.stats.zones_new, c: r.stats.zones_changed, d: r.stats.zones_deactivated, g: r.stats.groups,
                v: r.stats.vehicles_linked })}
                {r.stats.mahallas !== undefined && <Typography variant="caption" display="block" color="text.secondary">
                  {t("gpsc_mahallas", { m: r.stats.mahallas, n: r.stats.mahallas_created ?? 0, s: r.stats.mahallas_no_sticks ?? 0,
                    b: r.stats.mahallas_no_boundary ?? 0 })}</Typography>}
                <Typography variant="caption" display="block" color="text.secondary">
                  {t("gpsc_fleet", { u: r.stats.units ?? 0, c: r.stats.vehicles_created ?? 0, d: r.stats.vehicles_deactivated ?? 0, r: r.stats.vehicles_renamed ?? 0, m: r.stats.vehicles_moved ?? 0 })}</Typography>
                {(r.stats.msp_total !== undefined || r.stats.kon_total !== undefined) && <Typography variant="caption" display="block" color="text.secondary">
                  {t("gpsc_objects_log", { m: r.stats.msp_total ?? 0, mg: r.stats.msp_groups ?? 0, k: r.stats.kon_total ?? 0, kg: r.stats.kon_groups ?? 0 })}</Typography>}
                {r.stats.templates_missing?.length ? <Typography variant="caption" display="block" color="warning.main">
                  {t("gpsc_tpl_missing", { n: r.stats.templates_missing.join(", ") })}</Typography> : null}</>
              : <Typography variant="body2" color="error">{r.error}</Typography>}</TableCell></TableRow>)}
            {log && !log.rows.length && <TableRow><TableCell colSpan={2}>{t("gpsc_log_empty")}</TableCell></TableRow>}</TableBody>
        </Table></DialogContent>
        <DialogActions><Button onClick={() => setLog(null)}>{t("close")}</Button></DialogActions>
      </Dialog>
    </Paper>
  );
}
