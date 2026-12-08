"""Dashboard web lokal (tanpa dependensi tambahan, memakai http.server bawaan Python).

Berjalan di thread terpisah bersama bot dan membaca database yang sama, jadi data
selalu sinkron dengan yang dicatat lewat Telegram.

Keamanan:
- Default hanya bisa dibuka dari komputer yang sama (WEB_HOST=127.0.0.1).
- Agar bisa dibuka dari HP di WiFi yang sama, set WEB_HOST=0.0.0.0 DAN WEB_PIN.
  Tanpa PIN, server otomatis kembali ke 127.0.0.1 demi keamanan.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import mimetypes
import socket
import threading
import time
from datetime import date, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config, reports
from .db import DB
from .exporter import export_excel
from .utils import NAMA_BULAN, month_range, period_range, today

log = logging.getLogger("financebot.web")
STATIC = Path(__file__).parent / "static"
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]


# ====================================================================== data
def _period(q: dict) -> tuple[date, date, str]:
    p = q.get("period", "bulan")
    if p == "custom":
        try:
            s = date.fromisoformat(q["start"])
            e = date.fromisoformat(q["end"])
            if e < s:
                s, e = e, s
            return s, e, f"{s:%d/%m/%Y} – {e:%d/%m/%Y}"
        except (KeyError, ValueError):
            pass
    if p == "3bulan":
        t = today()
        y, m = t.year, t.month - 2
        while m < 1:
            m += 12
            y -= 1
        s = date(y, m, 1)
        return s, month_range(t.year, t.month)[1], f"3 bulan terakhir ({NAMA_BULAN[m][:3]} – {NAMA_BULAN[t.month][:3]} {t.year})"
    return period_range(p)


def previous_period(s: date, e: date) -> tuple[date, date]:
    """Periode pembanding: bulan/tahun kalender sebelumnya bila periodenya selaras kalender,
    selain itu periode dengan panjang sama tepat sebelum `s`."""
    if s.day == 1 and e == month_range(e.year, e.month)[1]:
        months = (e.year - s.year) * 12 + e.month - s.month + 1
        y, m = s.year, s.month - months
        while m < 1:
            m += 12
            y -= 1
        ps = date(y, m, 1)
        return ps, s - timedelta(days=1)
    length = (e - s).days + 1
    return s - timedelta(days=length), s - timedelta(days=1)


def _pct(cur: float, prev: float) -> float | None:
    return None if not prev else round((cur - prev) / prev * 100, 1)


def summary(db: DB, uid: int, q: dict) -> dict:
    s, e, label = _period(q)
    t = today()
    tot = db.totals(uid, s, e)
    length = (e - s).days + 1
    ps, pe = previous_period(s, e)
    # untuk periode yang sedang berjalan, bandingkan dengan potongan setara periode sebelumnya
    if s <= t <= e:
        elapsed = (t - s).days
        pe = min(pe, ps + timedelta(days=elapsed))
    prev = db.totals(uid, ps, pe)
    days_elapsed = max(1, (min(e, t) - s).days + 1) if s <= t else length
    net = tot["income"] - tot["expense"]

    # dompet
    accounts = []
    icons = {"cash": "💵", "bank": "🏦", "ewallet": "📱", "credit": "💳"}
    d_acc = db.default_account(uid)
    for a in db.accounts(uid):
        accounts.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "icon": icons.get(a["kind"], "💼"),
                         "balance": db.balance(a["id"]), "default": bool(d_acc and d_acc["id"] == a["id"])})
    total_balance = sum(a["balance"] for a in accounts)
    debts = [dict(d) | {"remaining": d["amount"] - d["paid"]} for d in db.debts(uid)]
    hutang = sum(d["remaining"] for d in debts if d["kind"] == "hutang")
    piutang = sum(d["remaining"] for d in debts if d["kind"] == "piutang")

    # deret waktu: harian bila <= 62 hari, selain itu bulanan
    rows = db.daily_series(uid, s, e)
    by_day: dict[str, dict] = {}
    for r in rows:
        by_day.setdefault(r["date"], {"income": 0.0, "expense": 0.0})[r["type"]] = r["total"]
    series, unit = [], "day"
    last = min(e, t) if s <= t else e
    if length <= 62:
        d = s
        while d <= last:
            v = by_day.get(d.isoformat(), {})
            series.append({"key": d.isoformat(), "label": f"{d.day} {NAMA_BULAN[d.month][:3]}",
                           "weekday": HARI[d.weekday()], "expense": v.get("expense", 0.0),
                           "income": v.get("income", 0.0)})
            d += timedelta(days=1)
    else:
        unit = "month"
        agg: dict[str, dict] = {}
        for k, v in by_day.items():
            m = agg.setdefault(k[:7], {"income": 0.0, "expense": 0.0})
            m["income"] += v.get("income", 0)
            m["expense"] += v.get("expense", 0)
        y, m = s.year, s.month
        while date(y, m, 1) <= last:
            k = f"{y}-{m:02d}"
            series.append({"key": k, "label": f"{NAMA_BULAN[m][:3]} {str(y)[2:]}",
                           "expense": agg.get(k, {}).get("expense", 0.0), "income": agg.get(k, {}).get("income", 0.0)})
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)

    # budget (bulan dari tanggal akhir periode, atau bulan ini)
    ref = t if s <= t <= e else e
    bs, be = month_range(ref.year, ref.month)
    bdays = (be - bs).days + 1
    bpassed = min(bdays, (ref - bs).days + 1)
    budgets = []
    for b in db.budgets(uid):
        spent = db.spent(uid, bs, be, b["category_id"])
        proj = (reports.project_spending(db, uid, bs, ref, be, b["category_id"])
                if bpassed >= 3 and ref == t else None)
        budgets.append({
            "name": b["cat_name"] if b["category_id"] else "Total pengeluaran",
            "icon": b["cat_icon"] if b["category_id"] else "🧮", "is_total": b["category_id"] is None,
            "amount": b["amount"], "spent": spent, "ratio": spent / b["amount"] if b["amount"] else 0,
            "remaining": b["amount"] - spent,
            "safe_per_day": max(0.0, b["amount"] - spent) / max(1, bdays - bpassed + 1) if ref == t else None,
            "projection": proj,
        })
    budgets.sort(key=lambda x: (not x["is_total"], -x["ratio"]))

    # kumulatif bulan berjalan vs budget total
    cumulative = None
    if length <= 31 and s.day == 1 and e == month_range(s.year, s.month)[1]:
        total_budget = next((b["amount"] for b in budgets if b["is_total"]), None)
        run, pts = 0.0, []
        for p in series:
            run += p["expense"]
            pts.append(round(run, 2))
        cumulative = {"labels": [p["label"] for p in series], "values": pts, "budget": total_budget,
                      "days_in_month": length}

    # tren 12 bulan
    trend = []
    y, m = t.year, t.month
    months = []
    for _ in range(12):
        months.append((y, m))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    for y, m in reversed(months):
        ms, me = month_range(y, m)
        tt = db.totals(uid, ms, me)
        cur = (y, m) == (t.year, t.month)
        trend.append({"label": f"{NAMA_BULAN[m][:3]} {str(y)[2:]}" + ("*" if cur else ""), "income": tt["income"],
                      "expense": tt["expense"], "partial": cur})
    while trend and not trend[0]["income"] and not trend[0]["expense"]:
        trend.pop(0)  # buang bulan kosong di awal

    goals = []
    for g in db.goals(uid):
        need = None
        if g["deadline"]:
            dl = date.fromisoformat(g["deadline"])
            months_left = max(1, (dl.year - t.year) * 12 + dl.month - t.month)
            need = max(0.0, g["target"] - g["saved"]) / months_left
        goals.append({"id": g["id"], "name": g["name"], "target": g["target"], "saved": g["saved"],
                      "deadline": g["deadline"], "need_per_month": need})

    recurring = [{"note": r["note"], "amount": r["amount"], "type": r["type"], "freq": r["freq"],
                  "next": r["next_date"], "icon": r["cat_icon"] or ""} for r in db.recurring(uid)][:6]

    insight_html = reports.insights(db, uid, ref).replace("\n", "<br>")

    # ---------- perbandingan kategori: periode ini vs periode pembanding
    cur_c = {c["id"]: c for c in db.by_category(uid, s, min(e, t) if s <= t else e, "expense")}
    prev_c = {c["id"]: c for c in db.by_category(uid, ps, pe, "expense")}
    cat_compare = []
    for cid in set(cur_c) | set(prev_c):
        c = cur_c.get(cid) or prev_c.get(cid)
        cur_v = cur_c[cid]["total"] if cid in cur_c else 0.0
        prev_v = prev_c[cid]["total"] if cid in prev_c else 0.0
        cat_compare.append({"id": cid, "name": c["name"], "icon": c["icon"], "current": cur_v, "previous": prev_v,
                            "diff": cur_v - prev_v, "pct": _pct(cur_v, prev_v)})
    cat_compare.sort(key=lambda x: max(x["current"], x["previous"]), reverse=True)

    # ---------- tren per kategori (12 bulan)
    first_ym = f"{months[-1][0]}-{months[-1][1]:02d}"
    rows_ct = db.q(
        """SELECT substr(t.date,1,7) ym, t.category_id cid, SUM(t.amount) total FROM transactions t
           WHERE t.user_id=? AND t.type='expense' AND substr(t.date,1,7)>=? GROUP BY ym, cid""",
        (uid, first_ym))
    ym_list = [f"{y}-{m:02d}" for y, m in reversed(months)]
    # buang bulan kosong di awal (sama seperti tren)
    used = {r["ym"] for r in rows_ct}
    while ym_list and ym_list[0] not in used:
        ym_list.pop(0)
    per_cat: dict[int, dict] = {}
    for r in rows_ct:
        if r["cid"] is None or r["ym"] not in ym_list:
            continue
        per_cat.setdefault(r["cid"], {})[r["ym"]] = r["total"]
    cat_trend = []
    for cid, vals in per_cat.items():
        c = db.category(cid)
        if not c:
            continue
        series_v = [round(vals.get(ym, 0.0), 2) for ym in ym_list]
        cat_trend.append({"id": cid, "name": c["name"], "icon": c["icon"], "values": series_v,
                          "total": sum(series_v), "avg": sum(series_v) / max(1, len(series_v))})
    cat_trend.sort(key=lambda x: x["total"], reverse=True)

    return {
        "period": {"start": s.isoformat(), "end": e.isoformat(), "label": label, "days": length,
                   "days_elapsed": days_elapsed, "is_current": s <= t <= e},
        "totals": {"income": tot["income"], "expense": tot["expense"], "net": net, "count": tot["count"],
                   "savings_rate": (net / tot["income"] * 100) if tot["income"] else None,
                   "avg_per_day": tot["expense"] / days_elapsed if tot["expense"] else 0,
                   "projection": (reports.project_spending(db, uid, s, t, e)
                                  if (s <= t <= e and days_elapsed >= 3 and length > 7) else None)},
        "compare": {"income": _pct(tot["income"], prev["income"]), "expense": _pct(tot["expense"], prev["expense"]),
                    "prev_start": ps.isoformat(), "prev_end": pe.isoformat(),
                    "cur_end": (min(e, t) if s <= t <= e else e).isoformat()},
        "category_compare": cat_compare,
        "category_trend": {"labels": [f"{NAMA_BULAN[int(ym[5:])][:3]} {ym[2:4]}" + ("*" if ym == f"{t:%Y-%m}" else "")
                                      for ym in ym_list],
                           "partial_last": bool(ym_list) and ym_list[-1] == f"{t:%Y-%m}",
                           "categories": cat_trend},
        "balance": {"total": total_balance, "net_worth": total_balance + piutang - hutang, "hutang": hutang,
                    "piutang": piutang},
        "accounts": accounts,
        "categories": [dict(id=c["id"], name=c["name"], icon=c["icon"], total=c["total"], n=c["n"])
                       for c in db.by_category(uid, s, e, "expense")],
        "income_categories": [dict(name=c["name"], icon=c["icon"], total=c["total"], n=c["n"])
                              for c in db.by_category(uid, s, e, "income")],
        "series": {"unit": unit, "points": series},
        "cumulative": cumulative,
        "budgets": budgets,
        "budget_month": f"{NAMA_BULAN[ref.month]} {ref.year}",
        "trend": trend,
        "top": [dict(name=m["m"] or "-", total=m["total"], n=m["n"]) for m in db.top_merchants(uid, s, e, 5)],
        "goals": goals,
        "debts": [{"id": d["id"], "kind": d["kind"], "person": d["person"], "remaining": d["remaining"],
                   "amount": d["amount"], "due": d["due"], "note": d["note"]} for d in debts],
        "recurring": recurring,
        "insight_html": insight_html,
        "generated_at": time.strftime("%H:%M:%S"),
    }


def transactions(db: DB, uid: int, q: dict) -> dict:
    s, e, _ = _period(q)
    per = 25
    page = max(0, int(q.get("page", 0) or 0))
    filt = dict(search=q.get("q") or None, type_=q.get("type") or None,
                category_id=int(q["cat"]) if q.get("cat") else None,
                account_id=int(q["acc"]) if q.get("acc") else None)
    rows = db.list_tx(uid, s, e, limit=per + 1, offset=page * per, **filt)
    allrows = db.list_tx(uid, s, e, limit=0, **filt)
    out = []
    for t in rows[:per]:
        out.append({"id": t["id"], "date": t["date"], "type": t["type"], "amount": t["amount"],
                    "note": t["note"], "merchant": t["merchant"], "category": t["cat_name"], "icon": t["cat_icon"],
                    "account": t["acc_name"], "to_account": t["to_acc_name"], "source": t["source"],
                    "ref_no": t["ref_no"], "has_receipt": bool(t["receipt_path"])})
    return {"rows": out, "page": page, "has_more": len(rows) > per, "count": len(allrows),
            "sum_expense": sum(t["amount"] for t in allrows if t["type"] == "expense"),
            "sum_income": sum(t["amount"] for t in allrows if t["type"] == "income")}


def meta(db: DB, uid: int) -> dict:
    return {
        "users": [{"id": u["id"], "name": u["name"]} for u in _visible_users(db)],
        "uid": uid,
        "categories": [{"id": c["id"], "name": c["name"], "icon": c["icon"], "type": c["type"]}
                       for c in db.categories(uid)],
        "accounts": [{"id": a["id"], "name": a["name"]} for a in db.accounts(uid, include_archived=True)],
    }


def _visible_users(db: DB):
    users = db.all_users()
    if config.ALLOWED_USER_IDS:
        users = [u for u in users if u["id"] in config.ALLOWED_USER_IDS]
    return users


# ====================================================================== HTTP
def _token(pin: str) -> str:
    return hmac.new((config.TOKEN or "financebot").encode(), f"dash:{pin}".encode(), hashlib.sha256).hexdigest()


class Handler(BaseHTTPRequestHandler):
    db: DB = None  # diisi saat start
    pin: str = ""
    server_version = "FinanceDashboard/1.0"

    def log_message(self, fmt, *args):  # senyapkan log akses
        log.debug("%s - %s", self.address_string(), fmt % args)

    # ---------------------------------------------------------- helpers
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(), "application/json; charset=utf-8")

    def _authed(self) -> bool:
        if not self.pin:
            return True
        c = SimpleCookie(self.headers.get("Cookie", ""))
        tok = c.get("fb_session")
        return bool(tok and hmac.compare_digest(tok.value, _token(self.pin)))

    def _uid(self, q: dict) -> int | None:
        users = _visible_users(self.db)
        ids = [u["id"] for u in users]
        try:
            want = int(q.get("uid", 0))
        except ValueError:
            want = 0
        if want in ids:
            return want
        return ids[0] if ids else None

    # ---------------------------------------------------------- routes
    def do_POST(self):
        if urlparse(self.path).path != "/login":
            return self._send(404, b"not found", "text/plain")
        n = min(int(self.headers.get("Content-Length", 0) or 0), 1000)
        form = parse_qs(self.rfile.read(n).decode(errors="ignore"))
        pin = (form.get("pin") or [""])[0]
        if self.pin and hmac.compare_digest(pin, self.pin):
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", f"fb_session={_token(self.pin)}; HttpOnly; SameSite=Strict; Path=/; "
                                           "Max-Age=2592000")
            self.end_headers()
        else:
            time.sleep(1.5)  # perlambat tebak-tebakan PIN
            self._send(200, _login_page("PIN salah, coba lagi.").encode(), "text/html; charset=utf-8")

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        path = url.path
        try:
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if not self._authed():
                if path.startswith("/api/") or path in ("/export.xlsx", "/receipt"):
                    return self._json({"error": "unauthorized"}, 401)
                return self._send(200, _login_page().encode(), "text/html; charset=utf-8")
            if path == "/logout":
                self.send_response(303)
                self.send_header("Location", "/")
                self.send_header("Set-Cookie", "fb_session=; Max-Age=0; Path=/")
                return self.end_headers()
            if path in ("/", "/index.html"):
                return self._static("dashboard.html")
            uid = self._uid(q)
            if uid is None:
                return self._json({"error": "nouser"}, 404)
            if path == "/api/meta":
                return self._json(meta(self.db, uid))
            if path == "/api/summary":
                return self._json(summary(self.db, uid, q))
            if path == "/api/tx":
                return self._json(transactions(self.db, uid, q))
            if path == "/receipt":
                return self._receipt(uid, q)
            if path == "/export.xlsx":
                s, e, _ = _period(q)
                data = export_excel(self.db, uid, s, e)
                return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": f'attachment; filename="Keuangan_{s:%Y%m%d}-{e:%Y%m%d}.xlsx"'})
            self._send(404, b"not found", "text/plain")
        except Exception as ex:  # noqa: BLE001
            log.exception("dashboard error")
            self._json({"error": str(ex)}, 500)

    def _static(self, name: str):
        f = (STATIC / name).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def _receipt(self, uid: int, q: dict):
        t = self.db.get_tx(int(q.get("id", 0) or 0), uid)
        if not t or not t["receipt_path"]:
            return self._send(404, b"not found", "text/plain")
        f = resolve_receipt(t["receipt_path"], uid)
        if config.RECEIPT_DIR.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = "application/pdf" if f.suffix.lower() == ".pdf" else "image/jpeg"
        self._send(200, f.read_bytes(), ctype)


def resolve_receipt(stored: str, uid: int) -> Path:
    """Path file bukti. Bila database dipindah dari Windows ke Linux (atau folder berubah),
    path lama 'D:\\finance-bot\\data\\receipts\\123\\x.jpg' dicari ulang di RECEIPT_DIR/<uid>/x.jpg."""
    from pathlib import PureWindowsPath

    p = Path(stored)
    if p.is_file():
        return p.resolve()
    name = PureWindowsPath(stored).name if "\\" in stored else p.name
    return (config.RECEIPT_DIR / str(uid) / name).resolve()


def _login_page(err: str = "") -> str:
    msg = f'<p class="err">{err}</p>' if err else ""
    return f"""<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Masuk — Dashboard Keuangan</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f4f5f7;color:#191919;display:grid;
