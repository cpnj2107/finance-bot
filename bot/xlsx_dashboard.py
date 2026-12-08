"""Sheet "Dashboard" bergaya modern untuk file export Excel.

Nilai di sheet ini adalah snapshot saat export (bukan rumus), supaya tampil sama persis di
Excel, Google Sheets, WPS, maupun pratinjau di HP yang tidak menghitung rumus.
Grafik memakai chart Excel asli sehingga tetap bisa diedit.
"""
from __future__ import annotations

import re
from datetime import date

from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.chart.text import RichText
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.text import CharacterProperties, Paragraph, ParagraphProperties
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break
from openpyxl.worksheet.worksheet import Worksheet

from .db import DB
from .utils import now

# ---------------------------------------------------------------- palet
INK, INK2, INK3 = "191919", "666666", "8A8A8A"
ACCENT = "2370CD"
BLUE, ORANGE = "257DE0", "F47230"
GOOD_T, BAD_T, WARN_T = "006C10", "B3261E", "8A5A00"
GOOD, WARN, CRIT = "0AAC23", "FBB315", "DC3C3D"
CARD = "F5F7FA"
LINE = "E3E6EB"
HEAD_FILL = "EEF2F7"
FONT = "Calibri"
RP = '"Rp"#,##0;[Red]-"Rp"#,##0'
RP_SIGN = '+"Rp"#,##0;[Red]-"Rp"#,##0;"Rp"0'

thin = Side(style="thin", color=LINE)


def f(size=10, bold=False, color=INK, italic=False):
    return Font(name=FONT, size=size, bold=bold, color=color, italic=italic)


def fill(hex_):
    return PatternFill("solid", fgColor=hex_)


COLS = 13  # B..N dipakai konten


# ---------------------------------------------------------------- helpers
def _section(ws: Worksheet, row: int, col: int, title: str, hint: str = "") -> int:
    ws.cell(row, col, title).font = f(12, True)
    if hint:
        ws.cell(row + 1, col, hint).font = f(9, color=INK2)
        return row + 2
    return row + 1


def _table(ws: Worksheet, row: int, col: int, headers: list[str], rows: list[list], formats: dict[int, str] | None = None,
           align_right: set[int] | None = None) -> tuple[int, int]:
    """Tulis tabel bergaya; return (baris_awal_data, baris_akhir_data)."""
    formats = formats or {}
    align_right = align_right or set(formats)
    for j, h in enumerate(headers):
        c = ws.cell(row, col + j, h)
        c.font = f(9, True, INK2)
        c.fill = fill(HEAD_FILL)
        c.border = Border(bottom=Side(style="thin", color="C2C2C2"))
        c.alignment = Alignment(horizontal="right" if j in align_right else "left", vertical="center")
    ws.row_dimensions[row].height = 20
    for i, r in enumerate(rows, 1):
        for j, v in enumerate(r):
            c = ws.cell(row + i, col + j, v)
            c.font = f(10)
            c.border = Border(bottom=thin)
            c.alignment = Alignment(horizontal="right" if j in align_right else "left", vertical="center")
            if j in formats:
                c.number_format = formats[j]
        ws.row_dimensions[row + i].height = 18
    return row + 1, row + len(rows)


def _axis_text(size=900, color=INK2):
    cp = CharacterProperties(sz=size, solidFill=color, latin=None)
    return RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=cp), endParaRPr=cp)])


def _style_chart(ch, height_cm: float, width_cm: float, legend: bool):
    ch.height, ch.width = height_cm, width_cm
    ch.style = 2
    ch.x_axis.delete = False
    ch.y_axis.delete = False
    ch.x_axis.txPr = _axis_text()
    ch.y_axis.txPr = _axis_text()
    ch.y_axis.majorGridlines.spPr = GraphicalProperties(ln=LineProperties(solidFill="E7E7E7", w=6350))
    ch.x_axis.spPr = GraphicalProperties(ln=LineProperties(solidFill="C2C2C2", w=6350))
    ch.y_axis.spPr = GraphicalProperties(ln=LineProperties(noFill=True))
    if legend:
        ch.legend.position = "t"
        ch.legend.txPr = _axis_text(900, INK2)
    else:
        ch.legend = None
    ch.graphical_properties = GraphicalProperties(ln=LineProperties(noFill=True))


