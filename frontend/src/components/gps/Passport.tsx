/** Texnika pasporti (4-bosqich, qaror 2026-12-16): GPS xodimi to'ldiradi (qisman saqlash mumkin), manager / admin — faqat o'qiydi. Holati va
 * GPS bor-yo'qligi tizimdan keladi. Narxni manager, firmani dispetcher va manager ko'rmaydi — server yubormaydi. Server: services/gps/passport.py. */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Alert, Autocomplete, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Link, MenuItem, Paper, Stack,
  TextField, Typography } from "@mui/material";
import { passportApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { DropZone } from "@/components/DropZone";
import { todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { formatDateTime } from "@/lib/format";
import { openBlob } from "@/lib/openBlob";
import type { VehicleFileKind, VehiclePassport } from "@/types";

const IMG = { exts: [".jpg", ".jpeg", ".png", ".heic"], mimes: ["image/jpeg", "image/png", "image/heic", "image/heif"] };
const DOC = { exts: [".pdf", ...IMG.exts], mimes: ["application/pdf", ...IMG.mimes] };
const KINDS: VehicleFileKind[] = ["tech", "photo"];
type Form = { kind: string; fuel: string; year: string; engine_no: string; chassis_no: string; tech_no: string; camera: "" | "1" | "0"; price: string; price_on: string };
const EMPTY: Form = { kind: "", fuel: "", year: "", engine_no: "", chassis_no: "", tech_no: "", camera: "", price: "", price_on: "" };
const spaced = (s: string) => { const [a, b] = s.split("."); return a.replace(/\B(?=(\d{3})+$)/g, " ") + (b != null ? `.${b}` : ""); };
/** Faqat raqam va bitta nuqta (vergul ham nuqta), tiyin — 2 xona. */
const money = (s: string) => { const x = s.replace(/,/g, ".").replace(/[^\d.]/g, ""); const i = x.indexOf(".");
  return i < 0 ? x.slice(0, 13) : `${x.slice(0, Math.min(i, 13))}.${x.slice(i + 1).replace(/\./g, "").slice(0, 2)}`; };
const toForm = (p: VehiclePassport): Form => ({ kind: p.kind ?? "", fuel: p.fuel ?? "", year: p.year ? String(p.year) : "", engine_no: p.engine_no ?? "",
  chassis_no: p.chassis_no ?? "", tech_no: p.tech_no ?? "", camera: p.camera == null ? "" : p.camera ? "1" : "0",
  price: p.price == null ? "" : String(p.price), price_on: p.price_on ?? "" });
const grid = { display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", sm: "repeat(3, minmax(0, 1fr))" } } as const;

export function PassportDialog({ id, canEdit, onClose, onSaved }: { id: number; canEdit: (district: number) => boolean; onClose: () => void; onSaved: () => void }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [p, setP] = useState<VehiclePassport | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [f, setF] = useState<Form>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState<VehicleFileKind | null>(null);
  const [hist, setHist] = useState(false);
  const [photo, setPhoto] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    passportApi.get(id).then((d) => { if (live) { setP(d); setF(toForm(d)); } }).catch((e) => live && setErr(tErr(errorCode(e), errorMessage(e))));
    return () => { live = false; };
  }, [id]);  // eslint-disable-line react-hooks/exhaustive-deps
  const photoId = p?.files.photo?.id;
  useEffect(() => {
    if (!photoId) { setPhoto(null); return; }
    let url: string | null = null, live = true;
    passportApi.file(id, photoId).then((b) => { if (live) { url = URL.createObjectURL(b); setPhoto(url); } }).catch(() => undefined);
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [id, photoId]);

  const ro = !p || !p.is_active || !canEdit(p.district_id);
  const put = (k: keyof Form, v: string) => setF((x) => ({ ...x, [k]: v }));
  const pair = (f.price === "") !== (f.price_on === "");
  const save = async () => {
    setBusy(true);
    try {
      const d = await passportApi.save(id, { kind: f.kind || null, fuel: f.fuel || null, year: f.year ? Number(f.year) : null, engine_no: f.engine_no || null,
        chassis_no: f.chassis_no || null, tech_no: f.tech_no || null, camera: f.camera === "" ? null : f.camera === "1", price: f.price || null, price_on: f.price_on || null });
      setP(d); setF(toForm(d)); toast(t("saved")); onSaved();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const upload = async (k: VehicleFileKind, file: File) => {
    if (p && file.size > p.max_mb * 1024 * 1024) { toast(t("vp_too_big", { n: p.max_mb }), "error"); return; }
    setLoading(k);
    try { setP(await passportApi.upload(id, k, file)); toast(t("saved")); }  // formadagi saqlanmagan maydonlar tegilmaydi
    catch (e) { fail(e); } finally { setLoading(null); }
  };
  const text = (k: "engine_no" | "chassis_no" | "tech_no", max: number) => <TextField size="small" id={`vp-${k}`} label={t(`vp_${k}` as MessageKey)} value={f[k]}
    onChange={(e) => put(k, e.target.value.toUpperCase())} disabled={ro} inputProps={{ maxLength: max, style: { fontFamily: "ui-monospace, monospace" } }} />;
  const sec = (title: MessageKey, body: ReactNode) => <Paper variant="outlined" sx={{ p: 1.75 }}><Typography fontWeight={700} sx={{ mb: 1.25 }}>{t(title)}</Typography>{body}</Paper>;

  return <Dialog open onClose={() => !busy && onClose()} fullWidth maxWidth="md" id="vehicle-passport">
    <DialogTitle>{t("vp_title")}{p && <> · <Box component="span" sx={{ fontFamily: "ui-monospace, monospace" }}>{p.plate}</Box></>}</DialogTitle>
    <DialogContent dividers sx={{ bgcolor: "background.default" }}>
      {err ? <Alert severity="error">{err}</Alert> : !p ? <CircularProgress size={24} /> : <Stack spacing={1.5}>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
          <Typography variant="body2" color="text.secondary">{[p.district, p.model, p.gps_name].filter(Boolean).join(" · ")}</Typography>
          <Chip size="small" id="vp-state" color={p.broken ? "error" : "success"} label={t(p.broken ? "vp_broken" : "vp_ok")} />
          <Chip size="small" id="vp-gps" color={p.has_gps ? "success" : "warning"} label={t(p.has_gps ? "vp_gps_yes" : "vp_gps_no")} />
          {p.firm !== undefined && <Chip size="small" variant="outlined" id="vp-firm" label={p.firm?.name ?? t("fm_none")} />}
        </Stack>
        {p.broken && <Alert severity="warning">{p.broken.from_day.split("-").reverse().join(".")} · {p.broken.reason}</Alert>}
        {sec("vp_s_main", <Box sx={grid}>
          <Autocomplete freeSolo size="small" options={p.kinds} inputValue={f.kind} value={f.kind || null} onInputChange={(_, v) => put("kind", v.slice(0, 80))} disabled={ro}
            renderInput={(x) => <TextField {...x} id="vp-kind" label={t("vp_kind")} />} />
          <TextField size="small" select id="vp-fuel" label={t("vp_fuel")} value={f.fuel} onChange={(e) => put("fuel", e.target.value)} disabled={ro}>
            <MenuItem value="">—</MenuItem>{p.fuels.map((x) => <MenuItem key={x} value={x}>{t(`vp_fuel_${x}` as MessageKey)}</MenuItem>)}
          </TextField>
          <TextField size="small" id="vp-year" label={t("vp_year")} value={f.year} onChange={(e) => put("year", e.target.value.replace(/\D/g, "").slice(0, 4))} disabled={ro}
            inputProps={{ inputMode: "numeric" }} />
          {text("engine_no", 40)}{text("chassis_no", 40)}{text("tech_no", 20)}
          <TextField size="small" select id="vp-camera" label={t("vp_camera")} value={f.camera} onChange={(e) => put("camera", e.target.value)} disabled={ro}>
            <MenuItem value="">—</MenuItem><MenuItem value="1">{t("vp_has")}</MenuItem><MenuItem value="0">{t("vp_hasnt")}</MenuItem>
          </TextField>
        </Box>)}
        {p.sees_price && sec("vp_s_price", <Box sx={grid}>
          <TextField size="small" id="vp-price" label={t("vp_price")} value={spaced(f.price)} onChange={(e) => put("price", money(e.target.value))} disabled={ro}
            inputProps={{ inputMode: "decimal" }} />
          <TextField size="small" id="vp-price-on" type="date" label={t("vp_price_on")} value={f.price_on} onChange={(e) => put("price_on", e.target.value)} disabled={ro}
            InputLabelProps={{ shrink: true }} inputProps={{ min: "1950-01-01", max: todayIso() }} error={pair} helperText={pair ? t("err_vp_price_pair") : undefined} />
        </Box>)}
        {sec("vp_s_files", <Box sx={{ ...grid, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" } }}>
          {KINDS.map((k) => { const x = p.files[k]; const only = k === "photo" ? IMG : DOC;
            return <Box key={k}>
              {!ro && <DropZone id={`vp-file-${k}`} exts={only.exts} mimes={only.mimes} tone="primary" label={t(`vp_f_${k}` as MessageKey)} disabled={loading != null}
                hint={loading === k ? t("loading") : undefined} onFile={(file) => upload(k, file)} />}
              {x ? <Link component="button" variant="body2" sx={{ mt: 0.75, display: "block", textAlign: "left" }} data-vp-open={k}
                onClick={() => openBlob(() => passportApi.file(id, x.id)).catch(fail)}>{ro ? `${t(`vp_f_${k}` as MessageKey)}: ` : ""}{t("drv_open", { name: x.name })}</Link>
                : ro && <Typography variant="body2" color="text.secondary">{t(`vp_f_${k}` as MessageKey)}: —</Typography>}
              {k === "photo" && photo && <Box component="img" src={photo} alt={p.plate} sx={{ mt: 1, maxWidth: "100%", maxHeight: 180, borderRadius: 1, display: "block" }} />}
            </Box>; })}
        </Box>)}
        {p.events.length > 0 && <Box><Button size="small" id="vp-history" sx={{ fontWeight: 700 }} onClick={() => setHist(!hist)}>{hist ? "▾" : "▸"} {t("drv_history", { n: p.events.length })}</Button>
          {hist && p.events.map((e, i) => <Paper key={i} variant="outlined" sx={{ p: 1.25, mt: 0.75 }}>
            <Typography variant="caption" color="text.secondary">{formatDateTime(new Date(e.at + "Z"))} · {e.by ?? "—"}</Typography>
            <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>{e.summary}</Typography></Paper>)}</Box>}
      </Stack>}
    </DialogContent>
    <DialogActions sx={{ px: 3, py: 1.5 }}>
      {p && p.missing.length > 0 && <Typography variant="body2" color="warning.main" sx={{ flex: 1 }} id="vp-missing">
        {t("vp_missing", { list: p.missing.map((k) => t(`vp_${k}` as MessageKey)).join(", ") })}</Typography>}
      <Button onClick={onClose} disabled={busy}>{t("close")}</Button>
      {!ro && <Button variant="contained" disableElevation id="vp-save" disabled={busy || loading != null || pair} onClick={save}>{t("save")}</Button>}
    </DialogActions>
  </Dialog>;
}
