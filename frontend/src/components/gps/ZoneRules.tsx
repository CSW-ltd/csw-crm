import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, TextField, ToggleButton,
  ToggleButtonGroup, Typography } from "@mui/material";
import { geozonesApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { GzAction, GzRuleScope, GzRules } from "@/types";

const ACTIONS: GzAction[] = ["view", "create", "edit", "delete", "auto"];
const SCOPES: GzRuleScope[] = ["both", "self", "inside"];
type Row = { allow: boolean | null; scope: GzRuleScope };
type Target = { folder_id?: number; geozone_id?: number };

const rowsOf = (d: GzRules, uid: number | null) => Object.fromEntries(ACTIONS.map((a) => {
  const r = d.rules.find((x) => x.action === a && x.user_id === uid);
  return [a, { allow: r ? r.allow : null, scope: r?.scope ?? "both" }];
})) as Record<GzAction, Row>;

/** G1b-2 «Huquqlar»: papka yoki geozona × xodim × amal (faqat GPS rol rahbari / admin). Natija — saqlangan holat bo'yicha. */
export function ZoneRules({ target, onClose, onSaved }: { target: Target; onClose: () => void; onSaved: () => void }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [uid, setUid] = useState<number | null>(null);
  const [data, setData] = useState<GzRules | null>(null);
  const [rows, setRows] = useState<Record<GzAction, Row> | null>(null);
  const [busy, setBusy] = useState(false);
  const { folder_id, geozone_id } = target;

  useEffect(() => {
    let live = true;
    setRows(null);
    geozonesApi.rules({ folder_id, geozone_id }, uid).then((d) => { if (live) { setData(d); setRows(rowsOf(d, uid)); } }).catch(fail);
    return () => { live = false; };
  }, [folder_id, geozone_id, uid, fail]);

  const saved = data ? rowsOf(data, uid) : null;
  const dirty = rows && saved ? ACTIONS.filter((a) => rows[a].allow !== saved[a].allow || (rows[a].allow != null && rows[a].scope !== saved[a].scope)) : [];
  const save = async () => {
    if (!rows) return;
    setBusy(true);
    try {
      await geozonesApi.saveRules({ folder_id, geozone_id }, uid, dirty.map((a) => ({ action: a, ...rows[a] })));
      const d = await geozonesApi.rules({ folder_id, geozone_id }, uid);
      setData(d); setRows(rowsOf(d, uid));
      toast(t("gz_saved"), "success");
      onSaved();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const once = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); const d = await geozonesApi.rules({ folder_id, geozone_id }, uid); setData(d); toast(t("gz_saved"), "success"); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const source = (a: GzAction) => {
    const e = data!.effective[a];
    if (!e.source) return t("gzr_from_default");
    return `${e.source === "own" ? t("gzr_from_own") : t("gzr_from_folder", { f: e.from ?? "" })}${uid != null && !e.personal ? ` · ${t("gzr_all")}` : ""}`;
  };
  const others = data ? [...new Map(data.rules.filter((r) => r.user_id !== uid).map((r) => [r.user_id, r.user ?? t("gzr_all")])).values()] : [];

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" data-gz-rules>
      <DialogTitle>{t("gzr_title", { f: data?.name ?? "" })}</DialogTitle>
      <DialogContent>
        <TextField select size="small" fullWidth sx={{ mt: 1, maxWidth: 420 }} label={t("gzr_user")} value={uid ?? "all"} id="gzr-user"
          disabled={dirty.length > 0} helperText={dirty.length > 0 ? t("gzr_save_first") : " "}
          onChange={(e) => setUid(e.target.value === "all" ? null : Number(e.target.value))}>
          <MenuItem value="all">{t("gzr_all")}</MenuItem>
          {data?.staff.map((s) => <MenuItem key={s.id} value={s.id}>{s.name}</MenuItem>)}
        </TextField>
        {!rows || !data ? <Box sx={{ p: 3, textAlign: "center" }}><CircularProgress size={24} /></Box> : <Stack spacing={1.25} sx={{ mt: 1 }}>
          {ACTIONS.map((a) => <Stack key={a} direction={{ xs: "column", md: "row" }} spacing={1} alignItems={{ md: "center" }} data-gzr={a}>
            <Typography variant="body2" fontWeight={600} sx={{ width: 150, flexShrink: 0 }}>{t(`gzr_a_${a}` as MessageKey)}</Typography>
            <ToggleButtonGroup exclusive size="small" value={rows[a].allow == null ? "inherit" : rows[a].allow ? "allow" : "deny"} aria-label={t(`gzr_a_${a}` as MessageKey)}
              onChange={(_, v) => v && setRows({ ...rows, [a]: { ...rows[a], allow: v === "inherit" ? null : v === "allow" } })}>
              <ToggleButton value="allow" color="success">{t("gzr_allow")}</ToggleButton>
              <ToggleButton value="deny" color="error">{t("gzr_deny")}</ToggleButton>
              <ToggleButton value="inherit">{t("gzr_inherit")}</ToggleButton>
            </ToggleButtonGroup>
            {data.kind === "folder" && <TextField select size="small" sx={{ width: 190 }} value={rows[a].scope} disabled={rows[a].allow == null}
              inputProps={{ "aria-label": t("gzr_scope") }} onChange={(e) => setRows({ ...rows, [a]: { ...rows[a], scope: e.target.value as GzRuleScope } })}>
              {SCOPES.map((s) => <MenuItem key={s} value={s}>{t(`gzr_s_${s}` as MessageKey)}</MenuItem>)}</TextField>}
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography variant="body2" fontWeight={600} color={data.effective[a].allow ? "success.main" : "error.main"}>
                {data.effective[a].allow ? t("gzr_open") : t("gzr_closed")}</Typography>
              <Typography variant="caption" color="text.secondary">{source(a)}</Typography>
            </Box>
          </Stack>)}
          {data.once && <Box data-gzr-once sx={{ borderTop: 1, borderColor: "divider", pt: 1.25 }}>
            <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
              <Typography variant="body2" fontWeight={600} sx={{ width: 150, flexShrink: 0 }}>{t("gzr_once")}</Typography>
              {data.once.map((o) => <Chip key={o.id} color="warning" variant="outlined" label={o.user ?? t("gzr_all")} disabled={busy}
                onDelete={() => once(() => geozonesApi.revokeOnce(o.id))} />)}
              {!data.once.some((o) => o.user_id === uid) && <Button size="small" variant="outlined" disabled={busy} data-action="gzr-once"
                onClick={() => once(() => geozonesApi.giveOnce(folder_id!, uid))}>{t("gzr_once_give")}</Button>}
            </Stack>
            <Typography variant="caption" color="text.secondary">{t("gzr_once_hint")}</Typography>
          </Box>}
          {others.length > 0 && <Typography variant="body2" color="text.secondary">{t("gzr_others", { list: others.join(", ") })}</Typography>}
          <Alert severity="info">{t("gzr_hint")}</Alert>
        </Stack>}
      </DialogContent>
      <DialogActions><Button onClick={onClose}>{t("close")}</Button>
        <Button variant="contained" disabled={!dirty.length || busy} onClick={save} data-action="gzr-save">{t("save")}</Button></DialogActions>
    </Dialog>
  );
}
