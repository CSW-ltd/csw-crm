/** Jadvalni alohida oynada chop etish (A4 yotiq). Matn DOM orqali qo'yiladi — tashqi nomlar HTML bo'lib qolmaydi. */
export function printTables(title: string, sub: string, tables: { name?: string; head: string[]; rows: (string | number)[][]; bold?: number[] }[]): boolean {
  const win = window.open("", "_blank", "width=1200,height=900");
  if (!win) return false;
  const d = win.document;
  d.title = title;
  const st = d.createElement("style");
  st.textContent = "@page{size:A4 landscape;margin:10mm}body{font:12px Arial,sans-serif;margin:12px}h1{font-size:16px;margin:0 0 4px}h2{font-size:13px;margin:14px 0 6px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #999;padding:3px 6px;text-align:left}thead{display:table-header-group}tr{page-break-inside:avoid}.b td{font-weight:700}";
  d.head.appendChild(st);
  const add = (p: Element, tag: string, text?: string) => { const e = d.createElement(tag); if (text != null) e.textContent = text; p.appendChild(e); return e; };
  add(d.body, "h1", title);
  add(d.body, "div", sub);
  for (const x of tables) {
    if (x.name) add(d.body, "h2", x.name);
    const tb = add(d.body, "table");
    const hr = add(add(tb, "thead"), "tr");
    x.head.forEach((h) => add(hr, "th", h));
    const body = add(tb, "tbody");
    x.rows.forEach((r, i) => { const tr = add(body, "tr"); if (x.bold?.includes(i)) tr.className = "b"; r.forEach((c) => add(tr, "td", String(c))); });
  }
  win.focus();
  setTimeout(() => win.print(), 300);
  return true;
}
