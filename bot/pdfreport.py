"""Laporan bulanan PDF (A4, 2 halaman) tanpa browser: matplotlib + PdfPages.

Tampilan mengikuti dashboard web ("buku tabungan"): tinta hijau tua, biru = uang masuk,
oranye = uang keluar, font Plus Jakarta Sans (bot/fonts, lisensi OFL).

Halaman 1: laju budget (blok gelap), ringkasan, ke mana uangnya pergi, pengeluaran harian.
Halaman 2: budget per kategori, yang perlu diperhatikan, harga barang yang berubah,
           pengeluaran terbesar, sumber pemasukan, pindah dana.
Dikirim otomatis ke Telegram tiap tanggal 1 (laporan bulan lalu) dan lewat /laporanpdf.
"""
from __future__ import annotations

import io
import re
import textwrap
from datetime import date, datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

from . import config  # noqa: E402
from .db import DB  # noqa: E402
from .utils import NAMA_BULAN, month_range, now, rupiah  # noqa: E402

# ---------------------------------------------------------------------------- gaya
INK, INK2, INK3 = "#12302A", "#4A5F59", "#7C8F88"
PAPER, SOFT, LINE, AXIS = "#F3F6F3", "#DDE7E0", "#E3EAE5", "#B9C7BF"
IN, OUT, RED, MUTED = "#2647A8", "#C8551B", "#B3261E", "#7C8F88"
HERO, HERO_INK, HERO_2, HERO_HI, HERO_WARN, HERO_OK = "#12302A", "#E4EDE8", "#A9BDB5", "#F08A4B", "#F5A06B", "#8FD3B0"
W, H = 8.27, 11.69                      # A4 dalam inci
X0, X1 = 0.6, W - 0.6                   # margin kiri/kanan
A4 = (W, H)

_FONT_DIR = Path(__file__).with_name("fonts")
_FAMILY = ["DejaVu Sans"]
for _f in sorted(_FONT_DIR.glob("PlusJakartaSans-*.ttf")):
    font_manager.fontManager.addfont(str(_f))
    _FAMILY = ["Plus Jakarta Sans", "DejaVu Sans"]   # DejaVu sebagai cadangan glyph


def _plain(s: str) -> str:
    """Buang tag HTML & emoji (font PDF tidak punya glyph emoji)."""
    s = re.sub(r"<[^>]+>", "", s or "")
    s = re.sub(r"[\U00010000-\U0010FFFF☀-➿️‍]", "", s)
    return re.sub(r"[ \t]+", " ", s).strip()


def _short(v: float) -> str:
    a = abs(v)
    if a >= 1e9:
        t = f"{v / 1e9:.1f} M"
    elif a >= 1e6:
        t = f"{v / 1e6:.1f} jt"
    elif a >= 1e3:
        t = f"{v / 1e3:.0f} rb"
    else:
        t = f"{v:.0f}"
    return t.replace(".0 ", " ").replace(".", ",")


def _pct_txt(p) -> str:
    if p is None:
        return "belum ada pembanding"
    if abs(p) < 0.5:
        return "sama dengan periode lalu"
    return f"{'naik' if p > 0 else 'turun'} {abs(p):.0f}% dari periode lalu".replace(".", ",")


def _cut(s: str, n: int) -> str:
    s = _plain(s)
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