place-items:center;min-height:100vh;margin:0}}
form{{background:#fff;padding:32px;border-radius:14px;box-shadow:0 1px 3px rgba(0,0,0,.08);width:min(320px,88vw)}}
h1{{font-size:20px;margin:0 0 4px}} p{{color:#666;font-size:14px;margin:0 0 20px}}
input{{width:100%;box-sizing:border-box;padding:12px;font-size:18px;border:1px solid #ccc;border-radius:8px;
letter-spacing:4px;text-align:center}}
button{{width:100%;margin-top:12px;padding:12px;font-size:16px;border:0;border-radius:8px;background:#2370cd;
color:#fff;cursor:pointer}} .err{{color:#c62828}}
@media (prefers-color-scheme:dark){{body{{background:#0b0b0b;color:#efefef}}form{{background:#191919}}
input{{background:#222;color:#efefef;border-color:#444}}}}
</style></head><body><form method="post" action="/login"><h1>💰 Dashboard Keuangan</h1>
<p>Masukkan PIN dashboard (WEB_PIN di file .env).</p>{msg}
<input name="pin" type="password" inputmode="numeric" autocomplete="current-password" autofocus required>
<button>Masuk</button></form></body></html>"""


# ====================================================================== start
_server: ThreadingHTTPServer | None = None


def lan_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # tidak benar-benar mengirim paket
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def urls() -> list[str]:
    if not _server:
        return []
    port = _server.server_address[1]
    out = [f"http://localhost:{port}"]
    if _server.server_address[0] == "0.0.0.0":
        ip = lan_ip()
        if ip:
            out.append(f"http://{ip}:{port}")
    return out


def start(db: DB) -> ThreadingHTTPServer | None:
    global _server
    if not config.WEB_ENABLED:
        return None
    host, port, pin = config.WEB_HOST, config.WEB_PORT, config.WEB_PIN
    if host not in ("127.0.0.1", "localhost") and not pin:
        log.warning("WEB_HOST=%s tanpa WEB_PIN tidak aman — dashboard hanya dibuka untuk komputer ini (127.0.0.1). "
                    "Isi WEB_PIN di .env agar bisa diakses dari HP.", host)
        host = "127.0.0.1"
    Handler.db, Handler.pin = db, pin
    try:
        _server = ThreadingHTTPServer((host, port), Handler)
    except OSError as e:
        log.error("Dashboard gagal berjalan di port %s: %s (ganti WEB_PORT di .env)", port, e)
        return None
    _server.daemon_threads = True
    threading.Thread(target=_server.serve_forever, name="dashboard", daemon=True).start()
    for u in urls():
        log.info("Dashboard web: %s", u)
    return _server


def stop():
    if _server:
        _server.shutdown()
