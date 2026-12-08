import { useRef, useState, type ReactNode } from "react";
import { Box, Chip, Stack, Typography } from "@mui/material";
import UploadIcon from "@mui/icons-material/UploadFile";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";

/** D1: fayl tanlash — bosib yoki sudrab tashlab (Explorer / Finder / ish stoli). `exts` — ruxsat etilgan kengaytmalar (".pdf"). */
export function DropZone({ id, exts, mimes, label, hint, file, onFile, onClear, disabled, tone = "warning", children }: {
  id: string; exts: string[]; mimes: string[]; label: string; hint?: ReactNode; file?: File | null; onFile: (f: File) => void; onClear?: () => void;
  disabled?: boolean; tone?: "warning" | "primary"; children?: ReactNode }) {
  const { t } = useI18n();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const ok = (f: File) => mimes.includes(f.type) || exts.some((e) => f.name.toLowerCase().endsWith(e));
  const take = (f?: File | null) => {
    if (!f || disabled) return;
    if (!ok(f)) { toast(t("dz_wrong_type", { ext: exts.join(", ") }), "error"); return; }
    onFile(f);
  };
  const color = file ? "success.main" : over ? "primary.main" : `${tone}.main`;
  return <Box id={id} role="button" tabIndex={disabled ? -1 : 0} aria-disabled={disabled}
    onClick={() => !disabled && input.current?.click()} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
    onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = disabled ? "none" : "copy"; setOver(true); }}
    onDragLeave={() => setOver(false)}
    onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files?.[0]); }}
    sx={{ border: 2, borderStyle: "dashed", borderColor: color, borderRadius: 1.5, p: 1.5, cursor: disabled ? "default" : "pointer", opacity: disabled ? 0.6 : 1,
      bgcolor: over ? "action.hover" : "transparent", transition: "background-color .15s", "&:focus-visible": { outline: 2, outlineColor: "primary.main" } }}>
    <input ref={input} type="file" hidden accept={[...mimes, ...exts].join(",")} data-dropzone-input={id}
      onChange={(e) => { take(e.target.files?.[0]); e.target.value = ""; }} />
    <Stack direction="row" spacing={1.25} alignItems="center" flexWrap="wrap" useFlexGap>
      <UploadIcon sx={{ color }} />
      <Box sx={{ flex: 1, minWidth: 180 }}>
        <Typography fontWeight={600} fontSize={14}>{label}</Typography>
        <Typography variant="caption" color="text.secondary" display="block">{over ? t("dz_release") : t("dz_hint")}</Typography>
        {hint && !file && <Typography variant="caption" color={`${tone}.main`} display="block">{hint}</Typography>}
      </Box>
      {file && <Chip size="small" color="success" label={file.name} onClick={(e) => e.stopPropagation()}
        onDelete={onClear ? (e) => { e.stopPropagation(); onClear(); } : undefined} />}
      {children}
    </Stack>
  </Box>;
}
