import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Badge, Box, Button, ButtonBase, Dialog, IconButton, Stack, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from "@mui/material";
import EyeIcon from "@mui/icons-material/Visibility";
import CloseIcon from "@mui/icons-material/Close";
import PrevIcon from "@mui/icons-material/ChevronLeft";
import NextIcon from "@mui/icons-material/ChevronRight";
import PrintIcon from "@mui/icons-material/Print";
import { gpsApi } from "@/api/endpoints";
import { useI18n } from "@/i18n/I18nContext";
import type { Waybill } from "@/types";

/**
 * W: yo'l varaqasi (Путевой лист, namunaviy shakl № 4-c). Grafik saqlanganda har ishlaydigan mashina uchun shakllanadi.
 * Grafikda — varaqlar to'plami (macOS Finder kabi), ko'z belgisi → butun ekran, birma-bir ko'rish; har varaqni yoki oxirgi
 * betda hammasini chop etish. «Qisqa» — bitta bet + QR; «To'liq» — 4-c old va orqa tomoni (ikki tomonlama chop etish).
 * Varaq matni — rasmiy shakl kabi rus tilida; chop etish alohida oynada (faqat varaqlar va ularning CSS'i).
 */
type Mode = "short" | "full";
const MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const W_PX = 1123, H_PX = 794;  // A4 yotiq, 96 dpi

const CSS = `
.wb{width:297mm;height:210mm;box-sizing:border-box;padding:8mm 10mm;background:#fff;color:#000;font:10.5px/1.25 "Times New Roman",Times,serif;position:relative;overflow:hidden}
.wb *{box-sizing:border-box}
.wb table{border-collapse:collapse;width:100%}
.wb td,.wb th{border:1px solid #000;padding:2px 4px;vertical-align:top;font-weight:normal}
.wb th{text-align:center;vertical-align:middle;font-size:9.5px}
.wb .n th{font-size:8.5px;padding:0 2px}
.wb .h{height:20px}
.wb .t{font-weight:bold;text-align:center;letter-spacing:.06em}
.wb .u{border:0;border-bottom:1px solid #000;display:inline-block;min-width:40mm;padding:0 2px}
.wb .f{font-weight:bold;font-size:12px}
.wb .s{font-size:8.5px;color:#222}
.wb .row{display:flex;gap:6mm}
.wb .col{flex:1;min-width:0}
.wb .qr{width:30mm;height:30mm}
.wb .qr svg{width:100%;height:100%}
.wb .sig td{border:0;border-bottom:1px solid #000;height:18px}
.wb .sig td.l{border:0;white-space:nowrap;width:1%;padding-right:6px}
.wb .box{border:1px dashed #555;min-height:22mm;padding:2mm}
`;

const dateRu = (iso: string) => { const [y, m, d] = iso.split("-"); return `«${d}» ${MONTHS[Number(m) - 1]} ${y} г.`; };
const where = (w: Waybill) => [w.mahallas.join(", "), w.msp.length ? `МСП: ${w.msp.join(", ")}` : "", w.kon.length ? `Контейнеры: ${w.kon.join(", ")}` : "",
  w.service === "legal" && !w.mahallas.length ? "Юридические лица (по заявкам)" : "", w.task, w.note].filter(Boolean).join("; ");
const blank = (n: number, cols: number) => Array.from({ length: n }, (_, i) => <tr key={i} className="h">{Array.from({ length: cols }, (_, j) => <td key={j} />)}</tr>);

function Head({ w, full }: { w: Waybill; full?: boolean }) {
  return <div className="row" style={{ alignItems: "flex-start" }}>
    <div className="col" style={{ maxWidth: "70mm" }}>
      <div className="s">Место для штампа предприятия</div>
      <div className="f" style={{ marginTop: 2 }}>{w.provider || " "}</div>
      <div className="s">{w.region}</div>
    </div>
    <div className="col" style={{ textAlign: "center" }}>
      {full && <div className="s">4-серия</div>}
      <div className="f" style={{ fontSize: 15 }}>ПУТЕВОЙ ЛИСТ № {w.number}</div>
      <div className="f">ГРУЗОВОГО АВТОМОБИЛЯ</div>
      <div style={{ marginTop: 2 }}>{dateRu(w.day)}</div>
    </div>
    <div className="col" style={{ textAlign: "right", maxWidth: "70mm" }}>
      <div className="s" style={{ textDecoration: "underline" }}>Типовая межведомственная форма № 4-с</div>
    </div>
  </div>;
}

