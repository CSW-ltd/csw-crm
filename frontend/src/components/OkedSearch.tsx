/** Shartnomalar qidiruvi (qaror 2026-12-15): matn — jadvalni filtrlaydi, ostida taklif: korxona turi nomi («Bozor») → unga biriktirilgan
 *  OKED kodlar; OKED kodi → turi, tur bosilsa — hamma kodlari. Kod tanlansa — jadval shu kod bo'yicha (chip bilan ko'rinadi). */
import { useEffect, useRef, useState } from "react";
import { Box, ButtonBase, Chip, ClickAwayListener, Paper, Popper, Stack, Typography } from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { contractsApi } from "@/api/endpoints";
import { useI18n } from "@/i18n/I18nContext";
import type { ContractListQuery, OkedSuggest } from "@/types";
import { SearchBox } from "./ListTools";

export type OkedPick = { oked: string; label: string; type: string } | null;

export function OkedSearch({ q, onQ, pick, onPick, query }: { q: string; onQ: (v: string) => void; pick: OkedPick; onPick: (p: OkedPick) => void;
  /** Jadvalning joriy filtrlari — kod yonidagi shartnomalar soni shular bo'yicha */ query: ContractListQuery & Record<string, unknown> }) {
  const { t, lang } = useI18n();
  const anchor = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<OkedSuggest | null>(null);
  const [open, setOpen] = useState(false);
  const [full, setFull] = useState<Set<number>>(new Set());  // hamma kodlari ochilgan turlar
  const qk = JSON.stringify(query);
  useEffect(() => {
    const s = q.trim();
    setFull(new Set());
    if (s.length < 2) { setData(null); return; }
    let on = true;
    const h = window.setTimeout(() => contractsApi.oked({ ...query, q: s }).then((r) => on && setData(r)).catch(() => on && setData(null)), 300);
    return () => { on = false; window.clearTimeout(h); };
  }, [q, qk]); // eslint-disable-line react-hooks/exhaustive-deps
  const name = (x: OkedSuggest["types"][number]) => (lang === "ru" ? x.name_ru : lang === "en" ? x.name_en : null) || x.name_uz;
  const types = data?.types ?? [];
  return <ClickAwayListener onClickAway={() => setOpen(false)}>
    <Box>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
        {pick && <Chip id="ctr-oked-chip" color="primary" variant="outlined" label={`OKED ${pick.label} · ${pick.type}`} onDelete={() => onPick(null)} />}
        <Box ref={anchor} onFocus={() => setOpen(true)} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>
          <SearchBox id="ctr-search" value={q} onChange={(v) => { onQ(v); setOpen(true); }} placeholder={t("ctr_search_oked")} sx={{ minWidth: { xs: 260, md: 380 } }} />
        </Box>
      </Stack>
      <Popper open={open && types.length > 0} anchorEl={anchor.current} placement="bottom-start" sx={{ zIndex: 1200 }}>
        <Paper elevation={6} id="ctr-oked-suggest" sx={{ mt: 0.5, width: 420, maxWidth: "94vw", maxHeight: 380, overflow: "auto", py: 0.5 }}>
          {types.map((x) => {
            const all = data!.by === "name" ? types.length === 1 || full.has(x.id) : full.has(x.id);
            const codes = all ? x.codes : x.codes.filter((c) => c.match);
            const toggle = () => setFull((s) => { const n = new Set(s); if (n.has(x.id)) n.delete(x.id); else n.add(x.id); return n; });
            return <Box key={x.id} data-type={x.name_uz}>
              <ButtonBase onClick={toggle} sx={{ width: "100%", px: 1.5, py: 0.75, justifyContent: "flex-start", gap: 1, "&:hover": { bgcolor: "action.hover" } }}>
                <Typography sx={{ fontWeight: 700, flex: 1, textAlign: "left" }}>{name(x)}</Typography>
                <Typography variant="caption" color="text.secondary">{t("ctr_oked_all", { n: x.codes.length })}</Typography>
                <ExpandMoreIcon fontSize="small" sx={{ transform: all ? "rotate(180deg)" : undefined, color: "text.secondary" }} />
              </ButtonBase>
              {codes.map((c) => <ButtonBase key={c.oked} disabled={!c.contracts} data-oked={c.oked}
                onClick={() => { onPick({ oked: c.oked, label: c.label, type: name(x) }); onQ(""); setOpen(false); }}
                sx={{ width: "100%", pl: 3, pr: 1.5, py: 0.5, justifyContent: "flex-start", gap: 1, "&:hover": { bgcolor: "action.hover" },
                  "&.Mui-disabled": { opacity: 0.5 } }}>
                <Typography sx={{ fontFamily: "ui-monospace, monospace", fontWeight: c.match ? 800 : 500, flex: 1, textAlign: "left" }}>{c.label}</Typography>
                <Typography variant="caption">{t("ctr_oked_n", { n: c.contracts })}</Typography>
                <Typography variant="caption" color="text.secondary" sx={{ minWidth: 96, textAlign: "right" }}>{t("ctr_oked_reg", { n: c.registry })}</Typography>
              </ButtonBase>)}
            </Box>;
          })}
        </Paper>
      </Popper>
    </Box>
  </ClickAwayListener>;
}
