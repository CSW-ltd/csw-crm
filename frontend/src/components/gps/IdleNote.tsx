/** T1 (2026-12-25): yurmagan mashina — «Harakatsiz» / «GPS signali yo'q», oxirgi joyi (mahalla, tuman, xarita havolasi), firma
 * (faqat GPS rahbari / admin javobida). Texnika jadvallari va «To'xtab qolgan texnika» uchun bitta ko'rinish. */
import { Box, Chip, Link, Stack } from "@mui/material";
import { useI18n } from "@/i18n/I18nContext";
import type { IdleInfo, IdlePlace } from "@/types";

export const INACTIVE_DAYS = 30;  // services/gps/idle_view.INACTIVE_DAYS
/** «Nofaol»: 30 kundan beri yurmagan yoki yurgani haqida ma'lumot yo'q. */
export const isInactive = (i: IdleInfo | null | undefined) => !!i && (i.days == null || i.days >= INACTIVE_DAYS);
/** Kunlar soni; tarix boshidan beri turgani — «≥ N». */
export const idleDays = (i: IdleInfo, none: string) => (i.days == null ? none : `${i.unknown ? "≥ " : ""}${i.days}`);

/** Raqam ostidagi qisqa qator: necha kundan beri va qayerda — o'ngdagi «Holati va joyi» ustunigacha surmasdan ko'rinadi. */
export function IdleShort({ idle, p }: { idle: IdleInfo; p?: IdlePlace | null }) {
  const { t } = useI18n();
  const where = p?.note || [p?.mahalla, p?.district].filter(Boolean).join(", ");
  return <Box component="span" data-idle-short sx={{ display: "block", fontFamily: "body1.fontFamily", fontWeight: 600, fontSize: 12, color: "error.main", whiteSpace: "normal", maxWidth: 200 }}>
    {idle.days == null ? t("tx_since_unknown") : t("tex_idle_days", { n: idleDays(idle, "") })}{where ? ` · ${where}` : ""}</Box>;
}

export function IdleNote({ idle, p }: { idle: IdleInfo; p?: IdlePlace | null }) {
  const { t } = useI18n();
  const area = [p?.mahalla, p?.district].filter(Boolean).join(", ");
  return <Stack spacing={0.25} alignItems="flex-start" data-idle-note>
    <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap">
      {p?.no_gps ? <Chip size="small" color="warning" variant="outlined" label={t("iv_nogps")} />
        : p?.no_signal ? <Chip size="small" color="error" variant="outlined" label={t("tx_no_signal", { n: p.no_signal })} />
        : <Chip size="small" variant="outlined" label={t("tx_still")} />}
      {idle.manual && <Chip size="small" variant="outlined" label={t("tex_manual")} />}
      {p?.away && <Chip size="small" color="warning" variant="outlined" label={t("tx_away")} />}
    </Stack>
    {p?.note && <Box component="span">{p.note}</Box>}
    {p?.lat != null && <Link href={`https://www.openstreetmap.org/?mlat=${p.lat}&mlon=${p.lng}#map=17/${p.lat}/${p.lng}`} target="_blank" rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}>{area || `${p.lat.toFixed(5)}, ${p.lng!.toFixed(5)}`}</Link>}
    {p?.firm && <Box component="span" sx={{ color: "text.secondary" }}>{p.firm}</Box>}
  </Stack>;
}
