"""Export ke Excel/CSV, backup, dan import mutasi rekening (CSV/XLSX)."""
from __future__ import annotations

import csv
import io
import re
from datetime import date

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .categorizer import categorize
from .db import DB
from .receipt_parser import find_date
from .utils import parse_number

HEADER_FILL = PatternFill("solid", fgColor="1E3A8A")
HEADER_FONT = Font(color="FFFFFF", bold=True)
RP_FMT = '"Rp"#,##0;[Red]-"Rp"#,##0'
TYPE_ID = {"expense": "Pengeluaran", "income": "Pemasukan", "transfer": "Transfer"}


def _sheet(ws, headers, rows, money_cols=(), widths=None):
    ws.append(headers)
    for c in ws[1]:
        c.fill, c.font = HEADER_FILL, HEADER_FONT
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append(list(r))
    for col in money_cols:
        for cell in ws.iter_cols(min_col=col, max_col=col, min_row=2):
            for c in cell:
                c.number_format = RP_FMT
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def export_excel(db: DB, uid: int, start: date, end: date) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Transaksi"
    txs = list(reversed(db.list_tx(uid, start, end, limit=0)))
    rows = []
    for t in txs:
        signed = t["amount"] if t["type"] == "income" else -t["amount"] if t["type"] == "expense" else 0
        rows.append([t["id"], t["date"], TYPE_ID.get(t["type"], t["type"]), t["cat_name"] or "",
                     t["note"], t["merchant"], t["acc_name"] or "", t["to_acc_name"] or "",
                     t["amount"], signed, t["source"], t["ref_no"] or ""])
    _sheet(ws, ["ID", "Tanggal", "Jenis", "Kategori", "Catatan", "Merchant/Pihak", "Dompet", "Ke Dompet",
                "Nominal", "Arus (+/-)", "Sumber", "No. Ref"], rows, money_cols=(9, 10),
           widths=[7, 12, 13, 22, 35, 24, 14, 14, 15, 15, 10, 20])

    # ringkasan kategori dengan rumus SUMIFS supaya tetap hidup saat diedit
    ws2 = wb.create_sheet("Ringkasan Kategori")
    cats = db.categories(uid)
    n = len(rows) + 1
    srows = []
    for c in cats:
        jenis = TYPE_ID[c["type"]]
        srows.append([jenis, c["name"]])
    _sheet(ws2, ["Jenis", "Kategori", "Total", "Jumlah Transaksi", "% dari Jenis"], srows, money_cols=(3,),
           widths=[14, 26, 16, 18, 14])
    last = len(srows) + 1
    for i in range(2, last + 1):
        ws2[f"C{i}"] = f'=SUMIFS(Transaksi!$I$2:$I${n},Transaksi!$C$2:$C${n},A{i},Transaksi!$D$2:$D${n},B{i})'
        ws2[f"D{i}"] = f'=COUNTIFS(Transaksi!$C$2:$C${n},A{i},Transaksi!$D$2:$D${n},B{i})'
        ws2[f"E{i}"] = f'=IFERROR(C{i}/SUMIFS($C$2:$C${last},$A$2:$A${last},A{i}),0)'
        ws2[f"C{i}"].number_format = RP_FMT
        ws2[f"E{i}"].number_format = "0.0%"
    r = last + 2
    ws2[f"B{r}"], ws2[f"C{r}"] = "Total Pemasukan", f'=SUMIFS(C2:C{last},A2:A{last},"Pemasukan")'
    ws2[f"B{r + 1}"], ws2[f"C{r + 1}"] = "Total Pengeluaran", f'=SUMIFS(C2:C{last},A2:A{last},"Pengeluaran")'
    ws2[f"B{r + 2}"], ws2[f"C{r + 2}"] = "Selisih", f"=C{r}-C{r + 1}"
    for k in range(r, r + 3):
        ws2[f"B{k}"].font = Font(bold=True)
        ws2[f"C{k}"].font = Font(bold=True)
        ws2[f"C{k}"].number_format = RP_FMT

    # bulanan
    ws3 = wb.create_sheet("Bulanan")
    months = sorted({t["date"][:7] for t in txs})
    _sheet(ws3, ["Bulan", "Pemasukan", "Pengeluaran", "Selisih"], [[m] for m in months], money_cols=(2, 3, 4),
           widths=[12, 16, 16, 16])
    for i in range(2, len(months) + 2):
        ws3[f"B{i}"] = f'=SUMIFS(Transaksi!$I$2:$I${n},Transaksi!$C$2:$C${n},"Pemasukan",Transaksi!$B$2:$B${n},A{i}&"*")'
        ws3[f"C{i}"] = f'=SUMIFS(Transaksi!$I$2:$I${n},Transaksi!$C$2:$C${n},"Pengeluaran",Transaksi!$B$2:$B${n},A{i}&"*")'
        ws3[f"D{i}"] = f"=B{i}-C{i}"
        for col in "BCD":
            ws3[f"{col}{i}"].number_format = RP_FMT

    # saldo dompet
    ws4 = wb.create_sheet("Saldo Dompet")
    _sheet(ws4, ["Dompet", "Jenis", "Saldo Saat Ini"],
           [[a["name"], a["kind"], db.balance(a["id"])] for a in db.accounts(uid)], money_cols=(3,), widths=[20, 12, 18])

    # sheet Dashboard modern di urutan pertama
    try:
        from .xlsx_dashboard import build_dashboard

        build_dashboard(wb, db, uid, start, end)
        wb.active = 0
        for w in wb.worksheets:
            w.sheet_view.tabSelected = w.title == "Dashboard"
    except Exception:  # dashboard gagal tidak boleh menggagalkan export data
        import logging

        logging.getLogger(__name__).exception("Gagal membuat sheet Dashboard")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_csv(db: DB, uid: int, start: date, end: date) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "tanggal", "jenis", "kategori", "catatan", "merchant", "dompet", "ke_dompet", "nominal", "sumber"])
    for t in reversed(db.list_tx(uid, start, end, limit=0)):
        w.writerow([t["id"], t["date"], t["type"], t["cat_name"] or "", t["note"], t["merchant"],
                    t["acc_name"] or "", t["to_acc_name"] or "", t["amount"], t["source"]])
    return buf.getvalue().encode("utf-8-sig")


