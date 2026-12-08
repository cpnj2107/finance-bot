"""Laporan teks, insight otomatis, dan grafik (matplotlib)."""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from .db import DB  # noqa: E402
from .utils import NAMA_BULAN, esc, month_range, progress_bar, rupiah, short_rupiah, today  # noqa: E402

PALETTE = ["#2563eb", "#16a34a", "#f59e0b", "#dc2626", "#7c3aed", "#0891b2",
           "#db2777", "#65a30d", "#ea580c", "#475569", "#0d9488", "#a16207"]


BIG_TX = 500_000  # transaksi sebesar ini dianggap sekali jalan (sewa, cicilan, tagihan) — tidak diproyeksikan


def project_spending(db: DB, uid: int, start: date, ref: date, end: date, category_id: int | None = None) -> float:
    """Proyeksi pengeluaran sampai `end` berdasarkan data `start`..`ref`.

    Pengeluaran rutin kecil (makan, transport, belanja) diproyeksikan dari rata-rata hariannya,
    sedangkan transaksi besar (>= BIG_TX) hanya dihitung sekali agar proyeksi tidak melambung."""
    rows = db.list_tx(uid, start, ref, limit=0, type_="expense", category_id=category_id)
    spent = sum(t["amount"] for t in rows)
    small = sum(t["amount"] for t in rows if t["amount"] < BIG_TX)
    elapsed = (ref - start).days + 1
    remaining = max(0, (end - start).days + 1 - elapsed)
    return spent + small / max(1, elapsed) * remaining


# ------------------------------------------------------------------ teks
def summary_text(db: DB, uid: int, start: date, end: date, label: str) -> str:
    t = db.totals(uid, start, end)
    net = t["income"] - t["expense"]
    lines = [f"📊 <b>Ringkasan {esc(label)}</b>", ""]
    lines.append(f"💰 Pemasukan   : <b>{rupiah(t['income'])}</b>")
    lines.append(f"💸 Pengeluaran : <b>{rupiah(t['expense'])}</b>")
    lines.append(f"{'📈' if net >= 0 else '📉'} Selisih     : <b>{rupiah(net, sign=True)}</b>")
    if t["income"] > 0:
        rate = net / t["income"] * 100
        lines.append(f"🏦 Rasio tabungan: <b>{rate:.0f}%</b>")
    lines.append(f"🧾 Jumlah transaksi: {t['count']}")

    cats = db.by_category(uid, start, end, "expense")
    if cats:
        lines += ["", "<b>Pengeluaran per kategori</b>"]
        tot = t["expense"] or 1
        for c in cats[:10]:
            pct = c["total"] / tot
            lines.append(f"{c['icon']} {esc(c['name'])}\n   {progress_bar(pct, 12)} {pct * 100:.0f}% · {rupiah(c['total'])}")
    inc = db.by_category(uid, start, end, "income")
    if inc:
        lines += ["", "<b>Sumber pemasukan</b>"]
        for c in inc[:6]:
            lines.append(f"{c['icon']} {esc(c['name'])}: {rupiah(c['total'])}")

    tops = db.top_merchants(uid, start, end)
    if tops:
        lines += ["", "<b>Top pengeluaran</b>"]
        for i, m in enumerate(tops, 1):
            lines.append(f"{i}. {esc((m['m'] or '-')[:30])} — {rupiah(m['total'])} ({m['n']}x)")

    days = (min(end, today()) - start).days + 1
    if days > 1 and t["expense"]:
        lines += ["", f"📅 Rata-rata pengeluaran/hari: <b>{rupiah(t['expense'] / days)}</b>"]
    return "\n".join(lines)


def balance_text(db: DB, uid: int) -> str:
    accs = db.accounts(uid)
    lines = ["👛 <b>Saldo Dompet</b>", ""]
    total = 0.0
    icons = {"cash": "💵", "bank": "🏦", "ewallet": "📱", "credit": "💳"}
    d_acc = db.default_account(uid)
    for a in accs:
        b = db.balance(a["id"])
        total += b
        star = " ⭐" if d_acc and a["id"] == d_acc["id"] else ""
        lines.append(f"{icons.get(a['kind'], '💼')} {esc(a['name'])}{star}: <b>{rupiah(b)}</b>")
    lines += ["", f"Σ Total: <b>{rupiah(total)}</b>"]
    debts = db.debts(uid)
    if debts:
        hut = sum(d["amount"] - d["paid"] for d in debts if d["kind"] == "hutang")
        piu = sum(d["amount"] - d["paid"] for d in debts if d["kind"] == "piutang")
        lines.append(f"🧮 Kekayaan bersih (saldo + piutang − hutang): <b>{rupiah(total + piu - hut)}</b>")
    lines.append("\n⭐ = dompet default")
    return "\n".join(lines)


