/** Geozona tahriri paneli (G1b-3): nomi, turi (yangida), radius / kenglik, o'lcham farqi, izoh. Shakl xaritada (`map/ZoneEdit`). */
import { Alert, Button, MenuItem, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { sizeText } from "@/lib/zoneShape";
import type { GzDraft, GzType } from "@/types";

export interface ZoneFormState { name: string; kind: GzDraft["kind"]; draft: GzDraft | null; width: number | null; note: string; ztype?: GzType }
const KINDS: GzDraft["kind"][] = ["polygon", "circle", "line"];
export const ZONE_TYPES: GzType[] = ["msp", "kon", "poligon", "other"];

export function ZoneForm({ title, value, onChange, old, lockName, noteMin, noteLabel, saveLabel, busy, onSave, onCancel, hint, withType }: {
  title: string; value: ZoneFormState; onChange: (v: ZoneFormState) => void; old: GzDraft | null; lockName?: boolean;
  /** yangi geozona turi tanlanadi (SmartGPS guruhi shundan); chiziq — faqat «Boshqa» */
  withType?: boolean;
  /** 0 — ixtiyoriy, null — izoh maydoni yo'q */
  noteMin: number | null; noteLabel?: string; saveLabel: string; busy: boolean; onSave: () => void; onCancel: () => void; hint?: string }) {
  const { t } = useI18n();
  const { draft, kind } = value;
  const note = value.note.trim().length;
  const typed = !withType || (!!value.ztype && (kind !== "line" || value.ztype === "other"));
  const ok = !!draft && typed && !!value.name.trim() && (noteMin == null || note >= noteMin);
  return (
    <Stack spacing={1.25} data-zone-form>
      <Typography variant="subtitle1" fontWeight={700}>{title}</Typography>
      {!old && <ToggleButtonGroup exclusive size="small" fullWidth value={kind} aria-label={t("gz_kind")}
        onChange={(_, k) => k && onChange({ ...value, kind: k, draft: null, ztype: k === "line" ? "other" : value.ztype, width: k === "line" ? value.width ?? 20 : null })}>
        {KINDS.map((k) => <ToggleButton key={k} value={k} data-zone-kind={k}>{t(`gze_k_${k}` as MessageKey)}</ToggleButton>)}</ToggleButtonGroup>}
      <TextField size="small" label={t("gze_name")} value={value.name} disabled={lockName} inputProps={{ maxLength: 200 }} id="gze-name"
        onChange={(e) => onChange({ ...value, name: e.target.value })} />
      {withType && <TextField select size="small" required label={t("gze_type")} value={value.ztype ?? ""} disabled={kind === "line"} id="gze-type" helperText={t("gze_type_hint")}
        onChange={(e) => onChange({ ...value, ztype: e.target.value as GzType })}>
        {ZONE_TYPES.map((k) => <MenuItem key={k} value={k}>{t(`gze_t_${k}` as MessageKey)}</MenuItem>)}</TextField>}
      {kind === "circle" && draft && <TextField size="small" type="number" label={t("gze_radius")} value={draft.radius ?? ""} id="gze-radius"
        inputProps={{ min: 5, max: 50000 }} onChange={(e) => onChange({ ...value, draft: { ...draft, radius: Math.max(0, Number(e.target.value) || 0) } })} />}
      {kind === "line" && <TextField size="small" type="number" label={t("gze_width")} value={value.width ?? ""} id="gze-width" inputProps={{ min: 1, max: 500 }}
        onChange={(e) => { const width = Math.max(0, Number(e.target.value) || 0); onChange({ ...value, width, draft: draft && { ...draft, width } }); }} />}
      <Typography variant="caption" color="text.secondary">{t(draft ? (kind === "circle" ? "gze_hint_circle" : "gze_hint_edit") : `gze_draw_${kind}` as MessageKey)}</Typography>
      {draft && <Typography variant="body2" data-zone-size>{old ? t("gze_size_diff", { a: sizeText(old), b: sizeText(draft) }) : t("gze_size", { b: sizeText(draft) })}</Typography>}
      {noteMin != null && <TextField size="small" multiline minRows={2} value={value.note} inputProps={{ maxLength: 500 }} id="gze-note"
        label={noteLabel ?? (noteMin ? t("gz_note", { n: noteMin }) : t("gze_note_opt"))} onChange={(e) => onChange({ ...value, note: e.target.value })} />}
      {hint && <Alert severity="info" sx={{ py: 0 }}>{hint}</Alert>}
      <Stack direction="row" spacing={1} justifyContent="flex-end" useFlexGap flexWrap="wrap">
        {(draft && (!old || JSON.stringify(draft) !== JSON.stringify(old))) && <Button size="small" sx={{ mr: "auto" }} data-action="gze-reset"
          onClick={() => onChange({ ...value, draft: old, width: old ? old.width : value.width })}>{t("gze_reset")}</Button>}
        <Button size="small" onClick={onCancel}>{t("cancel")}</Button>
        <Button size="small" variant="contained" disabled={!ok || busy} onClick={onSave} data-action="gze-save">{saveLabel}</Button>
      </Stack>
    </Stack>
  );
}