def _color_series(s, hex_):
    s.graphicalProperties.solidFill = hex_
    s.graphicalProperties.line.noFill = True


def _card(ws: Worksheet, r: int, c: int, span: int, label: str, value, fmt: str, sub: str, sub_color=INK2,
          accent=ACCENT, value_color=INK):
    cells = [(r, label, f(9, color=INK2)), (r + 1, value, f(17, True, value_color)), (r + 2, sub, f(9, color=sub_color))]
    for rr, v, fnt in cells:
        ws.merge_cells(start_row=rr, start_column=c, end_row=rr, end_column=c + span - 1)
        cell = ws.cell(rr, c, v)
        cell.font = fnt
        cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        if rr == r + 1:
            cell.number_format = fmt
    for rr in range(r, r + 3):
        for cc in range(c, c + span):
            cell = ws.cell(rr, cc)
            cell.fill = fill(CARD)
            left = Side(style="thick", color=accent) if cc == c else None
            cell.border = Border(left=left, top=thin if rr == r else None, bottom=thin if rr == r + 2 else None,
                                 right=thin if cc == c + span - 1 else None)


def _delta(pct: float | None, good_when_up: bool) -> tuple[str, str]:
    if pct is None:
        return "Belum ada pembanding", INK2
    if abs(pct) < 0.5:
        return "≈ sama dengan periode lalu", INK2
    up = pct > 0
    good = up == good_when_up
    return f"{'▲' if up else '▼'} {abs(pct):.1f}% vs periode setara sebelumnya".replace(".", ","), GOOD_T if good else BAD_T


def _plain(html: str) -> list[str]:
    txt = re.sub(r"<br\s*/?>", "\n", html)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = txt.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    lines = [ln.strip() for ln in txt.split("\n")]
    return [ln for ln in lines[1:] if ln]  # buang judul


