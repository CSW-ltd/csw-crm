import { useCallback, useEffect, useState } from "react";
import { Box, Dialog, IconButton, Stack, Tooltip, Typography } from "@mui/material";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import CloseIcon from "@mui/icons-material/Close";
import { customersApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { DropZone } from "@/components/DropZone";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { CustomerPhoto } from "@/types";

const MAX = 3;
const EXTS = [".jpg", ".jpeg", ".png", ".heic", ".heif"];
const MIMES = ["image/jpeg", "image/png", "image/heic", "image/heif"];

/** D2c: bino rasmlari (3 tagacha). Yuklash — bosib yoki sudrab tashlab (JPG, PNG, HEIC); server JPEG'ga o'tkazadi.
 * `editable` bo'lmasa — faqat ko'rish (GPS, buxgalter). Rasmlar token bilan olinadi (blob → object URL). */
export function CustomerPhotos({ customerId, editable = false, title = true }: { customerId: number; editable?: boolean; title?: boolean }) {
  const { t, tErr } = useI18n();
  const [items, setItems] = useState<(CustomerPhoto & { url: string })[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);

  const load = useCallback(async () => {
    try {
      const list = await customersApi.photos(customerId);
      const withUrls = await Promise.all(list.map(async (p) => ({ ...p, url: URL.createObjectURL(await customersApi.photoBlob(customerId, p.id)) })));
      setItems((old) => { old.forEach((x) => URL.revokeObjectURL(x.url)); return withUrls; });
    } catch (e) { fail(e); } finally { setLoaded(true); }
  }, [customerId, fail]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => () => { setItems((old) => { old.forEach((x) => URL.revokeObjectURL(x.url)); return []; }); }, []);

  const add = async (f: File) => {
    setBusy(true);
    try { await customersApi.photoAdd(customerId, f); toast(t("ph_added"), "success"); await load(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const remove = async (id: number) => {
    setBusy(true);
    try { await customersApi.photoRemove(customerId, id); await load(); } catch (e) { fail(e); } finally { setBusy(false); }
  };

  if (!editable && loaded && !items.length) return null;
  return (
    <Box id="customer-photos" data-count={items.length}>
      {title && <Typography variant="subtitle2" color="text.secondary" gutterBottom>{t("ph_title", { n: items.length, max: MAX })}</Typography>}
      <Stack direction="row" spacing={1.5} flexWrap="wrap" useFlexGap alignItems="stretch">
        {items.map((p) => <Box key={p.id} sx={{ position: "relative", width: 160, height: 120, borderRadius: 1, overflow: "hidden", border: 1, borderColor: "divider" }}
          data-photo={p.id}>
          <Box component="img" src={p.url} alt={t("ph_alt")} onClick={() => setOpen(p.url)}
            sx={{ width: "100%", height: "100%", objectFit: "cover", cursor: "zoom-in", display: "block" }} />
          {editable && <Tooltip title={t("delete")}><IconButton size="small" onClick={() => remove(p.id)} disabled={busy} aria-label={t("delete")}
            sx={{ position: "absolute", top: 4, right: 4, bgcolor: "background.paper", "&:hover": { bgcolor: "background.paper" } }}>
            <DeleteIcon fontSize="small" /></IconButton></Tooltip>}
        </Box>)}
        {editable && items.length < MAX && <Box sx={{ flex: 1, minWidth: 240 }}>
          <DropZone id="ph-drop" exts={EXTS} mimes={MIMES} tone="primary" disabled={busy} onFile={add}
            label={busy ? t("ph_uploading") : t("ph_add")} hint={t("ph_hint")} />
        </Box>}
      </Stack>
      <Dialog open={!!open} onClose={() => setOpen(null)} maxWidth="lg">
        <IconButton onClick={() => setOpen(null)} sx={{ position: "absolute", right: 8, top: 8, bgcolor: "background.paper" }} aria-label={t("close")}><CloseIcon /></IconButton>
        {open && <Box component="img" src={open} alt={t("ph_alt")} sx={{ display: "block", maxWidth: "100%", maxHeight: "90vh" }} />}
      </Dialog>
    </Box>
  );
}
