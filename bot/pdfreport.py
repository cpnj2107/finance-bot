"""Laporan bulanan PDF (A4, 2 halaman) tanpa browser: matplotlib + PdfPages.

Halaman 1: ringkasan angka, pengeluaran per kategori, pengeluaran harian.
Halaman 2: budget, saldo dompet, 10 pengeluaran terbesar, pindah dana, pemasukan, insight.
Dikirim otomatis ke Telegram tiap tanggal 1 (laporan bulan lalu) dan lewat /laporanpdf.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

from . import config, reports  # noqa: E402
from .db import DB  # noqa: E402
from .utils import NAMA_BULAN, month_range, rupiah  # noqa: E402

BLUE, GREEN, ORANGE, RED = "#257de0", "#00b894", "#f47230", "#c62828"
INK, INK2, GRID, SOFT = "#191919", "#666666", "#e7e7e7", "#f4f6f9"
A4 = (8.27, 11.69)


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


def _pct(p) -> str:
    if p is None:
        return "tidak ada pembanding"
    if abs(p) < 0.5:
        return "≈ sama dgn periode lalu"
    return f"{'▲' if p > 0 else '▼'} {abs(p):.0f}% vs periode lalu".replace(".", ",")


def _kpi(fig, x, y, w, h, label, value, foot, color=INK):
    ax = fig.add_axes([x, y, w, h])
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((0, 0), 1, 1, boxstyle="round,pad=0,rounding_size=0.06", fc=SOFT, ec="none",
                                transform=ax.transAxes))
    ax.text(0.07, 0.74, label, fontsize=8.5, color=INK2, transform=ax.transAxes)
    ax.text(0.07, 0.40, value, fontsize=13.5, weight="bold", color=color, transform=ax.transAxes)
    ax.text(0.07, 0.14, foot, fontsize=7.5, color=INK2, transform=ax.transAxes)


def _table(fig, rect, title, header, rows, aligns, empty="Tidak ada data"):
    ax = fig.add_axes(rect)
    ax.axis("off")
    ax.set_title(title, loc="left", fontsize=11, weight="bold", color=INK, pad=6)
    if not rows:
        ax.text(0, 0.9, empty, fontsize=8.5, color=INK2, transform=ax.transAxes, va="top")
        return
    lh = 0.21 / (rect[3] * A4[1])                     # tinggi baris tetap ±0,21 inci
    rows = rows[: max(1, int(1 / lh) - 1)]
    xs = [a[0] for a in aligns]
    for j, htxt in enumerate(header):
        ax.text(xs[j], 1 - lh * 0.5, htxt, fontsize=7.5, color=INK2, weight="bold", transform=ax.transAxes,
                ha=aligns[j][1], va="center")
    ax.plot([0, 1], [1 - lh, 1 - lh], color=GRID, lw=0.8, transform=ax.transAxes, clip_on=False)
    for i, row in enumerate(rows, start=1):
        y = 1 - lh * (i + 0.5)
        for j, cell in enumerate(row):
            color = INK
            if isinstance(cell, tuple):
                cell, color = cell
            ax.text(xs[j], y, str(cell), fontsize=8, color=color, transform=ax.transAxes, ha=aligns[j][1], va="center")
        ax.plot([0, 1], [1 - lh * (i + 1)] * 2, color=GRID, lw=0.4, transform=ax.transAxes, clip_on=False)


def build(db: DB, uid: int, start: date, end: date) -> bytes:
    from .web import summary

    s = summary(db, uid, {"period": "custom", "start": start.isoformat(), "end": end.isoformat()})
    t, bal = s["totals"], s["balance"]
    if start.day == 1 and end == month_range(start.year, start.month)[1]:
        label = f"{NAMA_BULAN[start.month]} {start.year}"
    else:
        label = f"{start:%d/%m/%Y} – {end:%d/%m/%Y}"
    out = io.BytesIO()
    plt.rcParams.update({"font.family": "DejaVu Sans", "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#c2c2c2", "xtick.color": INK2, "ytick.color": INK2})
    with PdfPages(out) as pdf:
        # ------------------------------------------------------------ halaman 1
        fig = plt.figure(figsize=A4)
        fig.text(0.07, 0.955, "Laporan Keuangan", fontsize=20, weight="bold", color=INK)
        fig.text(0.07, 0.932, f"{config.WEB_APP_NAME} · {label}", fontsize=11, color=INK2)
        fig.text(0.93, 0.955, f"Dibuat {datetime.now():%d/%m/%Y %H:%M}", fontsize=7.5, color=INK2, ha="right")
        net = t["net"]
        _kpi(fig, 0.07, 0.835, 0.205, 0.075, "Pemasukan", rupiah(t["income"]), _pct(s["compare"]["income"]), GREEN)
        _kpi(fig, 0.29, 0.835, 0.205, 0.075, "Pengeluaran", rupiah(t["expense"]), _pct(s["compare"]["expense"]))
        _kpi(fig, 0.51, 0.835, 0.205, 0.075, "Selisih", ("+" if net > 0 else "") + rupiah(net),
             f"tabungan {t['savings_rate']:.0f}%".replace(".", ",") if t["savings_rate"] is not None else f"{t['count']} transaksi",
             GREEN if net >= 0 else RED)
        _kpi(fig, 0.73, 0.835, 0.205, 0.075, "Saldo semua dompet", rupiah(bal["total"]),
             f"kekayaan bersih {_short(bal['net_worth'])}" if (bal["hutang"] or bal["piutang"])
             else f"{len(s['accounts'])} dompet")

        cats = sorted(s["categories"], key=lambda c: -c["total"])
        top = cats[:10]
        if len(cats) > 10:
            top.append({"name": f"Lainnya ({len(cats) - 10} kategori)", "total": sum(c["total"] for c in cats[10:])})
        ax = fig.add_axes([0.30, 0.47, 0.60, 0.32])
        ax.set_title("Pengeluaran per kategori", loc="left", fontsize=11, weight="bold", color=INK, pad=8,
                     x=-0.39)
        if top:
            names = [_plain(c["name"])[:26] for c in top][::-1]
            vals = [c["total"] for c in top][::-1]
            bars = ax.barh(names, vals, color=BLUE, height=0.62)
            tot = t["expense"] or 1
            for b, v in zip(bars, vals):
                ax.text(b.get_width(), b.get_y() + b.get_height() / 2, f"  {_short(v)} · {v / tot * 100:.0f}%",
                        va="center", fontsize=7.5, color=INK)
            ax.set_xlim(0, max(vals) * 1.35)
            ax.xaxis.set_visible(False)
            ax.spines["bottom"].set_visible(False)
            ax.tick_params(axis="y", labelsize=8, length=0)
        else:
            ax.axis("off")
            ax.text(0, 0.5, "Belum ada pengeluaran pada periode ini.", fontsize=9, color=INK2)

        pts = s["series"]["points"]
        ax2 = fig.add_axes([0.09, 0.10, 0.84, 0.28])
        unit = "harian" if s["series"]["unit"] == "day" else "bulanan"
        ax2.set_title(f"Pengeluaran {unit}", loc="left", fontsize=11, weight="bold", color=INK, pad=8)
        if pts:
            xs = list(range(len(pts)))
            ax2.bar(xs, [p["expense"] for p in pts], color=BLUE, width=0.7)
            step = max(1, len(pts) // 10)
            ax2.set_xticks(xs[::step])
            ax2.set_xticklabels([p["label"] for p in pts][::step], fontsize=7)
            ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: _short(v)))
            ax2.tick_params(axis="y", labelsize=7)
            ax2.grid(axis="y", color=GRID, lw=0.6)
            ax2.set_axisbelow(True)
            if t["expense"]:
                avg = t["avg_per_day"]
                if s["series"]["unit"] == "day":
                    ax2.axhline(avg, color=ORANGE, lw=1, ls="--")
                    ax2.text(xs[-1], avg, f" rata-rata {_short(avg)}/hari", fontsize=7, color=ORANGE, va="bottom",
                             ha="right")
        fig.text(0.07, 0.04, "Pindah dana antar dompet (top-up e-wallet, antar rekening sendiri) tidak dihitung "
                             "sebagai pemasukan/pengeluaran.", fontsize=7, color=INK2)
        fig.text(0.93, 0.04, "1/2", fontsize=7, color=INK2, ha="right")
        pdf.savefig(fig)
        plt.close(fig)

        # ------------------------------------------------------------ halaman 2
        fig = plt.figure(figsize=A4)
        fig.text(0.07, 0.955, f"Rincian · {label}", fontsize=14, weight="bold", color=INK)

        brows = []
        for b in s["budgets"]:
            r = b["ratio"]
            st = ("Terlampaui", RED) if r > 1 else ("Hampir habis", ORANGE) if r >= 0.8 else ("Aman", GREEN)
            brows.append([_plain(b["name"])[:24], rupiah(b["amount"]), rupiah(b["spent"]),
                          f"{r * 100:.0f}%", st])
        _table(fig, [0.07, 0.72, 0.86, 0.19], f"Budget ({s['budget_month']})",
               ["Kategori", "Budget", "Terpakai", "%", "Status"], brows[:7],
               [(0, "left"), (0.52, "right"), (0.72, "right"), (0.82, "right"), (1.0, "right")],
               "Belum ada budget. Atur di aplikasi web: Lainnya → Budget.")

        arows = [[_plain(a["name"])[:26], {"cash": "Tunai", "bank": "Bank", "ewallet": "E-wallet",
                                            "credit": "Kartu kredit"}.get(a["kind"], a["kind"]),
                  (rupiah(a["balance"]), RED if a["balance"] < 0 else INK)] for a in s["accounts"]][:8]
        arows.append([("Total", INK), "", (rupiah(bal["total"]), INK)])
        _table(fig, [0.07, 0.50, 0.40, 0.18], "Saldo dompet", ["Dompet", "Jenis", "Saldo"], arows,
               [(0, "left"), (0.55, "left"), (1.0, "right")])

        irows = [[_plain(c["name"])[:24], rupiah(c["total"])] for c in
                 sorted(s["income_categories"], key=lambda c: -c["total"])[:8]]
        _table(fig, [0.53, 0.50, 0.40, 0.18], "Pemasukan per kategori", ["Kategori", "Jumlah"], irows,
               [(0, "left"), (1.0, "right")], "Belum ada pemasukan.")

        big = db.q("""SELECT t.date, t.note, t.amount, c.name cat FROM transactions t
                      LEFT JOIN categories c ON c.id=t.category_id
                      WHERE t.user_id=? AND t.type='expense' AND t.date BETWEEN ? AND ?
                      ORDER BY t.amount DESC LIMIT 10""", (uid, start.isoformat(), end.isoformat()))
        _table(fig, [0.07, 0.25, 0.86, 0.21], "10 pengeluaran terbesar", ["Tanggal", "Keterangan", "Kategori", "Jumlah"],
               [[date.fromisoformat(r["date"]).strftime("%d/%m"), _plain(r["note"])[:40], _plain(r["cat"] or "-")[:18],
                 rupiah(r["amount"])] for r in big],
               [(0, "left"), (0.11, "left"), (0.62, "left"), (1.0, "right")])

        moves = db.q("""SELECT a.name src, b.name dst, SUM(t.amount) total, COUNT(*) n FROM transactions t
                        LEFT JOIN accounts a ON a.id=t.account_id LEFT JOIN accounts b ON b.id=t.to_account_id
                        WHERE t.user_id=? AND t.type='transfer' AND t.date BETWEEN ? AND ?
                        GROUP BY t.account_id, t.to_account_id ORDER BY total DESC LIMIT 6""",
                     (uid, start.isoformat(), end.isoformat()))
        _table(fig, [0.07, 0.05, 0.40, 0.16], "Pindah dana", ["Dari → Ke", "Jumlah"],
               [[f"{_plain(m['src'] or '?')[:12]} → {_plain(m['dst'] or '?')[:12]} ({m['n']}x)", rupiah(m["total"])]
                for m in moves][:5], [(0, "left"), (1.0, "right")], "Tidak ada pindah dana.")

        ins = [ln for ln in (_plain(x) for x in reports.insights(db, uid, end).splitlines()) if ln][:7]
        axi = fig.add_axes([0.53, 0.05, 0.40, 0.16])
        axi.axis("off")
        axi.set_title("Catatan otomatis", loc="left", fontsize=11, weight="bold", color=INK, pad=6)
        y = 0.95
        import textwrap
        for ln in ins:
            for part in textwrap.wrap(ln, 62)[:3]:
                axi.text(0, y, part, fontsize=7.3, color=INK, transform=axi.transAxes, va="top")
                y -= 0.085
            y -= 0.03
            if y < 0:
                break
        fig.text(0.93, 0.03, "2/2", fontsize=7, color=INK2, ha="right")
        pdf.savefig(fig)
        plt.close(fig)
        d = pdf.infodict()
        d["Title"] = f"Laporan Keuangan {label}"
        d["Author"] = config.WEB_APP_NAME
    return out.getvalue()


def filename(start: date, end: date) -> str:
    name = "".join(ch for ch in config.WEB_APP_NAME if ch.isalnum()) or "Keuangan"
    if start.day == 1 and end == month_range(start.year, start.month)[1]:
        return f"Laporan-{name}-{start:%Y-%m}.pdf"
    return f"Laporan-{name}-{start:%Y%m%d}-{end:%Y%m%d}.pdf"