function Qr({ w }: { w: Waybill }) {
  return <div style={{ textAlign: "center" }}>
    <div className="qr" dangerouslySetInnerHTML={{ __html: w.qr }} />
    <div className="s">Проверка: QR · № {w.number}</div>
  </div>;
}

function Task({ w, rows }: { w: Waybill; rows: number }) {
  return <table style={{ marginTop: "3mm" }}>
    <thead>
      <tr><th colSpan={8} className="t">З А Д А Н И Е &nbsp; В О Д И Т Е Л Ю</th></tr>
      <tr><th style={{ width: "17%" }}>в чьё распоряжение</th><th style={{ width: "8%" }}>время прибыт., час.,мин.</th><th>откуда взять груз</th>
        <th style={{ width: "14%" }}>куда доставить груз</th><th style={{ width: "13%" }}>наименование груза</th>
        <th style={{ width: "6%" }}>кол. ез-док с грузом</th><th style={{ width: "6%" }}>расст., км</th><th style={{ width: "6%" }}>перевез-ти тонн</th></tr>
      <tr className="n"><th>16</th><th>17</th><th>18</th><th>19</th><th>20</th><th>21</th><th>22</th><th>23</th></tr>
    </thead>
    <tbody>
      <tr><td>{w.district}{w.service === "individual" ? " — население (МФЙ)" : " — юридические лица"}</td><td />
        <td>{where(w)}</td><td>{w.poligon.join(", ") || "Полигон ТБО"}</td><td>{w.cargo}</td><td /><td /><td /></tr>
      {blank(rows, 8)}
    </tbody>
  </table>;
}

function Work() {
  return <table>
    <thead>
      <tr><th colSpan={6} className="t">Работа водителя и автомобиля</th></tr>
      <tr><th rowSpan={2}>операция</th><th colSpan={2}>время по графику</th><th rowSpan={2}>нул. пробег, км</th><th rowSpan={2}>показания спидометра</th>
        <th rowSpan={2}>время фактическое чис.,мес.,час.,мин.</th></tr>
      <tr><th>час.</th><th>мин.</th></tr>
      <tr className="n"><th>1</th><th>2</th><th>3</th><th>4</th><th>5</th><th>6</th></tr>
    </thead>
    <tbody>
      <tr className="h"><td>выезд из гар.</td><td /><td /><td /><td /><td /></tr>
      <tr className="h"><td>возвр. в гар.</td><td /><td /><td /><td /><td /></tr>
    </tbody>
  </table>;
}

function Fuel({ full }: { full?: boolean }) {
  return <table style={{ marginTop: "2mm" }}>
    <thead>
      <tr><th colSpan={full ? 9 : 6} className="t">Движение горючего, литр.</th></tr>
      <tr><th rowSpan={2}>марка горючего</th>{full && <th rowSpan={2}>код марки</th>}<th rowSpan={2}>выдано</th><th colSpan={2}>остаток при</th>
        <th rowSpan={2}>сдано</th>{full && <><th rowSpan={2}>коэф. изм. нормы</th><th colSpan={2}>время раб., час</th></>}</tr>
      <tr><th>выезде</th><th>возврате</th>{full && <><th>спецобор</th><th>двигатель</th></>}</tr>
      {full && <tr className="n">{[7, 8, 9, 10, 11, 12, 13, 14, 15].map((x) => <th key={x}>{x}</th>)}</tr>}
    </thead>
    <tbody>{blank(1, full ? 9 : 6)}</tbody>
  </table>;
}