class _Page:
    """Satu halaman A4; koordinat dalam inci, y dihitung dari atas."""

    def __init__(self):
        self.fig = plt.figure(figsize=A4)
        ax = self.fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W)
        ax.set_ylim(H, 0)
        ax.axis("off")
        self.ax = ax

    def text(self, x, y, s, size=9.0, color=INK, weight=400, ha="left", va="top", **kw):
        return self.ax.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va=va,
                            family=_FAMILY, **kw)

    def rect(self, x, y, w, h, fc, r=0.0, ec="none", lw=0.0, z=1):
        if w <= 0 or h <= 0:
            return
        r = min(r, w / 2, h / 2)
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                         fc=fc, ec=ec, lw=lw, zorder=z))

    def line(self, x0, y0, x1, y1, color=LINE, lw=0.7, ls="-", z=2):
        self.ax.plot([x0, x1], [y0, y1], color=color, lw=lw, ls=ls, zorder=z, solid_capstyle="butt")

    def h2(self, x, y, s, sub=None):
        self.text(x, y, s, 12.5, INK, 700)
        if sub:
            self.text(x, y + 0.24, sub, 8, INK2)
            return y + 0.5
        return y + 0.34

    def bar(self, x, y, w, frac, color, h=0.09, track=LINE, marker=None):
        self.rect(x, y, w, h, track, r=h / 2)
        self.rect(x, y, w * max(0.0, min(1.0, frac)), h, color, r=h / 2, z=2)
        if marker is not None:
            mx = x + w * marker
            self.line(mx, y - 0.04, mx, y + h + 0.04, INK, 1.1, z=3)

    def footer(self, n, total, note=""):
        self.line(X0, H - 0.55, X1, H - 0.55, LINE, 0.6)
        if note:
            self.text(X0, H - 0.47, note, 7, INK3)
        self.text(X1, H - 0.47, f"{config.WEB_APP_NAME}   {n}/{total}", 7, INK3, ha="right")

    def save(self, pdf):
        pdf.savefig(self.fig)
        plt.close(self.fig)


def _notes_lines(text: str, width_in: float, size: float) -> list[str]:
    chars = max(20, int(width_in * 72 / (size * 0.53)))
    return textwrap.wrap(text, chars)


# ---------------------------------------------------------------------------- halaman 1
def _hero(pg: _Page, y: float, p: dict, label: str) -> float:
    h = 2.0 if p.get("budget") else 1.62
    pg.rect(X0, y, X1 - X0, h, HERO, r=0.2)
    x, cur = X0 + 0.35, p.get("is_current")
    if p.get("budget"):
        src = " (jumlah budget kategori)" if p.get("source") == "kategori" else ""
        pg.text(x, y + 0.3, f"{'Sudah terpakai' if cur else 'Terpakai'} dari budget {p['month']}{src}", 9, HERO_2)
        pg.text(x, y + 0.5, rupiah(p["spent"]), 31, "#FFFFFF", 800)
        rem = p["remaining"]
        pg.text(x, y + 1.08, f"dari {rupiah(p['budget'])}, " + (f"sisa {rupiah(rem)}" if rem >= 0 else f"lewat {rupiah(-rem)}"),
                10, HERO_2)
        items = []
        if cur:
            items.append(("Jatah per hari agar pas", rupiah(p["per_day_left"]) if rem > 0 else "Rp0",
                          f"untuk {p['left_days']} hari tersisa" if rem > 0 else "budget sudah habis", HERO_INK))
            d = p["vs_ideal"]
            items.append(("Dibanding laju ideal", f"{rupiah(abs(d))} {'lebih' if d > 0 else 'lebih hemat'}",
                          "perlu direm" if d > 0 else "masih aman", HERO_WARN if d > 0 else HERO_OK))
        else:
            items.append(("Hasil akhir", f"Hemat {rupiah(rem)}" if rem >= 0 else f"Lewat {rupiah(-rem)}",
                          f"{round(p['spent'] / p['budget'] * 100)}% budget terpakai", HERO_OK if rem >= 0 else HERO_WARN))
        # bilah laju
        by = y + 1.5
        bw = X1 - X0 - 0.7
        pg.rect(x, by, bw, 0.12, "#2B4741", r=0.06)
        r = p["spent"] / p["budget"]
        pg.rect(x, by, bw * min(1, r), 0.12, "#FF8A80" if r > 1 else HERO_HI, r=0.06, z=2)
        mon = p["month"][:3]
        if cur:
            mx = x + bw * p["day"] / p["days"]
            pg.line(mx, by - 0.06, mx, by + 0.18, HERO_INK, 1.4, z=3)
            pg.text(mx, by - 0.1, f"Hari ini, {p['day']} {mon}", 7, HERO_INK, 600, ha="center", va="bottom")
        pg.text(x, by + 0.2, f"1 {mon}", 7, HERO_2)
        pg.text(x + bw, by + 0.2, f"{p['days']} {mon}", 7, HERO_2, ha="right")
        if cur:
            pg.text(x + bw / 2, by + 0.2, "Garis putih = laju ideal sampai hari ini", 7, HERO_2, ha="center")
    else:
        pg.text(x, y + 0.3, f"Pengeluaran {label}", 9, HERO_2)
        pg.text(x, y + 0.5, rupiah(p["spent"]), 31, "#FFFFFF", 800)
        pg.text(x, y + 1.08, "Belum ada budget bulanan. Atur di aplikasi web, menu Lainnya.", 10, HERO_2)
        avg = p["spent"] / p["day"] if p.get("day") else 0
        items = []
        if p.get("prev_pct") is not None:
            up = p["prev_pct"] > 0
            items.append(("Dibanding bulan lalu", f"{'naik' if up else 'turun'} {abs(round(p['prev_pct']))}%",
                          f"bulan lalu {rupiah(p['prev_same'])}", HERO_WARN if up else HERO_OK))
        items.append(("Rata-rata per hari", rupiah(avg), f"selama {p['day']} hari", HERO_INK))
    # angka pendukung di kanan atas, berdampingan
    cx = X1 - 0.35
    for k, v, f, col in reversed(items[:2]):
        pg.text(cx, y + 0.55, k, 8, HERO_2, ha="right")
        pg.text(cx, y + 0.72, v, 14, col, 700, ha="right")
        pg.text(cx, y + 0.98, f, 7.5, HERO_2, ha="right")
        cx -= 2.05
    return y + h


