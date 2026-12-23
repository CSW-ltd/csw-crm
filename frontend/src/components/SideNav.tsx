import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Box, Chip, IconButton, List, ListItemButton, ListItemIcon, ListItemText, ListSubheader, Paper, SwipeableDrawer, Tooltip, useMediaQuery } from "@mui/material";
import { useTheme } from "@mui/material/styles";
import MenuIcon from "@mui/icons-material/Menu";
import MenuOpenIcon from "@mui/icons-material/MenuOpen";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { useI18n } from "@/i18n/I18nContext";

/**
 * Chap menyu (sidebar) — tab'lar o'rniga (admin, manager, legal, buxgalter, GPS xodimi).
 * ☰ tepadagi doimiy panelda (DriverLayout), sahifa bilan surilmaydi; klaviaturada «M».
 * Katta ekran (lg+): menyu ochiq turadi, ☰ tor holatga (faqat ikonkalar) yig'adi — tanlov brauzerda eslab qolinadi.
 * Kichik ekran: ☰ yoki chap chetdan surish — chapdan chiqadi, bo'lim tanlangach yopiladi.
 */
interface Ctx { present: boolean; setPresent: (v: boolean) => void; collapsed: boolean; drawer: boolean; setDrawer: (v: boolean) => void; toggle: () => void }
const SideNavCtx = createContext<Ctx | null>(null);
const KEY = "csw:ui:sidenav-collapsed";
const WIDE = 240, NARROW = 64;

export function SideNavProvider({ children }: { children: ReactNode }) {
  const theme = useTheme();
  const big = useMediaQuery(theme.breakpoints.up("lg"));
  const [present, setPresent] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } });
  const toggle = useCallback(() => {
    if (big) setCollapsed((c) => { try { localStorage.setItem(KEY, c ? "0" : "1"); } catch { /* */ } return !c; });
    else setDrawer((o) => !o);
  }, [big]);
  useEffect(() => {
    if (!present) return;
    const on = (e: KeyboardEvent) => {
      if (e.key !== "m" && e.key !== "M" && e.key !== "м" && e.key !== "М") return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.closest("[role=dialog]"))) return;
      e.preventDefault();
      toggle();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [present, toggle]);
  const v = useMemo(() => ({ present, setPresent, collapsed, drawer, setDrawer, toggle }), [present, collapsed, drawer, toggle]);
  return <SideNavCtx.Provider value={v}>{children}</SideNavCtx.Provider>;
}

/** Tepadagi paneldagi ☰ — faqat sahifada SideNav bo'lsa ko'rinadi. */
export function SideNavButton() {
  const c = useContext(SideNavCtx);
  const { t } = useI18n();
  const theme = useTheme();
  const big = useMediaQuery(theme.breakpoints.up("lg"));
  if (!c?.present) return null;
  const opened = big ? !c.collapsed : c.drawer;
  return (
    <Tooltip title={`${t("gps_menu")} (M)`}>
      <IconButton id="sidenav-btn" aria-label={t("gps_menu")} aria-expanded={opened} onClick={c.toggle}
        sx={{ bgcolor: "primary.main", color: "primary.contrastText", borderRadius: 1.5, width: 44, height: 44, ml: -0.5,
          boxShadow: 2, "&:hover": { bgcolor: "primary.dark" } }}>
        {opened ? <MenuOpenIcon /> : <MenuIcon />}
      </IconButton>
    </Tooltip>
  );
}

export interface SideNavItem<T extends string> { id: T; label: string; icon: ReactNode; group?: string; divider?: boolean;
  badge?: [number, "error" | "warning"]; testId?: string }

/** Menyu + kontent tartibi — barcha portallar uchun yagona dizayn (2026-12-09): guruh sarlavhalari (item.group), yig'iladi, belgi-raqamlar. */
export function SideNav<T extends string>({ items, value, onPick, showGroups = true, navId, children }: {
  items: SideNavItem<T>[]; value: T | undefined; onPick: (v: T) => void; showGroups?: boolean; navId?: string; children: ReactNode }) {
  const c = useContext(SideNavCtx);
  const theme = useTheme();
  const big = useMediaQuery(theme.breakpoints.up("lg"));
  useEffect(() => { c?.setPresent(true); return () => c?.setPresent(false); }, [c?.setPresent]); // eslint-disable-line react-hooks/exhaustive-deps
  const narrow = big && !!c?.collapsed;
  const pick = (v: T) => { onPick(v); c?.setDrawer(false); };

  const list = (slim: boolean) => (
    <List dense component="nav" id={navId} sx={{ py: 0.5 }}>
      {items.map((n, i) => {
        const head = showGroups && !slim && n.group && n.group !== items[i - 1]?.group;
        const sep = (showGroups ? slim && i > 0 && n.group !== items[i - 1]?.group : n.divider) && i > 0;
        const b = n.badge && n.badge[0] > 0 ? n.badge : null;
        const btn = (
          <ListItemButton selected={value === n.id} onClick={() => pick(n.id)} id={n.testId} data-nav={n.id}
            sx={{ borderRadius: 1, mx: 0.5, justifyContent: slim ? "center" : undefined, px: slim ? 1 : 1.5 }}>
            <ListItemIcon sx={{ minWidth: slim ? 0 : 34, position: "relative" }}>{n.icon}
              {slim && b && <Box component="span" sx={{ position: "absolute", top: -4, right: -8, minWidth: 16, height: 16, px: 0.5, borderRadius: 8,
                bgcolor: `${b[1]}.main`, color: "#fff", fontSize: 10, fontWeight: 700, lineHeight: "16px", textAlign: "center" }}>{b[0] > 99 ? "99+" : b[0]}</Box>}
            </ListItemIcon>
            {!slim && <ListItemText primary={n.label} primaryTypographyProps={{ fontWeight: value === n.id ? 700 : 500, fontSize: 14, noWrap: true }} />}
            {!slim && b && <Chip size="small" color={b[1]} label={b[0] > 99 ? "99+" : b[0]} sx={{ height: 20, fontWeight: 700 }} />}
          </ListItemButton>);
        return <Box key={n.id}>
          {sep && <Box component="hr" sx={{ border: 0, borderTop: 1, borderColor: "divider", my: 0.5, mx: 1 }} />}
          {head && <ListSubheader disableSticky sx={{ lineHeight: "28px", mt: i ? 0.5 : 0, fontSize: 11, textTransform: "uppercase", letterSpacing: 0.6, bgcolor: "transparent" }}>{n.group}</ListSubheader>}
          {slim ? <Tooltip title={n.label} placement="right">{btn}</Tooltip> : btn}
        </Box>;
      })}
    </List>);

  return (
    <Box sx={{ display: "grid", gap: 2, alignItems: "start", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: `${narrow ? NARROW : WIDE}px minmax(0, 1fr)` },
      transition: "grid-template-columns .2s" }}>
      {big && <Paper variant="outlined" sx={{ position: "sticky", top: 76, maxHeight: "calc(100vh - 88px)", overflowY: "auto", overflowX: "hidden" }}>{list(narrow)}</Paper>}
      {!big && <SwipeableDrawer open={!!c?.drawer} onOpen={() => c?.setDrawer(true)} onClose={() => c?.setDrawer(false)} swipeAreaWidth={18}
        PaperProps={{ sx: { width: 270, pt: 1 } }}>{list(false)}</SwipeableDrawer>}
      <Box sx={{ minWidth: 0 }}><ErrorBoundary resetKey={value}>{children}</ErrorBoundary></Box>
    </Box>
  );
}