function Sign({ rows }: { rows: [string, string][] }) {
  return <table className="sig"><tbody>{rows.map(([l, r], i) => <tr key={i}><td className="l">{l}</td><td>{r}</td></tr>)}</tbody></table>;
}

/** «Qisqa» — bitta bet: asosiy maydonlar, topshiriq, poligon belgisi uchun joy, imzolar va QR. */
function ShortSheet({ w }: { w: Waybill }) {
  return <div className="wb">
    <Head w={w} />
    <div className="row" style={{ marginTop: "4mm" }}>
      <div className="col">
        <table><tbody>
          <tr><td style={{ width: "28%" }}>Автомобиль</td><td><b>{w.model}</b> · гос. № <b>{w.plate}</b></td></tr>
          <tr><td>Водитель</td><td><b>{w.driver || " "}</b></td></tr>
          <tr><td>Колонна</td><td>{w.district}</td></tr>
          <tr className="h"><td>Режим работы</td><td /></tr>
        </tbody></table>
        <Fuel />
      </div>
      <div className="col"><Work /></div>
    </div>
    <Task w={w} rows={2} />
    <div className="row" style={{ marginTop: "3mm" }}>
      <div className="col">
        <Sign rows={[["Водительское удостоверение проверил, задание выдал (диспетчер)", ""],
          ["Автомобиль технически исправен, выезд разрешён (механик)", ""], ["Водитель по состоянию здоровья к управлению допущен", ""]]} />
      </div>
      <div className="col">
        <Sign rows={[["Автомобиль принял (водитель)", ""], ["При возврате автомобиль исправен / не исправен", ""],
          ["Сдал водитель", ""], ["Принял механик", ""]]} />
      </div>
      <div style={{ width: "48mm" }}>
        <div className="s">Отметки полигона (въезд / выезд)</div>
        <div className="box" />
      </div>
      <div style={{ width: "32mm" }}><Qr w={w} /></div>
    </div>
  </div>;
}

/** «To'liq» — 4-c old tomoni. */
function FullFront({ w }: { w: Waybill }) {
  const line = (label: string, val: string, sub: string) => <tr><td style={{ border: 0, width: "22%" }}>{label}</td>
    <td style={{ border: 0, borderBottom: "1px solid #000" }}><b>{val}</b><div className="s" style={{ textAlign: "center" }}>{sub}</div></td>
    <td style={{ border: 0, width: "12%" }}>Гар. №</td><td style={{ width: "14%" }} /></tr>;
  return <div className="wb">
    <Head w={w} full />
    <div className="row" style={{ marginTop: "3mm" }}>
      <div className="col">
        <div>Режим работы <span className="u" style={{ minWidth: "60mm" }}> </span></div>
        <div style={{ margin: "2px 0" }}>Колонна <span className="u" style={{ minWidth: "40mm" }}>{w.district}</span> Бригада <span className="u" style={{ minWidth: "20mm" }}> </span></div>
        <table><tbody>
          {line("Автомобиль", `${w.model} ${w.plate}`, "марка, гос. №, тип")}
          {line("Водитель 1", w.driver, "ф., и., о., № служ. удост., класс")}
          {line("Водитель 2", "", "ф., и., о., № служ. удост., класс")}
          {line("Прицеп 1", "", "марка, гос. №")}
          {line("Прицеп 2", "", "марка, гос. №")}
        </tbody></table>
        <div style={{ marginTop: 2 }}>Сопровождающие лица: <span className="u" style={{ minWidth: "90mm" }}> </span></div>
      </div>
      <div className="col"><Work /><Fuel full />
        <table style={{ marginTop: "2mm" }}><tbody><tr className="h"><td style={{ width: "22%" }}>подписи:</td><td>заправщика</td><td>механ</td><td>механ</td><td>диспетчера</td></tr></tbody></table>
      </div>
    </div>
    <Task w={w} rows={3} />
    <div className="row" style={{ marginTop: "2mm" }}>
      <div className="col"><Sign rows={[["Водительское удостов. проверил, задание выдал, выдать горючего ____ литр.", ""], ["Подпись диспетчера", ""],
        ["Водитель по сост. здоровья к управлению допущен, подпись", ""]]} /></div>
      <div className="col"><Sign rows={[["Автомобиль технически исправен. Выезд разрешён, подп. механика", ""], ["Автомобиль принял, подп. водителя", ""],
        ["При возврате автомобиль исправен / не исправен. Сдал водитель", ""], ["Принял механик", ""]]} /></div>
      <div style={{ width: "32mm" }}><Qr w={w} /></div>
    </div>
  </div>;
}