def budget_text(db: DB, uid: int, ref: date | None = None) -> str:
    ref = ref or today()
    start, end = month_range(ref.year, ref.month)
    days_total = (end - start).days + 1
    days_passed = (ref - start).days + 1
    budgets = db.budgets(uid)
    if not budgets:
        return ("Belum ada budget.\n\nContoh:\n<code>/budget makan 1,5jt</code>\n"
                "<code>/budget total 6jt</code> (batas semua pengeluaran)")
    lines = [f"🎯 <b>Budget {NAMA_BULAN[ref.month]} {ref.year}</b> (hari ke-{days_passed}/{days_total})", ""]
    for b in budgets:
        spent = db.spent(uid, start, end, b["category_id"])
        ratio = spent / b["amount"] if b["amount"] else 0
        name = f"{b['cat_icon']} {b['cat_name']}" if b["category_id"] else "🧮 TOTAL"
        flag = "🔴" if ratio >= 1 else "🟠" if ratio >= 0.8 else "🟢"
        remaining = b["amount"] - spent
        days_left = max(1, days_total - days_passed + 1)
        lines.append(f"{flag} <b>{esc(name)}</b>")
        lines.append(f"   {progress_bar(ratio, 12)} {ratio * 100:.0f}%")
        lines.append(f"   {rupiah(spent)} / {rupiah(b['amount'])}")
        if remaining >= 0:
            lines.append(f"   Sisa {rupiah(remaining)} · aman {rupiah(remaining / days_left)}/hari")
        else:
            lines.append(f"   ⚠️ Lewat {rupiah(-remaining)}")
        # proyeksi akhir bulan
        if days_passed >= 3 and spent > 0:
            proj = project_spending(db, uid, start, ref, end, b["category_id"])
            if proj > b["amount"] and ratio < 1:
                lines.append(f"   📈 Proyeksi akhir bulan {rupiah(proj)} (berisiko lewat)")
    return "\n".join(lines)


def budget_alert(db: DB, uid: int, category_id: int | None, d: date) -> str | None:
    """Dipanggil setelah transaksi pengeluaran: beri peringatan bila budget hampir/sudah habis."""
    start, end = month_range(d.year, d.month)
    msgs = []
    for b in db.budgets(uid):
        if b["category_id"] not in (None, category_id):
            continue
        spent = db.spent(uid, start, end, b["category_id"])
        ratio = spent / b["amount"] if b["amount"] else 0
        name = b["cat_name"] if b["category_id"] else "TOTAL"
        if ratio >= 1:
            msgs.append(f"🔴 Budget <b>{esc(name)}</b> terlampaui: {rupiah(spent)} / {rupiah(b['amount'])}")
        elif ratio >= 0.8:
            msgs.append(f"🟠 Budget <b>{esc(name)}</b> sudah {ratio * 100:.0f}% (sisa {rupiah(b['amount'] - spent)})")
    return "\n".join(msgs) or None