def _stats(pg: _Page, y: float, s: dict) -> float:
    t = s["totals"]
    hi = (s.get("insights") or {}).get("highlight")
    cells = []
    if hi:
        cells.append((hi["label"], _cut(hi["title"], 22), hi["sub"], INK, SOFT, 11.5))
    else:
        cells.append(("Rata-rata pengeluaran per hari", rupiah(t["avg_per_day"]), f"{t['count']} transaksi", INK, SOFT, 13))
    net = t["net"]
    cells += [
        ("Uang masuk", rupiah(t["income"]), _pct_txt(s["compare"]["income"]), IN, PAPER, 13),
        ("Uang keluar", rupiah(t["expense"]), _pct_txt(s["compare"]["expense"]), OUT, PAPER, 13),
        ("Selisih", ("+" if net > 0 else "") + rupiah(net),
         f"tersisa {t['savings_rate']:.0f}% dari uang masuk".replace(".", ",") if t["savings_rate"] is not None and t["savings_rate"] >= 0
         else "pindah dana tidak dihitung", RED if net < 0 else INK, PAPER, 13),
    ]
    h, gap = 0.86, 0.08
    cw = (X1 - X0 - gap * 3) / 4
    for i, (lab, val, foot, col, bg, size) in enumerate(cells):
        x = X0 + i * (cw + gap)
        pg.rect(x, y, cw, h, bg, r=0.12)
        pg.text(x + 0.16, y + 0.16, lab, 7.8, INK2)
        pg.text(x + 0.16, y + 0.36, val, size, col, 700)
        pg.text(x + 0.16, y + 0.64, _cut(foot, 40), 6.8, INK2)
    return y + h


def _categories(pg: _Page, y: float, s: dict) -> float:
    cats = sorted(s["categories"], key=lambda c: -c["total"])
    total = sum(c["total"] for c in cats)
    y = pg.h2(X0, y, "Ke mana uangnya pergi", f"Total {rupiah(total)} dari {len(cats)} kategori" if cats else None)
    if not cats:
        pg.text(X0, y, "Belum ada pengeluaran pada periode ini.", 9, INK2)
        return y + 0.3
    rows = cats[:9]
    if len(cats) > 9:
        rows.append({"name": f"Lainnya ({len(cats) - 9} kategori)", "total": sum(c["total"] for c in cats[9:])})
    mx = max(c["total"] for c in rows) or 1
    bx, bw = X0 + 1.85, 3.3
    y += 0.1
    for c in rows:
        pg.text(X0, y, _cut(c["name"], 24), 9, INK, va="center")
        pg.bar(bx, y - 0.05, bw, c["total"] / mx, OUT, h=0.1)
        pg.text(X1 - 0.55, y, rupiah(c["total"]), 9, INK, 600, ha="right", va="center")
        pg.text(X1, y, f"{c['total'] / total * 100:.0f}%", 8.5, INK2, ha="right", va="center")
        y += 0.29
    return y