/** «To'liq» — 4-c orqa tomoni (qo'lda to'ldiriladi). */
function FullBack({ w }: { w: Waybill }) {
  return <div className="wb">
    <div className="s" style={{ textAlign: "right" }}>Путевой лист № {w.number} · {w.plate}</div>
    <table>
      <thead>
        <tr><th colSpan={5} className="t">ПОСЛЕДОВАТЕЛЬНОСТЬ ВЫПОЛНЕНИЯ ЗАДАНИЯ</th></tr>
        <tr><th style={{ width: "6%" }}>№ ездок</th><th>Номера приложенных товарно-транспортных накладных</th><th style={{ width: "12%" }}>Время прибытия час.,мин.</th>
          <th style={{ width: "16%" }}>Подпись и печать грузоотправителя</th><th style={{ width: "30%" }}>Отметки автопредприятия</th></tr>
        <tr className="n"><th>24</th><th>25</th><th>26</th><th>27</th><th>28</th></tr>
      </thead>
      <tbody>{blank(9, 5)}</tbody>
    </table>
    <div style={{ margin: "1mm 0 2mm" }}>ТТН в количестве <span className="u"> </span> шт. &nbsp; Сдал водитель <span className="u"> </span> &nbsp; Принял диспетчер <span className="u"> </span></div>
    <div className="row">
      <div className="col">
        <table>
          <thead>
            <tr><th colSpan={5} className="t">Простои на линии</th></tr>
            <tr><th rowSpan={2}>Наименование</th><th rowSpan={2}>Код</th><th colSpan={2}>Дата и время</th><th rowSpan={2}>Подпись отв. лица</th></tr>
            <tr><th>Начало</th><th>Окончание</th></tr>
            <tr className="n"><th>29</th><th>30</th><th>31</th><th>32</th><th>33</th></tr>
          </thead>
          <tbody>{blank(4, 5)}</tbody>
        </table>
      </div>
      <div className="col"><div className="f">ТАКСИРОВКА</div>{[0, 1, 2, 3, 4].map((i) => <div key={i} className="u" style={{ display: "block", height: 18 }} />)}</div>
    </div>
    <table style={{ marginTop: "2mm" }}>
      <thead>
        <tr><th colSpan={18} className="t">Результаты работы автомобиля и прицепов</th><th colSpan={2}>зарплата</th></tr>
        <tr><th colSpan={2}>Расход горючего (литров)</th><th colSpan={7}>Время в наряде, час.,мин.</th><th rowSpan={2}>Кол-во ездок с грузом</th>
          <th colSpan={4}>Пробег, км</th><th colSpan={2}>Перевезено, тонн</th><th colSpan={2}>Выполнено, ткм</th><th rowSpan={2}>Код</th><th rowSpan={2}>Сумма</th></tr>
        <tr className="n"><th>По норме</th><th>Факт.</th><th>Всего авто</th><th>Прицепа</th><th>В движ.</th><th>В простое</th><th>Подгот.</th><th>Сверх-норма</th><th>По техн.</th>
          <th>Общий авто</th><th>Прицепа</th><th>С грузом авто</th><th>Прицепа</th><th>Всего</th><th>На прицепах</th><th>Всего</th><th>На прицепах</th></tr>
        <tr className="n">{Array.from({ length: 20 }, (_, i) => <th key={i}>{34 + i}</th>)}</tr>
      </thead>
      <tbody>{blank(2, 20)}</tbody>
    </table>
    <div style={{ marginTop: "2mm" }}>Коды марок: автомобиля <span className="u" style={{ minWidth: "30mm" }}> </span> &nbsp; Прицепов <span className="u" style={{ minWidth: "30mm" }}> </span>
      &nbsp; Автомоб. дни в работе <span className="u" style={{ minWidth: "20mm" }}> </span></div>
  </div>;
}