def insights(db: DB, uid: int, ref: date | None = None) -> str:
    """Analisis otomatis berbasis statistik sederhana (tanpa AI)."""
    ref = ref or today()
    cur_s, cur_e = month_range(ref.year, ref.month)
    py, pm = (ref.year, ref.month - 1) if ref.month > 1 else (ref.year - 1, 12)
    prev_s, prev_e = month_range(py, pm)
    # bandingkan periode yang setara (hari 1..N bulan lalu)
    n = ref.day
    prev_cut = min(prev_e, prev_s + timedelta(days=n - 1))
    cur = db.totals(uid, cur_s, ref)
    prev = db.totals(uid, prev_s, prev_cut)
    out = [f"🔍 <b>Insight {NAMA_BULAN[ref.month]} {ref.year}</b>", ""]

    if prev["expense"]:
        diff = (cur["expense"] - prev["expense"]) / prev["expense"] * 100
        arrow = "naik" if diff > 0 else "turun"
        out.append(f"• Pengeluaran {arrow} <b>{abs(diff):.0f}%</b> dibanding periode yang sama bulan lalu "
                   f"({rupiah(prev['expense'])} → {rupiah(cur['expense'])}).")
    cur_cat = {c["name"]: c["total"] for c in db.by_category(uid, cur_s, ref)}
    prev_cat = {c["name"]: c["total"] for c in db.by_category(uid, prev_s, prev_cut)}
    changes = []
    for k, v in cur_cat.items():
        pv = prev_cat.get(k, 0)
        if pv and v - pv > 50_000:
            changes.append((v - pv, k, (v - pv) / pv * 100))
    for delta, k, pct in sorted(changes, reverse=True)[:3]:
        out.append(f"• {esc(k)} naik {rupiah(delta)} (+{pct:.0f}%).")

    if cur_cat:
        top = max(cur_cat.items(), key=lambda x: x[1])
        share = top[1] / (cur["expense"] or 1) * 100
        out.append(f"• Pos terbesar: <b>{esc(top[0])}</b> ({share:.0f}% pengeluaran).")

    # hari paling boros
    series = db.daily_series(uid, cur_s, ref)
    exp_days = {r["date"]: r["total"] for r in series if r["type"] == "expense"}
    if exp_days:
        d_max = max(exp_days.items(), key=lambda x: x[1])
        out.append(f"• Hari paling boros: {d_max[0][8:10]}/{d_max[0][5:7]} ({rupiah(d_max[1])}).")
        weekday = defaultdict(float)
        for ds, v in exp_days.items():
            weekday[date.fromisoformat(ds).weekday()] += v
        hari = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
        wd = max(weekday.items(), key=lambda x: x[1])[0]
        out.append(f"• Pengeluaran cenderung tinggi di hari <b>{hari[wd]}</b>.")

    # transaksi kecil yang menumpuk
    small = [t for t in db.list_tx(uid, cur_s, ref, limit=0, type_="expense") if t["amount"] <= 30_000]
    if len(small) >= 10:
        out.append(f"• Ada {len(small)} transaksi kecil (≤30rb) senilai total <b>{rupiah(sum(t['amount'] for t in small))}</b>. "
                   "Pengeluaran kecil seperti ini sering tidak terasa.")

    # proyeksi
    days_total = (cur_e - cur_s).days + 1
    if ref.day >= 3 and cur["expense"]:
        proj = project_spending(db, uid, cur_s, ref, cur_e)
        out.append(f"• Proyeksi pengeluaran akhir bulan: <b>{rupiah(proj)}</b> "
                   f"(transaksi besar ≥{rupiah(BIG_TX)} tidak dikalikan).")
        if cur["income"]:
            out.append(f"• Proyeksi sisa uang bulan ini: <b>{rupiah(cur['income'] - proj, sign=True)}</b>.")

    # aturan 50/30/20
    if cur["income"]:
        needs = sum(cur_cat.get(k, 0) for k in ("Belanja Harian", "Tagihan & Utilitas", "Rumah", "Transportasi",
                                                 "Kesehatan", "Pendidikan", "Keluarga & Anak"))
        wants = sum(cur_cat.get(k, 0) for k in ("Makan & Minum", "Hiburan & Gaya Hidup"))
        saving = cur["income"] - cur["expense"]
        inc = cur["income"]
        out += ["", "<b>Cek aturan 50/30/20</b>",
                f"Kebutuhan {needs / inc * 100:.0f}% (ideal ≤50%) · Keinginan {wants / inc * 100:.0f}% (ideal ≤30%) · "
                f"Tabungan {saving / inc * 100:.0f}% (ideal ≥20%)"]

    if len(out) <= 2:
        out.append("Data belum cukup. Catat transaksi beberapa hari dulu ya 🙂")
    return "\n".join(out)