# ---------------------------------------------------------------- main
def build_dashboard(wb, db: DB, uid: int, start: date, end: date) -> Worksheet:
    from .web import summary  # impor di sini untuk menghindari impor melingkar

    s = summary(db, uid, {"period": "custom", "start": start.isoformat(), "end": end.isoformat()})
    user = db.user(uid)
    ws = wb.create_sheet("Dashboard", 0)
    data = wb.create_sheet("Data Grafik", 1)
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 100
    ws.column_dimensions["A"].width = 2.5
    for i in range(2, 2 + COLS):
        ws.column_dimensions[get_column_letter(i)].width = 12.5
    ws.column_dimensions[get_column_letter(2 + COLS)].width = 2.5

    t, b = s["totals"], s["balance"]
    # ---------- judul
    ws["B2"] = "Laporan Keuangan"
    ws["B2"].font = f(20, True)
    ws["B3"] = (f"{s['period']['label']}  ·  {t['count']} transaksi  ·  "
                f"{(user['name'] or '') + '  ·  ' if user else ''}dibuat {now():%d/%m/%Y %H:%M}")
    ws["B3"].font = f(10, color=INK2)
    ws.row_dimensions[2].height = 30

    # ---------- kartu KPI (4 kartu x 3 kolom, celah 1 kolom)
    r = 5
    d_inc, c_inc = _delta(s["compare"]["income"], True)
    d_exp, c_exp = _delta(s["compare"]["expense"], False)
    rate = t["savings_rate"]
    rate_txt = "Belum ada pemasukan" if rate is None else f"Rasio tabungan {rate:.0f}% (ideal ≥ 20%)"
    rate_col = INK2 if rate is None else (GOOD_T if rate >= 20 else BAD_T if rate < 0 else INK2)
    proj = t["projection"]
    sub_bal = (f"Kekayaan bersih Rp{b['net_worth']:,.0f}".replace(",", ".")
               if (b["hutang"] or b["piutang"]) else f"{len(s['accounts'])} dompet")
    _card(ws, r, 2, 3, "PEMASUKAN", t["income"], RP, d_inc, c_inc, accent=BLUE)
    _card(ws, r, 5, 3, "PENGELUARAN", t["expense"], RP, d_exp, c_exp, accent=ORANGE)
    _card(ws, r, 8, 3, "SELISIH (MASUK − KELUAR)", t["net"], RP_SIGN, rate_txt, rate_col, accent=GOOD,
          value_color=GOOD_T if t["net"] >= 0 else BAD_T)
    _card(ws, r, 11, 4, "TOTAL SALDO SEMUA DOMPET", b["total"], RP, sub_bal, accent=INK3)
    for rr, h in ((r, 18), (r + 1, 30), (r + 2, 18)):
        ws.row_dimensions[rr].height = h
    # baris info tambahan
    info = f"Rata-rata pengeluaran Rp{t['avg_per_day']:,.0f}/hari".replace(",", ".")
    if proj:
        info += f"  ·  proyeksi akhir periode Rp{proj:,.0f} (transaksi besar ≥Rp500.000 tidak dikalikan)".replace(",", ".")
    ws.cell(r + 3, 2, info).font = f(9, color=INK2, italic=True)

    # ---------- data untuk grafik (sheet Data Grafik)
    data.sheet_view.showGridLines = True
    for col, w in zip("ABCDEFGHIJK", (26, 16, 16, 4, 14, 16, 16, 4, 26, 16, 16)):
        data.column_dimensions[col].width = w

    # kategori
    cats = s["categories"]
    tot_real = sum(c["total"] for c in cats)
    tot_exp = tot_real or 1
    if len(cats) > 9:
        rest = cats[8:]
        cats = cats[:8] + [{"icon": "📦", "name": f"Lainnya ({len(rest)} kategori)",
                            "total": sum(c["total"] for c in rest), "n": sum(c["n"] for c in rest)}]
    r = 10
    r = _section(ws, r, 2, "Pengeluaran per kategori", f"Total Rp{tot_real:,.0f}".replace(",", "."))
    cat_rows = [[f"{c['icon']} {c['name']}", c["total"], c["total"] / tot_exp, c["n"]] for c in cats]
    if cat_rows:
        d0, d1 = _table(ws, r, 2, ["Kategori", "Total", "%", "Transaksi"], cat_rows, {1: RP, 2: "0%", 3: "0"})
        ws.column_dimensions["B"].width = 24
        ws.conditional_formatting.add(f"D{d0}:D{d1}", DataBarRule(start_type="num", start_value=0, end_type="num",
                                                                   end_value=1, color=BLUE, showValue=True))
        # grafik batang horizontal (data dibalik agar terbesar di atas)
        data["A1"], data["B1"] = "Kategori", "Pengeluaran"
        for i, c in enumerate(reversed(cats), 2):
            data.cell(i, 1, f"{c['icon']} {c['name']}")
            data.cell(i, 2, c["total"]).number_format = RP
        ch = BarChart()
        ch.type, ch.grouping, ch.gapWidth = "bar", "clustered", 60
        ch.add_data(Reference(data, min_col=2, min_row=1, max_row=len(cats) + 1), titles_from_data=True)
        ch.set_categories(Reference(data, min_col=1, min_row=2, max_row=len(cats) + 1))
        _style_chart(ch, max(6.5, 0.85 * len(cats) + 2), 15.5, legend=False)
        ch.y_axis.number_format = '#,##0,,"jt";;0'
        ch.y_axis.majorGridlines.spPr = GraphicalProperties(ln=LineProperties(solidFill="E7E7E7", w=6350))
        _color_series(ch.series[0], BLUE)
        ws.add_chart(ch, f"H{r}")
        end_row = max(d1, r + int(max(6.5, 0.85 * len(cats) + 2) / 0.53))
    else:
        ws.cell(r, 2, "Belum ada pengeluaran di periode ini.").font = f(10, color=INK2)
        end_row = r
    r = end_row + 3

    # ---------- perbandingan per kategori vs periode pembanding (halaman cetak sendiri)
    cmp_rows_src = s["category_compare"][:10]
    if cmp_rows_src:
        ws.row_breaks.append(Break(id=r - 2))
        c = s["compare"]
        fd = lambda iso: date.fromisoformat(iso).strftime("%d/%m")  # noqa: E731
        r = _section(ws, r, 2, "Perbandingan per kategori",
                     f"{fd(s['period']['start'])}–{fd(c['cur_end'])} vs {fd(c['prev_start'])}–{fd(c['prev_end'])}"
                     + (" (jumlah hari setara)" if s["period"]["is_current"] else ""))
        rows = []
        for x in cmp_rows_src:
            ch_txt = ("baru" if x["pct"] is None else "sama" if abs(x["pct"]) < 0.5 else
                      f"{'▲' if x['pct'] > 0 else '▼'} {abs(x['pct']):.0f}%")
            rows.append([f"{x['icon']} {x['name']}", x["current"], x["previous"], x["diff"], ch_txt])
        d0, d1 = _table(ws, r, 2, ["Kategori", "Periode ini", "Pembanding", "Selisih", "Perubahan"], rows,
                        {1: RP, 2: RP, 3: '+"Rp"#,##0;-"Rp"#,##0;"Rp"0'}, align_right={1, 2, 3, 4})
        for i, x in enumerate(cmp_rows_src):
            col = BAD_T if x["diff"] > 0 else GOOD_T if x["diff"] < 0 else INK2
            ws.cell(d0 + i, 5).font = f(10, False, col)
            ws.cell(d0 + i, 6).font = f(10, True, col)
        data["I1"], data["J1"], data["K1"] = "Kategori", "Periode ini", "Pembanding"
        for i, x in enumerate(reversed(cmp_rows_src), 2):
            data.cell(i, 9, f"{x['icon']} {x['name']}")
            data.cell(i, 10, x["current"]).number_format = RP
            data.cell(i, 11, x["previous"]).number_format = RP
        n = len(cmp_rows_src)
        ch = BarChart()
        ch.type, ch.grouping, ch.gapWidth, ch.overlap = "bar", "clustered", 50, -5
        ch.add_data(Reference(data, min_col=10, max_col=11, min_row=1, max_row=n + 1), titles_from_data=True)
        ch.set_categories(Reference(data, min_col=9, min_row=2, max_row=n + 1))
        h_cm = max(7, 1.1 * n + 2)
        _style_chart(ch, h_cm, 15.5, legend=True)
        ch.y_axis.number_format = '#,##0,,"jt";;0'
        _color_series(ch.series[0], BLUE)
        _color_series(ch.series[1], "B4B9C2")
        ws.add_chart(ch, f"H{r - 2}")
        r = max(d1, r - 2 + int(h_cm / 0.53)) + 3

    # ---------- tren bulanan (halaman cetak ke-2)
    ws.row_breaks.append(Break(id=r - 2))
    tr = s["trend"]
    r = _section(ws, r, 2, "Tren bulanan", "Pemasukan dan pengeluaran per bulan (12 bulan terakhir)")
    tr_rows = [[m["label"], m["income"], m["expense"], m["income"] - m["expense"]] for m in tr]
    if tr_rows:
        d0, d1 = _table(ws, r, 2, ["Bulan", "Pemasukan", "Pengeluaran", "Selisih"], tr_rows, {1: RP, 2: RP, 3: RP_SIGN})
        data["E1"], data["F1"], data["G1"] = "Bulan", "Pemasukan", "Pengeluaran"
        for i, m in enumerate(tr, 2):
            data.cell(i, 5, m["label"])
            data.cell(i, 6, m["income"]).number_format = RP
            data.cell(i, 7, m["expense"]).number_format = RP
        ch = BarChart()
        ch.type, ch.grouping, ch.gapWidth, ch.overlap = "col", "clustered", 80, -10
        ch.add_data(Reference(data, min_col=6, max_col=7, min_row=1, max_row=len(tr) + 1), titles_from_data=True)
        ch.set_categories(Reference(data, min_col=5, min_row=2, max_row=len(tr) + 1))
        _style_chart(ch, 7.5, 15.5, legend=True)
        ch.y_axis.number_format = '#,##0,,"jt";;0'
        _color_series(ch.series[0], BLUE)
        _color_series(ch.series[1], ORANGE)
        ws.add_chart(ch, f"H{r - 2}")
        end_row = max(d1, r - 2 + 15)
    else:
        end_row = r
    r = end_row + 3

    # ---------- pengeluaran harian / bulanan + akumulasi
    pts = s["series"]["points"]
    if pts:
        unit_day = s["series"]["unit"] == "day"
        r = _section(ws, r, 2, "Pengeluaran harian" if unit_day else "Pengeluaran per bulan",
                     "Jumlah pengeluaran setiap " + ("hari" if unit_day else "bulan") + " dalam periode")
        data["A20"] = "Tanggal" if unit_day else "Bulan"
        data["B20"] = "Pengeluaran"
        data["C20"] = "Akumulasi"
        run = 0.0
        for i, p in enumerate(pts, 21):
            run += p["expense"]
            data.cell(i, 1, p["label"])
            data.cell(i, 2, p["expense"]).number_format = RP
            data.cell(i, 3, run).number_format = RP
        last = 20 + len(pts)
        ch = BarChart()
        ch.type, ch.gapWidth = "col", 40
        ch.add_data(Reference(data, min_col=2, min_row=20, max_row=last), titles_from_data=True)
        ch.set_categories(Reference(data, min_col=1, min_row=21, max_row=last))
        _style_chart(ch, 7, 15.5, legend=False)
        ch.y_axis.number_format = '#,##0,"rb";;0' if unit_day else '#,##0,,"jt";;0'
        _color_series(ch.series[0], BLUE)
        ws.add_chart(ch, f"B{r}")
        cum = s.get("cumulative")
        if cum:
            ln = LineChart()
            ln.add_data(Reference(data, min_col=3, min_row=20, max_row=last), titles_from_data=True)
            ln.set_categories(Reference(data, min_col=1, min_row=21, max_row=last))
            if cum.get("budget"):
                data["D20"] = "Budget total"
                for i in range(21, last + 1):
                    data.cell(i, 4, cum["budget"]).number_format = RP
                ln.add_data(Reference(data, min_col=4, min_row=20, max_row=last), titles_from_data=True)
            _style_chart(ln, 7, 15.5, legend=True)
            ln.y_axis.number_format = '#,##0,,"jt";;0'
            ln.series[0].graphicalProperties.line.solidFill = BLUE
            ln.series[0].graphicalProperties.line.width = 28575
            ln.series[0].smooth = False
            if len(ln.series) > 1:
                ln.series[1].graphicalProperties.line.solidFill = "8A8A8A"
                ln.series[1].graphicalProperties.line.dashStyle = "dash"
                ln.series[1].graphicalProperties.line.width = 19050
            ws.add_chart(ln, f"H{r}")
            ws.cell(r - 1, 8, "Garis biru: akumulasi pengeluaran · garis putus-putus: budget total bulan ini").font = f(
                9, color=INK2)
        r += 16

    # ---------- budget + dompet berdampingan (halaman cetak ke-3)
    ws.row_breaks.append(Break(id=r - 2))
    r += 1
    r = _section(ws, r, 2, f"Budget {s['budget_month']}")
    top_r = r
    if s["budgets"]:
        rows = []
        for bd in s["budgets"]:
            st = "✖ Terlampaui" if bd["ratio"] >= 1 else "⚠ Hampir habis" if bd["ratio"] >= .8 else "✔ Aman"
            rows.append([f"{bd['icon']} {bd['name']}", bd["amount"], bd["spent"], bd["remaining"],
                         min(bd["ratio"], 1.5), st])
        d0, d1 = _table(ws, r, 2, ["Budget", "Batas", "Terpakai", "Sisa", "Pakai", "Status"], rows,
                        {1: RP, 2: RP, 3: RP_SIGN, 4: "0%"}, align_right={1, 2, 3, 4})
        ws.conditional_formatting.add(f"F{d0}:F{d1}", DataBarRule(start_type="num", start_value=0, end_type="num",
                                                                   end_value=1, color=GOOD, showValue=True))
        for i, bd in enumerate(s["budgets"]):
            c = ws.cell(d0 + i, 7)
            c.font = f(9, True, BAD_T if bd["ratio"] >= 1 else WARN_T if bd["ratio"] >= .8 else GOOD_T)
        bud_end = d1
    else:
        ws.cell(r, 2, "Belum ada budget. Atur lewat bot: /budget total 5jt").font = f(10, color=INK2)
        bud_end = r
    # dompet di kolom J..N
    ws.cell(top_r - 1, 10, "Saldo dompet").font = f(12, True)
    acc_rows = [[f"{a['icon']} {a['name']}", {"cash": "Tunai", "bank": "Bank", "ewallet": "E-wallet",
                                                "credit": "Kartu kredit"}.get(a["kind"], a["kind"]), a["balance"]]
                for a in s["accounts"]]
    acc_rows.append(["Total", "", b["total"]])
    d0, d1 = _table(ws, top_r, 10, ["Dompet", "Jenis", "Saldo"], acc_rows, {2: RP})
    for j in range(3):
        ws.cell(d1, 10 + j).font = f(10, True)
        ws.cell(d1, 10 + j).border = Border(top=Side(style="thin", color="C2C2C2"))
    ws.merge_cells(start_row=top_r, start_column=12, end_row=top_r, end_column=13)
    for rr in range(d0, d1 + 1):
        ws.merge_cells(start_row=rr, start_column=12, end_row=rr, end_column=13)
    r = max(bud_end, d1) + 3

    # ---------- top pengeluaran + target + hutang
    left_r = _section(ws, r, 2, "Top pengeluaran")
    top_rows = [[f"{i + 1}. {m['name'][:45]}", None, None, m["n"], m["total"]] for i, m in enumerate(s["top"])]
    if top_rows:
        _, e1 = _table(ws, left_r, 2, ["Merchant / catatan", "", "", "Trx", "Total"], top_rows, {4: RP},
                       align_right={3, 4})
        for rr in range(left_r, e1 + 1):
            ws.merge_cells(start_row=rr, start_column=2, end_row=rr, end_column=4)
    else:
        e1 = left_r
    right_r = _section(ws, r, 10, "Target tabungan")
    if s["goals"]:
        g_rows = [[g["name"], g["saved"], g["target"], g["saved"] / g["target"] if g["target"] else 0] for g in s["goals"]]
        g0, g1 = _table(ws, right_r, 10, ["Target", "Terkumpul", "Tujuan", "Capai"], g_rows, {1: RP, 2: RP, 3: "0%"})
        ws.conditional_formatting.add(f"M{g0}:M{g1}", DataBarRule(start_type="num", start_value=0, end_type="num",
                                                                   end_value=1, color=BLUE, showValue=True))
    else:
        ws.cell(right_r, 10, "Belum ada target tabungan.").font = f(10, color=INK2)
        g1 = right_r
    r = max(e1, g1) + 2
    if s["debts"]:
        r = _section(ws, r, 10, "Hutang & piutang")
        rows = [[("Hutang ke " if d["kind"] == "hutang" else "Piutang dari ") + d["person"],
                 d["due"] or "-", d["remaining"]] for d in s["debts"]]
        _, r = _table(ws, r, 10, ["Pihak", "Jatuh tempo", "Sisa"], rows, {2: RP})
        r += 2

    # ---------- insight
    lines = _plain(s["insight_html"])
    if lines:
        r = _section(ws, r, 2, "Insight otomatis", "Dihitung dari pola transaksi Anda")
        for ln in lines:
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=1 + COLS)
            c = ws.cell(r, 2, ln)
            c.font = f(10, ln.startswith("Cek aturan"), INK)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[r].height = 30 if len(ln) > 120 else 17
            r += 1
    r += 1
    ws.cell(r, 2, "Angka di sheet ini adalah snapshot saat export. Rincian lengkap ada di sheet Transaksi.").font = f(
        8, color=INK3, italic=True)

    # ---------- pengaturan cetak
    ws.print_area = f"A1:{get_column_letter(2 + COLS)}{r}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    ws.oddFooter.center.text = "Laporan Keuangan · halaman &P dari &N"
    data.sheet_state = "visible"
    return ws
