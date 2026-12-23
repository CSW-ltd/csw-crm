import { Component, type ErrorInfo, type ReactNode } from "react";
import { Alert, Button, Typography } from "@mui/material";
import { useI18n } from "@/i18n/I18nContext";
import { useAppSelector } from "@/store";

/** Bo'limdagi xato butun ilovani oqartirmasin (2026-12-23): o'rniga xabar va «Qayta yuklash», menyu ishlayveradi.
 *  `resetKey` o'zgarsa (boshqa bo'lim) — qaytadan chiziladi. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: unknown }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: unknown) { return { error: error instanceof Error ? error : new Error(String(error)) }; }
  componentDidCatch(error: unknown, info: ErrorInfo) { console.error("Bo'lim xatosi:", error, info.componentStack); }
  componentDidUpdate(prev: { resetKey?: unknown }) { if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null }); }
  render() { return this.state.error ? <Crashed error={this.state.error} /> : this.props.children; }
}

function Crashed({ error }: { error: Error }) {
  const { t } = useI18n();
  const me = useAppSelector((s) => s.auth.user);
  return <Alert severity="error" id="section-crashed" sx={{ m: 1 }}
    action={<Button color="inherit" size="small" data-action="crash-reload" onClick={() => window.location.reload()}>{t("crash_reload")}</Button>}>
    {t("crash_text")}
    {(me?.role === "admin" || me?.is_head) && <Typography variant="caption" component="div" sx={{ mt: 0.5, wordBreak: "break-word" }}>{error.message}</Typography>}
  </Alert>;
}