# ------------------------------------------------------------------ grafik
def _fmt_axis(ax):
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: short_rupiah(v)))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.25)


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def chart_category(db: DB, uid: int, start: date, end: date, label: str) -> bytes | None:
    cats = db.by_category(uid, start, end, "expense")
    if not cats:
        return None
    names = [c["name"] for c in cats]
    vals = [c["total"] for c in cats]
    if len(names) > 8:
        names = names[:7] + ["Lainnya (gabungan)"]
        vals = vals[:7] + [sum(vals[7:])]
    fig, ax = plt.subplots(figsize=(7, 5.2))
    wedges, _ = ax.pie(vals, colors=PALETTE[: len(vals)], startangle=90, counterclock=False,
                       wedgeprops=dict(width=0.42, edgecolor="white", linewidth=2))
    total = sum(vals)
    ax.text(0, 0.08, short_rupiah(total), ha="center", va="center", fontsize=18, fontweight="bold")
    ax.text(0, -0.14, "total", ha="center", va="center", fontsize=10, color="#64748b")
    ax.legend(wedges, [f"{n} · {short_rupiah(v)} ({v / total * 100:.0f}%)" for n, v in zip(names, vals)],
              loc="center left", bbox_to_anchor=(1, 0.5), frameon=False, fontsize=10)
    ax.set_title(f"Pengeluaran per kategori — {label}", fontsize=12, loc="left")
    return _png(fig)


def chart_daily(db: DB, uid: int, start: date, end: date, label: str) -> bytes | None:
    rows = db.daily_series(uid, start, end)
    if not rows:
        return None
    end = min(end, today())
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    exp = {r["date"]: r["total"] for r in rows if r["type"] == "expense"}
    vals = [exp.get(d.isoformat(), 0) for d in days]
    cum = []
    s = 0
    for v in vals:
        s += v
        cum.append(s)
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.bar([d.day for d in days], vals, color="#2563eb", alpha=0.85, label="Harian")
    ax2 = ax.twinx()
    ax2.plot([d.day for d in days], cum, color="#dc2626", linewidth=2, label="Kumulatif")
    budget = next((b for b in db.budgets(uid) if b["category_id"] is None), None)
    if budget:
        ax2.axhline(budget["amount"], color="#f59e0b", linestyle="--", linewidth=1.5, label="Budget total")
    _fmt_axis(ax)
    ax.set_ylim(bottom=0)
    top2 = max(cum[-1] if cum else 0, budget["amount"] if budget else 0) * 1.1 or 1
    ax2.set_ylim(0, top2)
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: short_rupiah(v)))
    ax2.spines[["top"]].set_visible(False)
    ax2.set_ylabel("Kumulatif", color="#dc2626", fontsize=9)
    ax.set_xlabel("Tanggal")
    ax.set_title(f"Pengeluaran harian — {label}", loc="left", fontsize=12, pad=28)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False, fontsize=9)
    return _png(fig)


def chart_trend(db: DB, uid: int, months: int = 6) -> bytes | None:
    rows = db.monthly_series(uid, months)
    if not rows:
        return None
    yms = sorted({r["ym"] for r in rows})
    if len(yms) < 2:
        return None  # tren baru bermakna setelah minimal 2 bulan data
    inc = {r["ym"]: r["total"] for r in rows if r["type"] == "income"}
    exp = {r["ym"]: r["total"] for r in rows if r["type"] == "expense"}
    x = range(len(yms))
    fig, ax = plt.subplots(figsize=(8, 4.2))
    w = 0.38
    ax.bar([i - w / 2 for i in x], [inc.get(m, 0) for m in yms], w, label="Pemasukan", color="#16a34a")
    ax.bar([i + w / 2 for i in x], [exp.get(m, 0) for m in yms], w, label="Pengeluaran", color="#dc2626")
    net = [inc.get(m, 0) - exp.get(m, 0) for m in yms]
    ax.plot(list(x), net, color="#2563eb", marker="o", linewidth=2, label="Selisih")
    ax.axhline(0, color="#94a3b8", linewidth=0.8)
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{NAMA_BULAN[int(m[5:])][:3]} {m[2:4]}" for m in yms])
    _fmt_axis(ax)
    ax.legend(frameon=False, fontsize=9)
    ax.set_title(f"Tren {len(yms)} bulan terakhir", loc="left", fontsize=12)
    return _png(fig)
