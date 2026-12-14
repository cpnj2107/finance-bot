"""Tanya keuangan pakai bahasa biasa — berbasis aturan, tanpa LLM.

Contoh:
    berapa habis buat kopi bulan ini?
    pengeluaran istri minggu ini?
    transaksi terbesar november
    total makan bulan lalu
    pemasukan tahun ini?
    rata-rata belanja per hari bulan ini
    berapa kali beli bensin bulan ini?
    kategori paling boros bulan ini?
    saldo gopay?
    sisa budget makan?
    transaksi di atas 500 ribu minggu ini
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from .book import members
from .db import DB
from .utils import BULAN, NAMA_BULAN, esc, month_range, parse_amount, rupiah, today

# kata tanya "kuat": selalu pertanyaan
STRONG_START = re.compile(r"^\s*(berapa|brp|berapakah|apa|apakah|kapan|siapa|mana|manakah|gimana|bagaimana|"
                          r"tampilkan|tampilin|tunjukkan|rekap|ringkasan|kategori\s+(?:apa|paling|terbesar)|"
                          r"transaksi\s+(?:terbesar|termahal|paling|di\s+atas|di\s+bawah|lebih|apa)|"
                          r"pengeluaran\s+(?:terbesar|paling)|rata(?:-|\s)?rata|sisa\s+budget|saldo)\b", re.I)
# kata tanya "lemah": pertanyaan hanya bila tidak ada nominal ("total belanja 250rb" = catatan transaksi)
WEAK_START = re.compile(r"^\s*(total|jumlah|lihat|cek|pengeluaran|pemasukan)\b", re.I)


def is_question(text: str, has_amount: bool = False) -> bool:
    """Teks pertanyaan (bukan catatan transaksi)."""
    t = (text or "").strip()
    if not t or "\n" in t:
        return False
    if t.endswith("?") or STRONG_START.match(t):
        return True
    return bool(WEAK_START.match(t)) and not has_amount


# ------------------------------------------------------------------ periode
@dataclass
class Period:
    start: date
    end: date
    label: str
    prev: tuple[date, date] | None = None


def _shift_month(d: date, n: int) -> date:
    y, m = d.year, d.month + n
    while m < 1:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    last = month_range(y, m)[1].day
    return date(y, m, min(d.day, last))


def find_period(t: str, ref: date) -> tuple[Period, str]:
    """Return (periode, teks tanpa kata periode). Bawaan: bulan ini."""
    def cut(m):
        return (t[: m.start()] + " " + t[m.end():]).strip()

    def upto(s, e):  # periode berjalan dibandingkan dengan rentang yang sama sebelumnya
        return min(e, ref)

    rules = [
        (r"\bhari\s+ini\b", lambda m: Period(ref, ref, "hari ini", (ref - timedelta(days=1),) * 2)),
        (r"\bkemarin\b", lambda m: Period(ref - timedelta(days=1), ref - timedelta(days=1), "kemarin",
                                          (ref - timedelta(days=2),) * 2)),
        (r"\b(?:minggu|pekan)\s+(?:ini|sekarang)\b", None),
        (r"\b(?:minggu|pekan)\s+(?:lalu|kemarin)\b", None),
        (r"\bbulan\s+(?:ini|sekarang)\b", None),
        (r"\bbulan\s+(?:lalu|kemarin)\b", None),
        (r"\btahun\s+(?:ini|sekarang)\b", None),
        (r"\btahun\s+(?:lalu|kemarin)\b", None),
        (r"\b(\d{1,3})\s+(hari|minggu|bulan)\s+terakhir\b", None),
    ]
    for rx, fn in rules:
        m = re.search(rx, t, re.I)
        if not m:
            continue
        w = m.group(0).lower()
        if fn:
            return fn(m), cut(m)
        if re.match(r"(minggu|pekan)", w):
            s = ref - timedelta(days=ref.weekday())
            if "lalu" in w or "kemarin" in w:
                s -= timedelta(days=7)
                return Period(s, s + timedelta(days=6), f"minggu lalu ({s:%d/%m}–{s + timedelta(days=6):%d/%m})",
                              (s - timedelta(days=7), s - timedelta(days=1))), cut(m)
            e = upto(s, s + timedelta(days=6))
            return Period(s, s + timedelta(days=6), "minggu ini",
                          (s - timedelta(days=7), e - timedelta(days=7))), cut(m)
        if w.startswith("bulan"):
            base = ref if ("ini" in w or "sekarang" in w) else _shift_month(ref.replace(day=1), -1)
            s, e = month_range(base.year, base.month)
            ps = _shift_month(s, -1)
            pe = _shift_month(upto(s, e), -1) if e >= ref else month_range(ps.year, ps.month)[1]
            return Period(s, e, f"{NAMA_BULAN[s.month]} {s.year}", (ps, pe)), cut(m)
        if w.startswith("tahun"):
            y = ref.year if ("ini" in w or "sekarang" in w) else ref.year - 1
            s, e = date(y, 1, 1), date(y, 12, 31)
            pe = date(y - 1, min(ref, e).month, min(ref, e).day) if e >= ref else date(y - 1, 12, 31)
            return Period(s, e, f"tahun {y}", (date(y - 1, 1, 1), pe)), cut(m)
        n, unit = int(m.group(1)), m.group(2).lower()
        days = n * {"hari": 1, "minggu": 7, "bulan": 30}[unit]
        s = ref - timedelta(days=days - 1)
        return Period(s, ref, f"{n} {unit} terakhir", (s - timedelta(days=days), s - timedelta(days=1))), cut(m)
    s, e = month_range(ref.year, ref.month)
    ps = _shift_month(s, -1)
    return Period(s, e, f"{NAMA_BULAN[s.month]} {s.year}", (ps, _shift_month(ref, -1))), t


def _month_words(t: str, ref: date) -> tuple[Period | None, str]:
    for m in re.finditer(r"\b(?:bulan\s+)?([a-z]{3,9})(?:\s+(\d{4}))?\b", t, re.I):
        mon = BULAN.get(m.group(1).lower())
        if mon:
            y = int(m.group(2)) if m.group(2) else (ref.year if mon <= ref.month else ref.year - 1)
            s, e = month_range(y, mon)
            ps = _shift_month(s, -1)
            return (Period(s, e, f"{NAMA_BULAN[mon]} {y}", (ps, month_range(ps.year, ps.month)[1])),
                    (t[: m.start()] + " " + t[m.end():]).strip())
    return None, t


# ------------------------------------------------------------------ niat & filter
INTENTS = [
    ("top_cat", r"kategori\s+(?:apa|mana)?\s*(?:yang\s+|yg\s+)?(?:paling|terbesar|terboros)|paling\s+boros|terboros|"
                r"habis\s+(?:paling\s+banyak\s+)?(?:di|buat|untuk)\s+apa"),
    ("top", r"terbesar|termahal|paling\s+(?:besar|mahal)|tertinggi"),
    ("balance", r"\bsaldo\b"),
    ("budget", r"\b(?:sisa\s+)?(?:budget|anggaran)\b"),
    ("count", r"berapa\s+kali|berapa\s+transaksi|jumlah\s+transaksi|banyak\s+transaksi"),
    ("avg", r"rata(?:-|\s)?rata|rata2|per\s+hari|sehari"),
    ("net", r"\bhemat\b|nabung|tabungan|sisa\s+uang|selisih|surplus|defisit|cash\s*flow|arus\s+kas|untung|rugi"),
    ("list", r"\b(?:daftar|list|tampilkan|tampilin|tunjukkan|lihat|apa\s+saja|apa\s+aja)\b"),
]
INCOME_RX = re.compile(r"\b(pemasukan|pendapatan|penghasilan|income|uang\s+masuk|masuk|terima|diterima|menerima|"
                       r"(?:men|di)?dapat(?:kan)?|dapet|gaji|gajian|bonus)\b", re.I)
EXPENSE_RX = re.compile(r"\b(pengeluaran|keluar|habis|belanja|spend|jajan|bayar|beli|biaya)\b", re.I)
STOP = set("""berapa brp berapakah apa apakah kapan siapa mana manakah gimana bagaimana total jumlah rata rata-rata rata2 per
hari sehari saya aku gue gw kita kami yang yg buat untuk utk di ke dari pada dengan dgn pakai pake via lewat sih ya dong deh
nih kah lah habis keluar pengeluaran pemasukan pendapatan penghasilan income masuk uang duit transaksi kali banyak sudah udah
sampai sampe bulan minggu pekan tahun ini lalu kemarin sekarang terakhir terbesar termahal paling besar mahal tertinggi saldo
budget anggaran sisa daftar list tampilkan tampilin tunjukkan lihat saja aja kategori boros terboros semua seluruh rp ribu
juta rupiah atas bawah lebih kurang dari spend tadi barusan istri suami bini laki hemat nabung tabungan selisih surplus
defisit cashflow arus kas untung rugi biaya bayar beli belanja jajan the of and in on for berapakah tolong coba cek rekap
ringkasan""".split())
CAT_ALIASES = {"jajan": "Makan & Minum", "kuliner": "Makan & Minum", "makanan": "Makan & Minum",
               "groceries": "Belanja Harian", "sembako": "Belanja Harian", "transport": "Transportasi",
               "ojol": "Transportasi", "utilitas": "Tagihan & Utilitas", "skincare": "Perawatan Diri",
               "perawatan": "Perawatan Diri", "anak": "Keluarga & Anak", "donasi": "Sosial & Donasi",
               "sosial": "Sosial & Donasi", "admin": "Biaya Admin",
               "maintenance": "Maintenance", "maintenence": "Maintenance", "servis": "Maintenance",
               "service": "Maintenance", "perbaikan": "Maintenance", "jualan": "Usaha / Jualan", "usaha": "Usaha / Jualan"}


@dataclass
class Query:
    intent: str = "sum"
    type: str = "expense"
    period: Period | None = None
    category: object = None
    account: object = None
    person: object = None
    words: list[str] = field(default_factory=list)
    min_amt: float | None = None
    max_amt: float | None = None


def parse_question(db: DB, uid: int, asker: int, text: str, ref: date | None = None) -> Query:
    from .spoken import normalize

    ref = ref or today()
    t = normalize(text).lower().replace("?", " ").strip()
    q = Query()
    q.period, t = find_period(t, ref)
    if q.period.label == f"{NAMA_BULAN[ref.month]} {ref.year}" and not re.search(r"bulan\s+ini", text, re.I):
        p2, t2 = _month_words(t, ref)
        if p2:
            q.period, t = p2, t2
    # batas nominal: "di atas 500000", "lebih dari 1jt", "di bawah 50rb"
    m = re.search(r"\b(?:di\s+atas|lebih\s+dari|minimal|>\s*)\s*((?:rp\.?\s*)?[\d.,]+\s*(?:rb|ribu|k|jt|juta)?)", t)
    if m:
        q.min_amt = parse_amount(m.group(1))[0] or parse_amount(m.group(1) + " rupiah")[0]
        t = t[: m.start()] + " " + t[m.end():]
    m = re.search(r"\b(?:di\s+bawah|kurang\s+dari|maksimal|<\s*)\s*((?:rp\.?\s*)?[\d.,]+\s*(?:rb|ribu|k|jt|juta)?)", t)
    if m:
        q.max_amt = parse_amount(m.group(1))[0]
        t = t[: m.start()] + " " + t[m.end():]
    for name, rx in INTENTS:
        if re.search(rx, t, re.I):
            q.intent = name
            break
    if q.intent == "sum" and (q.min_amt or q.max_amt) and not re.match(r"\s*(berapa|brp|total|jumlah)", text, re.I):
        q.intent = "list"
    if INCOME_RX.search(t) and not EXPENSE_RX.search(re.sub(r"\bbeli\b", "", t)):
        q.type = "income"
    # orang (buku bersama): saya / istri / suami / nama depan
    mem = members(db, uid)
    if len(mem) > 1:
        others = [u for u in mem if u["id"] != asker]
        if re.search(r"\b(istri|suami|bini|pasangan)\b", t) and others:
            q.person = others[0]
        elif re.search(r"\b(saya|aku|gue|gw)\s+(?:sendiri)?\b", t) and re.search(r"\b(pengeluaran|catat|habis)\b", t) \
                and not re.search(r"\b(kita|kami)\b", t):
            q.person = next((u for u in mem if u["id"] == asker), None)
        for u in mem:
            first = (u["name"] or "").split(" ")[0].lower()
            if len(first) >= 3 and re.search(rf"\b{re.escape(first)}\b", t):
                q.person = u
                t = re.sub(rf"\b{re.escape(first)}\b", " ", t)
    # sisa kata = subjek: kategori / dompet / kata kunci
    words = [w for w in re.findall(r"[a-z0-9&#'-]+", t) if w not in STOP and not w.isdigit() and len(w) >= 2]
    cats = db.categories(uid)
    accs = db.accounts(uid)
    rest = []
    for w in words:
        cat = _match_category(cats, w, q.type)
        if cat is not None and q.category is None:
            q.category = cat
            q.type = cat["type"]
            continue
        acc = next((a for a in accs if a["name"].lower() == w or a["name"].lower().split()[0] == w), None)
        if acc is not None and q.account is None:
            q.account = acc
            continue
        rest.append(w)
    q.words = rest[:4]
    return q


def _match_category(cats, w: str, type_: str):
    alias = CAT_ALIASES.get(w)
    for c in cats:
        if alias and c["name"] == alias:
            return c
    if len(w) < 4:
        return None
    best = None
    for c in cats:
        tokens = [x for x in re.split(r"[^a-z]+", c["name"].lower()) if len(x) >= 4 and x not in ("lain", "lainnya")]
        if any(tok == w or tok.startswith(w) for tok in tokens):
            if best is None or c["type"] == type_:
                best = c
    return best


# ------------------------------------------------------------------ hitung
def _rows(db: DB, uid: int, q: Query, s: date, e: date, any_type=False):
    sql = ("SELECT t.*, c.name cat_name, c.icon cat_icon, a.name acc_name FROM transactions t "
           "LEFT JOIN categories c ON c.id=t.category_id LEFT JOIN accounts a ON a.id=t.account_id "
           "WHERE t.user_id=? AND t.date BETWEEN ? AND ?")
    args: list = [uid, s.isoformat(), e.isoformat()]
    if not any_type:
        sql += " AND t.type=?"
        args.append(q.type)
    if q.category is not None:
        sql += " AND t.category_id=?"
        args.append(q.category["id"])
    if q.account is not None:
        sql += " AND (t.account_id=? OR t.to_account_id=?)"
        args += [q.account["id"], q.account["id"]]
    if q.person is not None:
        sql += " AND COALESCE(t.entered_by, t.user_id)=?"
        args.append(q.person["id"])
    if q.min_amt:
        sql += " AND t.amount>=?"
        args.append(q.min_amt)
    if q.max_amt:
        sql += " AND t.amount<=?"
        args.append(q.max_amt)
    rows = db.q(sql + " ORDER BY t.date DESC, t.id DESC", args)
    item_amt, item_n = 0.0, 0
    if q.words:
        def hit(r):
            hay = f" {(r['note'] or '')} {(r['merchant'] or '')} ".lower()
            return all(w in hay for w in q.words)
        matched = [r for r in rows if hit(r)]
        # barang di struk belanja (rincian) yang cocok, dari transaksi yang tidak cocok lewat catatan
        ids = {r["id"] for r in matched}
        others = [r["id"] for r in rows if r["id"] not in ids]
        if others:
            like = " AND ".join("lower(name) LIKE ?" for _ in q.words)
            for chunk in range(0, len(others), 500):
                part = others[chunk: chunk + 500]
                r2 = db.q1(f"SELECT COALESCE(SUM(amount),0) s, COUNT(*) n FROM tx_items WHERE tx_id IN "
                           f"({','.join('?' * len(part))}) AND {like}", part + [f"%{w}%" for w in q.words])
                item_amt += r2["s"]
                item_n += r2["n"]
        rows = matched
    return rows, item_amt, item_n


def _subject(q: Query) -> str:
    bits = []
    if q.category is not None:
        bits.append(f"{q.category['icon']} {esc(q.category['name'])}")
    if q.words:
        bits.append("“" + esc(" ".join(q.words)) + "”")
    if q.account is not None:
        bits.append(f"via {esc(q.account['name'])}")
    if q.person is not None:
        bits.append(f"dicatat {esc((q.person['name'] or '').split(' ')[0] or 'anggota')}")
    if q.min_amt:
        bits.append(f"≥ {rupiah(q.min_amt)}")
    if q.max_amt:
        bits.append(f"≤ {rupiah(q.max_amt)}")
    return " · ".join(bits)


def _pct(a: float, b: float) -> str:
    if not b:
        return ""
    ch = (a - b) / b * 100
    if abs(ch) < 1:
        return "sama seperti"
    if ch >= 200:
        return f"naik {a / b:.1f}× lipat dari".replace(".0×", "×").replace(".", ",")
    return f"{'naik' if ch > 0 else 'turun'} {abs(ch):.0f}% dari"


def answer(db: DB, uid: int, asker: int, text: str, ref: date | None = None) -> str | None:
    ref = ref or today()
    q = parse_question(db, uid, asker, text, ref)
    p = q.period
    jenis = "Pemasukan" if q.type == "income" else "Pengeluaran"
    icon = "💰" if q.type == "income" else "💸"
    subj = _subject(q)
    head_subj = f" {subj}" if subj else ""
    rng = f"{p.start:%d/%m}–{min(p.end, ref):%d/%m/%Y}" if p.start != p.end else f"{p.start:%d/%m/%Y}"

    if q.intent == "balance":
        accs = [q.account] if q.account is not None else db.accounts(uid)
        lines = ["👛 <b>Saldo</b>" + (f" {esc(q.account['name'])}" if q.account is not None else " semua dompet"), ""]
        tot = 0.0
        for a in accs:
            b = db.balance(a["id"])
            tot += b
            lines.append(f"• {esc(a['name'])}: <b>{rupiah(b)}</b>")
        if len(accs) > 1:
            lines.append(f"\nTotal: <b>{rupiah(tot)}</b>")
        return "\n".join(lines)

    if q.intent == "budget":
        rows = db.budgets(uid)
        if q.category is not None:
            rows = [b for b in rows if b["category_id"] == q.category["id"]]
        if not rows:
            return "Belum ada budget" + (f" untuk {esc(q.category['name'])}" if q.category is not None else "") + \
                ". Atur dengan /budget."
        s, e = month_range(ref.year, ref.month)
        lines = [f"🎯 <b>Sisa budget {NAMA_BULAN[ref.month]}</b>", ""]
        for b in rows:
            cat = db.category(b["category_id"])
            used = db.q1("SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='expense' "
                         "AND category_id=? AND date BETWEEN ? AND ?",
                         (uid, b["category_id"], s.isoformat(), e.isoformat()))["s"]
            left = b["amount"] - used
            lines.append(f"{cat['icon']} {esc(cat['name'])}: terpakai {rupiah(used)} dari {rupiah(b['amount'])} → "
                         f"<b>{'sisa ' + rupiah(left) if left >= 0 else 'lewat ' + rupiah(-left)}</b>")
        return "\n".join(lines)

    if q.intent == "net":
        inc = db.q1("SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='income' "
                    "AND date BETWEEN ? AND ?", (uid, p.start.isoformat(), p.end.isoformat()))["s"]
        exp = db.q1("SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='expense' "
                    "AND date BETWEEN ? AND ?", (uid, p.start.isoformat(), p.end.isoformat()))["s"]
        net = inc - exp
        rate = f" ({net / inc * 100:.0f}% dari pemasukan)" if inc > 0 and net > 0 else ""
        return (f"📊 <b>Arus kas {esc(p.label)}</b> ({rng})\n\n"
                f"💰 Pemasukan: {rupiah(inc)}\n💸 Pengeluaran: {rupiah(exp)}\n"
                f"{'✅ Sisa' if net >= 0 else '⚠️ Minus'}: <b>{rupiah(abs(net))}</b>{rate}")

    if q.intent == "top_cat":
        q2 = Query(type=q.type, person=q.person, account=q.account)
        rows, _, _ = _rows(db, uid, q2, p.start, p.end)
        by: dict = {}
        for r in rows:
            k = (r["cat_icon"] or "•", r["cat_name"] or "-")
            by[k] = by.get(k, 0) + r["amount"]
        if not by:
            return f"Belum ada {jenis.lower()} pada {esc(p.label)}."
        tot = sum(by.values())
        lines = [f"🏷 <b>Kategori {jenis.lower()} terbesar</b> — {esc(p.label)}", ""]
        for (ic, name), v in sorted(by.items(), key=lambda kv: -kv[1])[:6]:
            lines.append(f"{ic} {esc(name)}: <b>{rupiah(v)}</b> ({v / tot * 100:.0f}%)")
        lines.append(f"\nTotal {jenis.lower()}: {rupiah(tot)}")
        return "\n".join(lines)

    rows, item_amt, item_n = _rows(db, uid, q, p.start, p.end)
    tot = sum(r["amount"] for r in rows) + item_amt
    n = len(rows)

    if q.intent in ("top", "list"):
        if not rows:
            return f"Tidak ada {jenis.lower()}{head_subj} pada {esc(p.label)}."
        pick = sorted(rows, key=lambda r: -r["amount"])[:8] if q.intent == "top" else rows[:15]
        title = "Transaksi terbesar" if q.intent == "top" else "Daftar transaksi"
        lines = [f"{icon} <b>{title}</b>{head_subj} — {esc(p.label)}", ""]
        for r in pick:
            lines.append(f"• {date.fromisoformat(r['date']):%d/%m} {esc((r['note'] or '-')[:40])} — "
                         f"<b>{rupiah(r['amount'])}</b> · {esc(r['cat_name'] or '-')}  <code>#{r['id']}</code>")
        if q.intent == "list" and n > 15:
            lines.append(f"… +{n - 15} lainnya (lihat /riwayat)")
        lines.append(f"\nTotal {n} transaksi: {rupiah(sum(r['amount'] for r in rows))}")
        return "\n".join(lines)

    if not n and not item_n:
        return (f"{icon} Tidak ada {jenis.lower()}{head_subj} pada <b>{esc(p.label)}</b> ({rng}).\n"
                "<i>Coba kata lain, mis. nama kategori atau merchant.</i>")

    if q.intent == "count":
        return (f"{icon} <b>{n} kali</b> {jenis.lower()}{head_subj} pada {esc(p.label)}, "
                f"total {rupiah(tot)}.")

    lines = [f"{icon} <b>{jenis}{head_subj}</b>", f"{esc(p.label)} ({rng})", "", f"<b>{rupiah(tot)}</b>"]
    detail = f"dari {n} transaksi" if n else ""
    if item_n:
        detail += (f" + {item_n} barang di struk belanja ({rupiah(item_amt)})" if n
                   else f"dari {item_n} barang di struk belanja")
    if detail:
        lines[-1] += f" {detail}"
    if q.intent == "avg":
        days = (min(p.end, ref) - p.start).days + 1
        lines.append(f"Rata-rata <b>{rupiah(tot / max(1, days))}</b> per hari ({days} hari)"
                     + (f" · {rupiah(tot / n)} per transaksi" if n else ""))
    elif n > 1:
        lines.append(f"Rata-rata {rupiah(tot / max(1, n))} per transaksi")
    if p.prev:
        prows, pitem, _ = _rows(db, uid, q, p.prev[0], p.prev[1])
        ptot = sum(r["amount"] for r in prows) + pitem
        word = _pct(tot, ptot)
        if word:
            lines.append(f"{'📈' if tot > ptot else '📉'} {word.capitalize()} periode sebelumnya "
                         f"({p.prev[0]:%d/%m}–{p.prev[1]:%d/%m}: {rupiah(ptot)})")
    if rows and q.intent != "avg":
        big = sorted(rows, key=lambda r: -r["amount"])[:3]
        lines += ["", "Terbesar:"]
        for r in big:
            lines.append(f"• {date.fromisoformat(r['date']):%d/%m} {esc((r['note'] or '-')[:40])} — {rupiah(r['amount'])}")
    return "\n".join(lines)
