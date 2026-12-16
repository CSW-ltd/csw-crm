import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Link, MenuItem, Paper, Stack, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { toast } from "@/lib/alerts";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pager, usePageSize } from "@/components/Pager";
import { SortLabel, sortQuery, useSort } from "@/components/ListTools";
import { PassportDialog } from "@/components/gps/Passport";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { formatDateTime } from "@/lib/format";
import type { FleetList, FleetStatus, FleetVehicle } from "@/types";

const STATUSES: FleetStatus[] = ["online", "nosignal", "nogps", "unlinked", "inactive"];
const COLOR: Record<FleetStatus, "success" | "warning" | "default" | "error" | "info"> = { online: "success", nosignal: "warning", nogps: "info",
  unlinked: "error", inactive: "default" };

/** «Mening mashinalarim»: SmartGPS «Мониторинг» ro'yxatidan sinxron kelgan mashinalar — doira bo'yicha (GPS xodimi / manager —
 * o'z tumanlari, rol rahbari / admin — hammasi), viloyat → tuman filtri. Faqat o'qish; admin'da `actions` — qo'lda tahrir (zaxira). */
export function MyVehicles({ district, onMap, actions, toolbar, reload, canNoGps, canPassport }: {
  district?: number; onMap?: (id: number) => void; actions?: (v: FleetVehicle) => ReactNode; toolbar?: ReactNode; reload?: number;
  /** GPS o'rnatilmagan mashina qo'shish / belgilash (GPS xodimi, admin) */
  canNoGps?: boolean;
  /** Texnika pasportini tahrirlash (GPS xodimi); berilmasa — faqat o'qiladi */
  canPassport?: (district: number) => boolean;
}) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<FleetList | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [region, setRegion] = useState<number | "">("");
  const [dist, setDist] = useState<number | "">(district ?? "");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<FleetStatus | "">("");
  const [gaps, setGaps] = useState(false);  // faqat pasporti to'liq emaslar
  const [card, setCard] = useState<number | null>(null);
  const [page, setPage] = useState(0);
  const size = usePageSize();
  const srt = useSort();
  const [bump, setBump] = useState(0);
  const [add, setAdd] = useState<{ plate: string; model: string; district_id: number | "" } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await gpsApi.vehicles({ region_id: region || undefined, district_id: dist || undefined, q: q.trim() || undefined,
        status: status || undefined, passport: gaps ? "missing" : undefined, page: page + 1, page_size: size, ...sortQuery(srt.sort) }));
      setErr(null);
    } catch (e) { setErr(tErr(errorCode(e), errorMessage(e))); }
  }, [region, dist, q, status, gaps, page, size, srt.sort, tErr]);
  useEffect(() => { const h = setTimeout(() => { load(); }, q ? 300 : 0); return () => clearTimeout(h); }, [load, q, reload, bump]);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); toast(t("saved")); setBump((x) => x + 1); return true; }
    catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); return false; }
    finally { setBusy(false); }
  };
  const save = async () => {
    if (!add || add.district_id === "") return;
    if (await run(() => gpsApi.addNoGps({ plate: add.plate.trim(), district_id: add.district_id as number, model: add.model.trim() || null }))) setAdd(null);
  };
  useEffect(() => setPage(0), [region, dist, q, status, gaps, srt.sort]);

  const districts = (data?.districts ?? []).filter((d) => !region || d.region_id === region);
  const many = (data?.districts.length ?? 0) > 1;
  const ago = (iso: string | null) => (iso ? formatDateTime(new Date(iso + "Z")) : "—");

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="my-vehicles">
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("mv_hint")}</Typography>
      <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} sx={{ mb: 1.5 }} alignItems={{ md: "center" }}>
        {(data?.regions.length ?? 0) > 1 && <TextField id="mv-region" size="small" select label={t("region")} value={region} sx={{ minWidth: 200 }}
          onChange={(e) => { setRegion(e.target.value === "" ? "" : Number(e.target.value)); setDist(""); }}>
          <MenuItem value="">{t("all")}</MenuItem>
          {data!.regions.map((r) => <MenuItem key={r.id} value={r.id}>{r.name}</MenuItem>)}
        </TextField>}
        {many && <TextField id="mv-district" size="small" select label={t("district")} value={dist} sx={{ minWidth: 200 }}
          onChange={(e) => setDist(e.target.value === "" ? "" : Number(e.target.value))}>
          <MenuItem value="">{t("all")}</MenuItem>
          {districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
        </TextField>}
        <TextField id="mv-q" size="small" label={t("mv_search")} value={q} onChange={(e) => setQ(e.target.value)} sx={{ minWidth: 220 }} />
        <Box sx={{ flex: 1 }} />
        {canNoGps && <Button variant="outlined" id="mv-add-nogps" onClick={() => setAdd({ plate: "", model: "",
          district_id: dist || (data?.districts.length === 1 ? data.districts[0].id : "") })}>{t("mv_add_nogps")}</Button>}
        {toolbar}
      </Stack>
      {data && <Stack direction="row" spacing={1} sx={{ mb: 1.5, flexWrap: "wrap", rowGap: 1 }}>
        <Chip id="mv-st-all" label={`${t("all")} · ${data.counts.all}`} color={status === "" ? "primary" : "default"}
          variant={status === "" ? "filled" : "outlined"} onClick={() => setStatus("")} />
        {STATUSES.map((s) => <Chip key={s} id={`mv-st-${s}`} label={`${t(`mv_st_${s}` as MessageKey)} · ${data.counts[s]}`}
          color={status === s ? COLOR[s] === "default" ? "primary" : COLOR[s] : "default"} variant={status === s ? "filled" : "outlined"}
          onClick={() => setStatus(status === s ? "" : s)} />)}
        <Chip id="mv-gaps" label={t("vp_gaps")} color={gaps ? "warning" : "default"} variant={gaps ? "filled" : "outlined"} onClick={() => setGaps(!gaps)} />
      </Stack>}
      {err && <Alert severity="error" sx={{ mb: 1.5 }}>{err}</Alert>}
      {data && data.counts.all === 0 && !q && !gaps ? <Alert severity="info">{t("mv_empty")}</Alert> : <TableContainer>
        <Table size="small">
          <TableHead><TableRow>
            <TableCell><SortLabel s={srt} k="plate">{t("plate")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="gps_name">{t("mv_gps_name")}</SortLabel></TableCell>
            {many && <TableCell><SortLabel s={srt} k="district">{t("district")}</SortLabel></TableCell>}
            <TableCell><SortLabel s={srt} k="status">{t("status")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="last_at">{t("mv_last")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="in_schedule">{t("mv_today")}</SortLabel></TableCell>
            <TableCell><SortLabel s={srt} k="origin">{t("mv_source")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="passport">{t("vp_title")}</SortLabel></TableCell><TableCell />
          </TableRow></TableHead>
          <TableBody>
            {(data?.items ?? []).map((v) => (
              <TableRow key={v.id} sx={{ opacity: v.is_active ? 1 : 0.55 }}>
                <TableCell sx={{ fontFamily: "monospace", whiteSpace: "nowrap" }}><Link component="button" data-passport={v.id} onClick={() => setCard(v.id)} sx={{ font: "inherit" }}>{v.plate}</Link></TableCell>
                <TableCell>{v.gps_name ?? "—"}</TableCell>
                {many && <TableCell>{v.district}{v.region && <Typography variant="caption" color="text.secondary" display="block">{v.region}</Typography>}</TableCell>}
                <TableCell><Chip size="small" color={COLOR[v.status]} label={t(`mv_st_${v.status}` as MessageKey)} /></TableCell>
                <TableCell sx={{ whiteSpace: "nowrap" }}>{ago(v.last_at)}{v.speed != null && v.status === "online"
                  && <Typography variant="caption" color="text.secondary" display="block">{Math.round(v.speed)} km/soat</Typography>}</TableCell>
                <TableCell>{v.in_schedule ? "✓" : "—"}</TableCell>
                <TableCell>{t(v.origin === "gps" ? "mv_origin_gps" : "mv_origin_manual")}
                  {v.server && <Typography variant="caption" color="text.secondary" display="block">{v.server}</Typography>}</TableCell>
                <TableCell><Chip size="small" variant="outlined" clickable color={v.passport === v.passport_of ? "success" : "warning"}
                  label={`${v.passport}/${v.passport_of}`} onClick={() => setCard(v.id)} /></TableCell>
                <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                  {onMap && v.status !== "unlinked" && v.is_active && <Button size="small" onClick={() => onMap(v.id)}>{t("mv_on_map")}</Button>}
                  {canNoGps && v.origin === "manual" && v.status !== "online" && v.status !== "nosignal" && v.is_active
                    && <Button size="small" disabled={busy} data-mv-nogps={v.id} onClick={() => run(() => gpsApi.vehicleFlags(v.id, { no_gps: !v.no_gps }))}>
                      {t(v.no_gps ? "mv_unmark_nogps" : "mv_mark_nogps")}</Button>}
                  {actions?.(v)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>}
      {data && <Pager id="mv-pager" total={data.total} page={page} onPage={setPage} />}
      {card != null && <PassportDialog key={card} id={card} canEdit={canPassport ?? (() => false)} onClose={() => setCard(null)} onSaved={() => setBump((x) => x + 1)} />}
      <Dialog open={!!add} onClose={() => setAdd(null)} fullWidth maxWidth="xs">
        <DialogTitle>{t("mv_add_nogps")}</DialogTitle>
        {add && <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("mv_nogps_hint")}</Typography>
          <Stack spacing={2}>
            <TextField id="mv-plate" label={t("plate")} value={add.plate} placeholder="75 123 AAA" onChange={(e) => setAdd({ ...add, plate: e.target.value })} />
            <TextField id="mv-model" label={t("model")} value={add.model} onChange={(e) => setAdd({ ...add, model: e.target.value })} />
            <TextField id="mv-add-district" select label={t("district")} value={add.district_id}
              onChange={(e) => setAdd({ ...add, district_id: Number(e.target.value) })}>
              {(data?.districts ?? []).map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
            </TextField>
          </Stack>
        </DialogContent>}
        <DialogActions>
          <Button onClick={() => setAdd(null)}>{t("cancel")}</Button>
          <Button variant="contained" onClick={save} disabled={busy || !add || add.plate.trim().length < 4 || add.district_id === ""}>{t("save")}</Button>
        </DialogActions>
      </Dialog>
    </Paper>
  );
}