const pages = (w: Waybill, mode: Mode) => mode === "short" ? [<ShortSheet key="s" w={w} />] : [<FullFront key="f" w={w} />, <FullBack key="b" w={w} />];

/** Alohida oynada chop etish: faqat varaqlar, A4 yotiq, har bet yangi qog'ozda. */
function printSheets(list: Waybill[], mode: Mode, title: string) {
  const body = renderToStaticMarkup(<>{list.flatMap((w) => pages(w, mode)).map((p, i) => <div key={i} className="pg">{p}</div>)}</>);
  const win = window.open("", "_blank", "width=1200,height=900");
  if (!win) return;
  win.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>${title}</title><style>${CSS}
@page{size:A4 landscape;margin:0}body{margin:0}.pg{page-break-after:always}.pg:last-child{page-break-after:auto}
@media screen{body{background:#777}.pg{margin:10px auto;width:297mm;box-shadow:0 2px 12px rgba(0,0,0,.4)}}</style></head><body>${body}</body></html>`);
  win.document.close();
  win.focus();
  setTimeout(() => win.print(), 300);
}

/** Varaqni ekran kengligiga moslab ko'rsatadi. */
function Scaled({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [k, setK] = useState(1);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => setK(Math.min(1.25, (el.clientWidth - 16) / W_PX));
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return <Box ref={ref} sx={{ width: "100%" }}>
    <Box sx={{ width: W_PX * k, height: H_PX * k, mx: "auto", mb: 2, boxShadow: 6, bgcolor: "#fff" }}>
      <Box sx={{ width: W_PX, height: H_PX, transform: `scale(${k})`, transformOrigin: "top left" }}>{children}</Box>
    </Box>
  </Box>;
}

/** Butun ekranli ko'rish: ← → (klaviatura ham), har varaqni chop etish, oxirgi betda — hammasini. */
function Viewer({ list, start, onClose }: { list: Waybill[]; start: number; onClose: () => void }) {
  const { t } = useI18n();
  const [i, setI] = useState(start);
  const [mode, setMode] = useState<Mode>("short");
  const last = i === list.length - 1;
  const go = useCallback((d: number) => setI((x) => Math.max(0, Math.min(list.length - 1, x + d))), [list.length]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [go]);
  const w = list[i];
  return <Dialog fullScreen open onClose={onClose} PaperProps={{ sx: { bgcolor: "grey.900" } }} id="wb-viewer">
    <style>{CSS}</style>
    <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ px: 2, py: 1, bgcolor: "grey.800", color: "common.white" }}>
      <Typography sx={{ fontWeight: 700 }}>{t("wb_title")} — № {w.number} · {w.plate}</Typography>
      <ToggleButtonGroup size="small" exclusive value={mode} onChange={(_, v: Mode | null) => v && setMode(v)}
        sx={{ bgcolor: "grey.100", ml: 1 }} id="wb-mode">
        <ToggleButton value="short">{t("wb_short")}</ToggleButton><ToggleButton value="full">{t("wb_full")}</ToggleButton>
      </ToggleButtonGroup>
      <Box sx={{ flex: 1 }} />
      <IconButton color="inherit" onClick={() => go(-1)} disabled={i === 0} aria-label="prev"><PrevIcon /></IconButton>
      <Typography data-wb-page>{t("wb_page", { i: i + 1, n: list.length })}</Typography>
      <IconButton color="inherit" onClick={() => go(1)} disabled={last} aria-label="next"><NextIcon /></IconButton>
      <Button variant="outlined" color="inherit" startIcon={<PrintIcon />} onClick={() => printSheets([w], mode, `№ ${w.number}`)} id="wb-print-one">
        {t("wb_print")}</Button>
      {last && <Button variant="contained" color="error" disableElevation startIcon={<PrintIcon />} id="wb-print-all"
        onClick={() => printSheets(list, mode, t("wb_title"))}>{t("wb_print_all", { n: list.length })}</Button>}
      <IconButton color="inherit" onClick={onClose} aria-label="close"><CloseIcon /></IconButton>
    </Stack>
    <Box sx={{ flex: 1, overflow: "auto", p: 2 }}>
      {pages(w, mode).map((p, j) => <Scaled key={`${w.id}-${mode}-${j}`}>{p}</Scaled>)}
      {last && <Stack alignItems="center" sx={{ pb: 3 }}>
        <Button size="large" variant="contained" color="error" disableElevation startIcon={<PrintIcon />}
          onClick={() => printSheets(list, mode, t("wb_title"))}>{t("wb_print_all", { n: list.length })}</Button></Stack>}
    </Box>
  </Dialog>;
}

/** Grafik ustida: varaqlar to'plami (pile of sheets) va qizil ko'z belgisi. */
export function WaybillPile({ district, day, refresh }: { district: number; day: string; refresh: number }) {
  const { t } = useI18n();
  const [list, setList] = useState<Waybill[] | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { gpsApi.waybills(day, district).then(setList).catch(() => setList(null)); }, [day, district, refresh]);
  if (!list?.length) return null;
  const sheet = (rot: number, dx: number, z: number) => <Box sx={{ position: "absolute", inset: 0, bgcolor: "#fff", border: 1, borderColor: "grey.400",
    borderRadius: 0.5, boxShadow: 2, transform: `translate(${dx}px, 0) rotate(${rot}deg)`, zIndex: z }} />;
  return <>
    <Stack direction="row" spacing={2} alignItems="center" sx={{ mb: 1.5 }} id="wb-pile">
      <Tooltip title={t("wb_open")}>
        <ButtonBase onClick={() => setOpen(true)} sx={{ position: "relative", width: 92, height: 66, borderRadius: 1 }} aria-label={t("wb_open")}>
          {list.length > 2 && sheet(-8, -4, 1)}
          {list.length > 1 && sheet(5, 3, 2)}
          <Box sx={{ position: "absolute", inset: 0, bgcolor: "#fff", border: 1, borderColor: "grey.500", borderRadius: 0.5, boxShadow: 3, zIndex: 3,
            p: 0.75, textAlign: "left", overflow: "hidden" }}>
            <Typography sx={{ fontSize: 8, fontWeight: 700, color: "#000", lineHeight: 1.2 }}>ПУТЕВОЙ ЛИСТ № {list[0].number}</Typography>
            {[0, 1, 2, 3].map((k) => <Box key={k} sx={{ height: 3, bgcolor: "grey.300", mt: 0.5, width: `${90 - k * 15}%` }} />)}
          </Box>
          <Badge badgeContent={list.length} color="primary" max={999} sx={{ position: "absolute", top: -2, right: -2, zIndex: 5 }} />
          <Box sx={{ position: "absolute", zIndex: 4, width: 34, height: 34, borderRadius: "50%", bgcolor: "error.main", color: "#fff",
            display: "grid", placeItems: "center", boxShadow: 3, left: "50%", top: "50%", transform: "translate(-50%, -50%)" }}>
            <EyeIcon fontSize="small" /></Box>
        </ButtonBase>
      </Tooltip>
      <Box>
        <Typography sx={{ fontWeight: 700 }}>{t("wb_pile", { n: list.length })}</Typography>
        <Typography variant="caption" color="text.secondary">{t("wb_pile_hint")}</Typography>
      </Box>
    </Stack>
    {open && <Viewer list={list} start={0} onClose={() => setOpen(false)} />}
  </>;
}