def _daily(pg: _Page, y: float, s: dict, bottom: float) -> float:
    pts = s["series"]["points"]
    unit = "harian" if s["series"]["unit"] == "day" else "bulanan"
    t = s["totals"]
    sub = f"Rata-rata {rupiah(t['avg_per_day'])} per hari" if t["expense"] and unit == "harian" else None
    y = pg.h2(X0, y, f"Pengeluaran {unit}", sub)
    if not pts:
        pg.text(X0, y, "Belum ada data.", 9, INK2)
        return y + 0.3
    top, base = y + 0.1, bottom - 0.3
    lx = X0 + 0.5                                   # ruang label sumbu y
    vals = [p["expense"] for p in pts]
    vmax = max(vals) or 1
    nice = [1e4, 2.5e4, 5e4, 1e5, 2.5e5, 5e5, 1e6, 2.5e6, 5e6, 1e7, 2.5e7, 5e7, 1e8]
    stepv = next((v for v in nice if vmax / v <= 4), nice[-1])
    ymax = stepv * (int(vmax / stepv) + 1)
    sc = (base - top) / ymax
    k = 0
    while k * stepv <= ymax + 1:
        gy = base - k * stepv * sc
        pg.line(lx, gy, X1, gy, AXIS if k == 0 else LINE, 0.8 if k == 0 else 0.5)
        pg.text(lx - 0.08, gy, _short(k * stepv), 6.8, INK2, ha="right", va="center")
        k += 1
    slot = (X1 - lx) / len(pts)
    bwid = min(0.22, slot * 0.66)
    step = max(1, len(pts) // 12)
    for i, p in enumerate(pts):
        cx = lx + slot * (i + 0.5)
        hgt = p["expense"] * sc
        if hgt > 0:
            pg.rect(cx - bwid / 2, base - hgt, bwid, hgt, OUT, r=min(0.03, bwid / 3), z=2)
        if i % step == 0:
            pg.text(cx, base + 0.08, p["label"], 6.6, INK2, ha="center")
    if t["expense"] and unit == "harian":
        ay = base - t["avg_per_day"] * sc
        pg.line(lx, ay, X1, ay, INK, 0.9, ls=(0, (4, 3)), z=3)
        pg.text(X1, ay - 0.04, f"rata-rata {_short(t['avg_per_day'])}/hari", 6.8, INK, 600, ha="right", va="bottom",
                bbox=dict(fc="white", ec="none", pad=1.2), zorder=4)
    return base + 0.3


# ---------------------------------------------------------------------------- halaman 2
def _budgets(pg: _Page, x: float, y: float, w: float, s: dict) -> float:
    rows = [b for b in s["budgets"] if not b["is_total"]]
    p = s.get("pace") or {}
    mark = p["day"] / p["days"] if p.get("is_current") and p.get("days") else None
    y = pg.h2(x, y, "Budget per kategori", s["budget_month"] + (f". Garis = laju ideal hari ini ({round(mark * 100)}%)" if mark else ""))
    if not rows:
        pg.text(x, y, "Belum ada budget per kategori.", 9, INK2)
        return y + 0.3
    for b in rows[:7]:
        r = b["ratio"]
        col = RED if r >= 1 else OUT if (r >= 0.8 or (mark is not None and r > mark + 0.1)) else MUTED
        pg.text(x, y, _cut(b["name"], 28), 9, INK, 600)
        pg.text(x + w, y, f"{round(r * 100)}%", 9, RED if r >= 1 else OUT if r >= 0.8 else INK2, 600, ha="right")
        pg.bar(x, y + 0.22, w, r, col, h=0.08, marker=mark)
        rem = b["remaining"]
        pg.text(x, y + 0.37, (f"Sisa {rupiah(rem)}" if rem >= 0 else f"Lewat {rupiah(-rem)}") + f" dari {rupiah(b['amount'])}",
                7.2, INK2)
        y += 0.62
    return y


def _notes(pg: _Page, x: float, y: float, w: float, notes: list[dict]) -> float:
    lines = []
    for n in notes[:6]:
        for i, ln in enumerate(_notes_lines(_plain(n["text"]), w - 0.55, 8.4)[:3]):
            lines.append((n["kind"], ln, i == 0))
    h = 0.62 + max(1, len(lines)) * 0.19 + len(notes[:6]) * 0.07
    pg.rect(x, y, w, h, SOFT, r=0.14)
    pg.text(x + 0.22, y + 0.22, "Yang perlu diperhatikan", 12.5, INK, 700)
    yy = y + 0.6
    if not lines:
        pg.text(x + 0.22, yy, "Belum ada perubahan yang berarti dibanding bulan lalu.", 8.4, INK2)
    colors = {"up": OUT, "price_up": OUT, "down": IN, "price_down": IN, "budget": RED}
    for kind, ln, first in lines:
        if first:
            yy += 0.07
            pg.rect(x + 0.22, yy + 0.04, 0.07, 0.07, colors.get(kind, INK3), r=0.015, z=2)
        pg.text(x + 0.38, yy, ln, 8.4, INK)
        yy += 0.19
    return y + h


def _table(pg: _Page, y: float, title: str, header: list[str], rows: list[list], cols: list[tuple],
           empty: str, sub: str | None = None, x0: float = X0, x1: float = X1) -> float:
    y = pg.h2(x0, y, title, sub)
    if not rows:
        pg.text(x0, y, empty, 8.6, INK2)
        return y + 0.32
    def cx(frac):
        return x0 + (x1 - x0) * frac
    for (frac, ha), htxt in zip(cols, header):
        pg.text(cx(frac), y, htxt, 7.3, INK2, 600, ha=ha)
    y += 0.2
    pg.line(x0, y, x1, y, AXIS, 0.8)
    for i, row in enumerate(rows):
        yy = y + 0.13
        for (frac, ha), cell in zip(cols, row):
            color, weight = INK, 400
            if isinstance(cell, tuple):
                cell, color, weight = (cell + (400,))[:3]
            pg.text(cx(frac), yy, str(cell), 8.4, color, weight, ha=ha, va="center")
        y += 0.26
        if i < len(rows) - 1:
            pg.line(x0, y, x1, y, LINE, 0.5)
    return y + 0.06


# ---------------------------------------------------------------------------- utama
def build(db: DB, uid: int, start: date, end: date) -> bytes:
    from .web import summary

    s = summary(db, uid, {"period": "custom", "start": start.isoformat(), "end": end.isoformat()})
    t = s["totals"]
    full_month = start.day == 1 and end == month_range(start.year, start.month)[1]
    label = f"{NAMA_BULAN[start.month]} {start.year}" if full_month or (start.day == 1 and end.month == start.month and end.year == start.year) \
        else f"{start:%d/%m/%Y} sampai {end:%d/%m/%Y}"
    pace = s.get("pace") or {"spent": t["expense"], "month": label, "day": max(1, (end - start).days + 1)}
    ins = s.get("insights") or {}
    made = now()
    out = io.BytesIO()
    plt.rcParams.update({"font.family": _FAMILY, "pdf.fonttype": 42})
    with PdfPages(out) as pdf:
        # ------------------------------------------------------------ halaman 1
        pg = _Page()
        pg.text(X0, 0.55, f"{config.WEB_APP_NAME}  |  Laporan keuangan", 8.5, INK2, 600)
        pg.text(X1, 0.55, f"Dibuat {made.day} {NAMA_BULAN[made.month][:3]} {made.year}, {made:%H.%M}", 7.5, INK3, ha="right")
        pg.text(X0, 0.78, label, 26, INK, 800)
        pg.text(X0, 1.3, f"{t['count']} transaksi" + (", bulan berjalan" if pace.get("is_current") else ""), 8.5, INK2)
        y = _hero(pg, 1.62, pace, label)
        y = _stats(pg, y + 0.2, s)
        y = _categories(pg, y + 0.45, s)
        _daily(pg, y + 0.3, s, bottom=H - 0.8)
        pg.footer(1, 2, "Pindah dana antar dompet sendiri (top-up e-wallet, antar rekening) tidak dihitung sebagai uang masuk atau keluar.")
        pg.save(pdf)

        # ------------------------------------------------------------ halaman 2
        pg = _Page()
        pg.text(X0, 0.55, f"{config.WEB_APP_NAME}  |  Laporan keuangan", 8.5, INK2, 600)
        pg.text(X0, 0.78, f"Rincian {label}", 18, INK, 800)
        top = 1.35
        colw = (X1 - X0 - 0.35) / 2
        yl = _budgets(pg, X0, top, colw, s)
        yr = _notes(pg, X0 + colw + 0.35, top - 0.05, colw, ins.get("notes") or [])
        y = max(yl, yr) + 0.35

        prices = ins.get("prices") or []
        if prices:
            prow = []
            for p in prices[:5]:
                up = p["diff"] > 0
                prow.append([_cut(p["name"], 30), _cut(p["store"] or "-", 22), f"{rupiah(p['before'])} ({p['before_month']})",
                             (rupiah(p["now"]), INK, 600),
                             (f"{'naik' if up else 'turun'} {abs(p['pct']):.1f}%".replace(".", ","), OUT if up else IN, 600)])
            y = _table(pg, y, "Harga barang yang berubah", ["Barang", "Toko", "Sebelumnya", "Sekarang", "Perubahan"], prow,
                       [(0, "left"), (0.34, "left"), (0.56, "left"), (0.84, "right"), (1.0, "right")], "",
                       "Dibandingkan dengan pembelian terakhir sebelum bulan ini, dari rincian struk") + 0.3

        big = db.q("""SELECT t.date, t.note, t.merchant, t.amount, c.name cat FROM transactions t
                      LEFT JOIN categories c ON c.id=t.category_id
                      WHERE t.user_id=? AND t.type='expense' AND t.date BETWEEN ? AND ?
                      ORDER BY t.amount DESC LIMIT 10""", (uid, start.isoformat(), end.isoformat()))
        n_big = 10 if not prices else 8
        y = _table(pg, y, "Pengeluaran terbesar", ["Tanggal", "Keterangan", "Kategori", "Jumlah"],
                   [[f"{date.fromisoformat(r['date']).day} {NAMA_BULAN[date.fromisoformat(r['date']).month][:3]}",
                     _cut(r["note"] or r["merchant"] or "-", 44), _cut(r["cat"] or "-", 22), (rupiah(r["amount"]), INK, 600)]
                    for r in big[:n_big]],
                   [(0, "left"), (0.12, "left"), (0.62, "left"), (1.0, "right")], "Belum ada pengeluaran.") + 0.3

        half = (X1 - X0 - 0.35) / 2
        irows = [[_cut(c["name"], 26), (rupiah(c["total"]), IN, 600)]
                 for c in sorted(s["income_categories"], key=lambda c: -c["total"])[:5]]
        moves = db.q("""SELECT a.name src, b.name dst, SUM(t.amount) total, COUNT(*) n FROM transactions t
                        LEFT JOIN accounts a ON a.id=t.account_id LEFT JOIN accounts b ON b.id=t.to_account_id
                        WHERE t.user_id=? AND t.type='transfer' AND t.date BETWEEN ? AND ?
                        GROUP BY t.account_id, t.to_account_id ORDER BY total DESC LIMIT 5""",
                     (uid, start.isoformat(), end.isoformat()))
        mrows = [[f"{_cut(m['src'] or '?', 12)} ke {_cut(m['dst'] or '?', 12)} ({m['n']}x)", (rupiah(m["total"]), INK2, 600)]
                 for m in moves]
        room = H - 0.8 - y
        if room > 0.9:
            _table(pg, y, "Sumber pemasukan", ["Kategori", "Jumlah"], irows[: max(1, int((room - 0.6) / 0.26))],
                   [(0, "left"), (1.0, "right")], "Belum ada pemasukan.", x0=X0, x1=X0 + half)
            _table(pg, y, "Pindah dana", ["Dari dan ke", "Jumlah"], mrows[: max(1, int((room - 0.6) / 0.26))],
                   [(0, "left"), (1.0, "right")], "Tidak ada pindah dana.", x0=X1 - half, x1=X1)
        pg.footer(2, 2)
        pg.save(pdf)
        d = pdf.infodict()
        d["Title"] = f"Laporan Keuangan {label}"
        d["Author"] = config.WEB_APP_NAME
    return out.getvalue()


def filename(start: date, end: date) -> str:
    name = "".join(ch for ch in config.WEB_APP_NAME if ch.isalnum()) or "Keuangan"
    if start.day == 1 and end == month_range(start.year, start.month)[1]:
        return f"Laporan-{name}-{start:%Y-%m}.pdf"
    return f"Laporan-{name}-{start:%Y%m%d}-{end:%Y%m%d}.pdf"