# ------------------------------------------------------------------ import mutasi
COL_DATE = re.compile(r"tanggal|tgl|date|waktu", re.I)
COL_DESC = re.compile(r"keterangan|deskripsi|description|uraian|catatan|note|remark|berita|transaksi", re.I)
COL_AMT = re.compile(r"nominal|jumlah|amount|mutasi|nilai", re.I)
COL_DEBIT = re.compile(r"debit|debet|keluar|out|withdraw", re.I)
COL_CREDIT = re.compile(r"kredit|credit|masuk|in\b|deposit", re.I)
COL_DC = re.compile(r"^(db|cr|d/k|dk|d/c|tipe|type|jenis)$", re.I)


def _rows_from_file(data: bytes, filename: str) -> list[list[str]]:
    if filename.lower().endswith((".xlsx", ".xlsm")):
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        return [[("" if v is None else (v.isoformat() if hasattr(v, "isoformat") else str(v))) for v in row]
                for row in ws.iter_rows(values_only=True)]
    text = data.decode("utf-8-sig", errors="ignore")
    dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t|") if text else csv.excel
    return [r for r in csv.reader(io.StringIO(text), dialect)]


def parse_statement(db: DB, uid: int, data: bytes, filename: str) -> list[dict]:
    """Membaca CSV/XLSX mutasi rekening/e-wallet dengan deteksi kolom otomatis."""
    rows = _rows_from_file(data, filename)
    # cari baris header
    hidx, header = None, []
    for i, r in enumerate(rows[:30]):
        cells = [str(c).strip() for c in r]
        if any(COL_DATE.search(c) for c in cells) and (any(COL_AMT.search(c) or COL_DEBIT.search(c) for c in cells)):
            hidx, header = i, cells
            break
    if hidx is None:
        raise ValueError("Header kolom tidak ditemukan (butuh kolom Tanggal dan Nominal/Debit/Kredit).")

    def col(rx, exclude=None):
        for j, h in enumerate(header):
            if rx.search(h) and (exclude is None or j not in exclude):
                return j
        return None

    c_date = col(COL_DATE)
    c_desc = col(COL_DESC, {c_date})
    c_debit = col(COL_DEBIT)
    c_credit = col(COL_CREDIT, {c_debit} if c_debit is not None else None)
    c_amt = None if (c_debit is not None and c_credit is not None) else col(COL_AMT, {c_date, c_desc})
    c_dc = next((j for j, h in enumerate(header) if COL_DC.match(h)), None)

    out = []
    for r in rows[hidx + 1:]:
        if not r or c_date is None or c_date >= len(r):
            continue
        dt = find_date(str(r[c_date]).replace("T", " ")) or _iso(str(r[c_date]))
        if not dt:
            continue
        desc = str(r[c_desc]).strip() if c_desc is not None and c_desc < len(r) else ""
        amt, type_ = None, "expense"
        if c_debit is not None and c_credit is not None:
            dv = _num(r[c_debit]) if c_debit < len(r) else None
            cv = _num(r[c_credit]) if c_credit < len(r) else None
            if dv:
                amt, type_ = dv, "expense"
            elif cv:
                amt, type_ = cv, "income"
        elif c_amt is not None and c_amt < len(r):
            raw = str(r[c_amt])
            v = _num(raw)
            if v is None:
                continue
            dc = str(r[c_dc]).upper() if c_dc is not None and c_dc < len(r) else ""
            if v < 0 or re.search(r"\bDB\b|\bD\b|DEBIT|DEBET|-", dc) or re.search(r"\bDB\b|^-", raw.upper()):
                type_ = "expense"
            elif re.search(r"\bCR\b|\bK\b|\bC\b|KREDIT|CREDIT", dc + " " + raw.upper()):
                type_ = "income"
            else:
                type_ = "expense"
            amt = abs(v)
        # penanda DB/CR di kolom tanpa judul (format BCA) atau di keterangan
        marks = {str(c).strip().upper() for c in r}
        if marks & {"CR", "K", "KREDIT", "CREDIT"} and not (c_debit is not None and c_credit is not None):
            type_ = "income"
        elif marks & {"DB", "D", "DEBIT", "DEBET"} and not (c_debit is not None and c_credit is not None):
            type_ = "expense"
        elif re.search(r"\bCR\b", desc) and not re.search(r"\bDB\b", desc):
            type_ = "income"
        if not amt:
            continue
        desc = clean_bank_desc(desc)
        cat, _, _ = categorize(db, uid, desc, type_)
        out.append({"date": dt, "note": desc[:120] or cat["name"], "amount": amt, "type": type_,
                    "category_id": cat["id"], "category_name": cat["name"]})
    return out


BANK_NOISE = re.compile(
    r"\b(trsf|e-banking|e-?bank|transaksi debit|kartu debit|tgl:?|db|cr|switching|flazz|"
    r"bi-?fast|qr|ft\w*|ws\d+|byr via|kr otomatis|tarikan atm)\b|\b[\w]*\d[\w/.-]*\b",
    re.I,
)


def clean_bank_desc(desc: str) -> str:
    """'TRSF E-BANKING DB 0112/FTSCY/WS95031 PLN PREPAID TOKEN' -> 'Pln Prepaid Token'."""
    cleaned = re.sub(r"\s+", " ", BANK_NOISE.sub(" ", desc)).strip(" -:/")
    if len(cleaned) < 3:
        return desc.strip()
    return cleaned.title() if cleaned.isupper() else cleaned


def _num(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    neg = s.startswith("-") or s.startswith("(")
    s = re.sub(r"[^\d.,]", "", s)
    n = parse_number(s) if s else None
    if n is None:
        return None
    return -n if neg else n


def _iso(s: str) -> date | None:
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None
