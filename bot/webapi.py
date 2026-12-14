"""Operasi tulis untuk aplikasi web: catat/edit/hapus transaksi, scan struk, dompet & budget.

Setiap fungsi menerima (db, uid, data) dan mengembalikan dict JSON, atau melempar ApiError.
Semua masukan divalidasi dan dicek kepemilikannya (dompet/kategori/transaksi milik pengguna yang login).
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from datetime import date

from . import config, reports
from .categorizer import categorize, learn_from
from .db import DB
from .text_parser import parse_message
from .utils import today

TYPES = ("expense", "income", "transfer")
KINDS = ("cash", "bank", "ewallet", "credit")
MAX_AMOUNT = 1e12


class ApiError(Exception):
    def __init__(self, msg: str, code: int = 400):
        super().__init__(msg)
        self.code = code


def _strip_html(s: str | None) -> str | None:
    return re.sub(r"<[^>]+>", "", s).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">") if s else s


def _amount(v) -> float:
    try:
        a = float(v)
    except (TypeError, ValueError):
        raise ApiError("Nominal tidak valid") from None
    if not 0 < a <= MAX_AMOUNT:
        raise ApiError("Nominal harus lebih dari 0")
    return round(a, 2)


def _date(v) -> date:
    if not v:
        return today()
    try:
        d = date.fromisoformat(str(v)[:10])
    except ValueError:
        raise ApiError("Tanggal tidak valid") from None
    if abs((d - today()).days) > 3650:
        raise ApiError("Tanggal di luar rentang wajar")
    return d


def _text(v, n=200) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _own_account(db: DB, uid: int, acc_id) -> int:
    try:
        acc_id = int(acc_id)
    except (TypeError, ValueError):
        raise ApiError("Dompet tidak valid") from None
    if not db.q1("SELECT id FROM accounts WHERE id=? AND user_id=? AND archived=0", (acc_id, uid)):
        raise ApiError("Dompet tidak ditemukan")
    return acc_id


def _own_category(db: DB, uid: int, cat_id, type_: str) -> int:
    try:
        cat_id = int(cat_id)
    except (TypeError, ValueError):
        raise ApiError("Kategori tidak valid") from None
    row = db.q1("SELECT type FROM categories WHERE id=? AND user_id=?", (cat_id, uid))
    if not row:
        raise ApiError("Kategori tidak ditemukan")
    if row["type"] != type_:
        raise ApiError("Kategori tidak sesuai jenis transaksi")
    return cat_id


def tx_json(t) -> dict:
    return {"id": t["id"], "date": t["date"], "type": t["type"], "amount": t["amount"], "note": t["note"],
            "merchant": t["merchant"], "category_id": t["category_id"], "category": t["cat_name"], "icon": t["cat_icon"],
            "account_id": t["account_id"], "account": t["acc_name"], "to_account_id": t["to_account_id"],
            "to_account": t["to_acc_name"], "source": t["source"], "ref_no": t["ref_no"],
            "has_receipt": bool(t["receipt_path"]),
            "by": t["by_name"] if "by_name" in t.keys() else None}


def _after_write(db: DB, uid: int, tx_id: int) -> dict:
    t = db.get_tx(tx_id, uid)
    out = {"tx": tx_json(t)}
    if t["type"] == "expense":
        out["alert"] = _strip_html(reports.budget_alert(db, uid, t["category_id"], date.fromisoformat(t["date"])))
    if t["account_id"]:
        out["balance"] = {"account": t["acc_name"], "value": db.balance(t["account_id"])}
    return out


# ============================================================ dompet baru dari hasil scan
def _resolve_account(db: DB, uid: int, data: dict, field="account_id") -> tuple[int, str | None]:
    """account_id bisa berupa id, atau 'new' + new_account {name, kind} (dompet dibuat otomatis)."""
    if data.get(field) == "new":
        na = data.get("new_account") or {}
        name = _text(na.get("name"), 40)
        kind = na.get("kind") if na.get("kind") in KINDS else "bank"
        if not name:
            raise ApiError("Nama dompet baru kosong")
        existing = db.account_by_name(uid, name)
        if existing:
            return existing["id"], None
        return db.add_account(uid, name, kind, 0), name
    return _own_account(db, uid, data.get(field)), None


# ============================================================ transaksi
def create_tx(db: DB, uid: int, data: dict) -> dict:
    type_ = data.get("type")
    if type_ not in TYPES:
        raise ApiError("Jenis transaksi tidak valid")
    amount = _amount(data.get("amount"))
    d = _date(data.get("date"))
    note = _text(data.get("note"))
    acc_id, created = _resolve_account(db, uid, data)
    extra: dict = {"source": "web"}
    if type_ == "transfer":
        to_id = _own_account(db, uid, data.get("to_account_id"))
        if to_id == acc_id:
            raise ApiError("Dompet asal dan tujuan tidak boleh sama")
        cat_id = None
        note = note or "Transfer"
    else:
        to_id = None
        if data.get("category_id"):
            cat_id = _own_category(db, uid, data["category_id"], type_)
        else:
            cat_id = categorize(db, uid, note, type_)[0]["id"]
        note = note or (db.category(cat_id)["name"])

    scan = _take_scan(uid, data.get("scan_id")) if data.get("scan_id") else None
    if scan:
        extra = {"source": "ocr", "receipt_path": scan["path"], "image_hash": scan["image_hash"],
                 "ref_no": scan["ref_no"] or None, "raw_text": scan["raw_text"], "merchant": scan["merchant"]}
    tx_id = db.add_tx(uid, type_, amount, category_id=cat_id, account_id=acc_id, to_account_id=to_id,
                      date_=d, note=note, **extra)

    if scan and scan.get("items") and type_ != "transfer":
        from .categorizer import categorize as _cat
        rows = []
        for n, v in scan["items"]:
            c, conf, _ = _cat(db, uid, n, "expense")
            rows.append((n, v, c["id"] if conf >= 0.5 else cat_id))
        db.add_items(tx_id, uid, rows)
    # belajar dari koreksi pengguna
    if type_ != "transfer" and data.get("learn") and cat_id:
        learn_from(db, uid, note, extra.get("merchant", ""), cat_id)
    if scan and scan.get("bank") and data.get("account_changed") and not created:
        db.remember_bank_account(uid, scan["bank"], acc_id)
    # biaya admin transfer (opsional, dari hasil scan)
    fee = float(data.get("fee") or 0)
    if scan and fee and 0 < fee < 100_000 and type_ == "expense":
        fee_cat = db.category_by_name(uid, "Biaya Admin", "expense")
        db.add_tx(uid, "expense", fee, category_id=fee_cat["id"] if fee_cat else None, account_id=acc_id,
                  date_=d, note=f"Biaya admin {note[:40]}", source="ocr")
    out = _after_write(db, uid, tx_id)
    if created:
        out["created_account"] = created
    return out


def update_tx(db: DB, uid: int, tx_id: int, data: dict) -> dict:
    t = db.get_tx(tx_id, uid)
    if not t:
        raise ApiError("Transaksi tidak ditemukan", 404)
    fields: dict = {}
    type_ = data.get("type", t["type"])
    if type_ not in TYPES:
        raise ApiError("Jenis transaksi tidak valid")
    if "amount" in data:
        fields["amount"] = _amount(data["amount"])
    if "date" in data:
        fields["date"] = _date(data["date"]).isoformat()
    if "note" in data:
        fields["note"] = _text(data["note"]) or t["note"]
    if "account_id" in data:
        fields["account_id"] = _own_account(db, uid, data["account_id"])
    if type_ == "transfer":
        to_id = _own_account(db, uid, data.get("to_account_id", t["to_account_id"]))
        if to_id == fields.get("account_id", t["account_id"]):
            raise ApiError("Dompet asal dan tujuan tidak boleh sama")
        fields.update(type="transfer", to_account_id=to_id, category_id=None)
    else:
        cat_id = data.get("category_id", t["category_id"])
        if type_ != t["type"] and "category_id" not in data:
            cat_id = categorize(db, uid, t["note"], type_)[0]["id"]
        fields.update(type=type_, to_account_id=None, category_id=_own_category(db, uid, cat_id, type_))
        if fields["category_id"] != t["category_id"]:
            learn_from(db, uid, fields.get("note", t["note"]), t["merchant"], fields["category_id"])
    db.update_tx(tx_id, **fields)
    if "note" in fields and fields["note"] != t["note"]:
        from . import merchants
        merchants.learn_from_tx(db, uid, tx_id, fields["note"])
    return _after_write(db, uid, tx_id)


def delete_tx(db: DB, uid: int, tx_id: int) -> dict:
    if not db.delete_tx(tx_id, uid):
        raise ApiError("Transaksi tidak ditemukan", 404)
    return {"deleted": tx_id}


def get_tx(db: DB, uid: int, tx_id: int) -> dict:
    t = db.get_tx(tx_id, uid)
    if not t:
        raise ApiError("Transaksi tidak ditemukan", 404)
    out = tx_json(t)
    out["items"] = [{"name": i["name"], "qty": i["qty"], "amount": i["amount"]} for i in db.tx_items(tx_id, uid)]
    return {"tx": out}


def quick(db: DB, uid: int, data: dict) -> dict:
    """Ketik cepat seperti di Telegram: 'makan 25rb', '+5jt gaji @bca', 'tf 1jt bca ke dana' (boleh banyak baris)."""
    text = str(data.get("text") or "")[:2000]
    parsed = parse_message(db, uid, text)
    if not parsed:
        raise ApiError("Nominal tidak ditemukan. Contoh: makan siang 25rb")
    items = [{"type": p.type, "amount": p.amount, "note": p.note + (" " + " ".join(f"#{t}" for t in p.tags) if p.tags else ""),
              "date": p.date.isoformat(), "category_id": p.category_id, "category": p.category_name,
              "icon": p.category_icon, "account_id": p.account_id, "account": p.account_name,
              "to_account_id": p.to_account_id, "to_account": p.to_account_name} for p in parsed]
    if not data.get("save"):
        return {"items": items}
    saved = []
    for p in parsed:
        tx_id = db.add_tx(uid, p.type, p.amount, category_id=p.category_id, account_id=p.account_id,
                          to_account_id=p.to_account_id, date_=p.date, source="web",
                          note=p.note + (" " + " ".join(f"#{t}" for t in p.tags) if p.tags else ""))
        saved.append(tx_json(db.get_tx(tx_id, uid)))
    return {"saved": saved}


# ============================================================ scan struk / bukti transfer
_scans: dict[str, dict] = {}
_scan_lock = threading.Lock()
SCAN_TTL = 3600
MAX_UPLOAD = 15 * 1024 * 1024


def _take_scan(uid: int, scan_id) -> dict | None:
    with _scan_lock:
        s = _scans.pop(str(scan_id), None)
    if not s or s["uid"] != uid or s["expires"] < time.time():
        raise ApiError("Hasil scan kedaluwarsa, silakan scan ulang")
    return s


def scan(db: DB, uid: int, data: bytes, filename: str, mime: str) -> dict:
    from .ocr import extract_text
    from .receipt_parser import parse_ocr
    from .wallets import choose_account

    if not data:
        raise ApiError("File kosong")
    if len(data) > MAX_UPLOAD:
        raise ApiError("File terlalu besar (maks 15 MB)")
    is_pdf = data[:4] == b"%PDF"
    is_img = data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:4] == b"RIFF"
    if not (is_pdf or is_img):
        raise ApiError("Format belum didukung. Kirim foto JPG/PNG/WebP atau PDF.")
    from .ocr import OcrUnavailable
    try:
        ocr = extract_text(data, filename, mime)
    except OcrUnavailable:
        raise ApiError("Pembaca struk (PaddleOCR) sedang tidak aktif atau baru dimulai ulang. Coba lagi sebentar, "
                       "atau catat manual.") from None
    except Exception as e:  # noqa: BLE001
        raise ApiError(f"Gagal membaca dokumen: {e}") from None
    r = parse_ocr(ocr)
    from . import merchants
    merchants.apply(db, uid, r, ocr.text)
    if not r.amount:
        raise ApiError("Nominal tidak ditemukan. Foto lebih dekat, terang, dan tidak miring, atau catat manual.")

    folder = config.RECEIPT_DIR / str(uid)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{today():%Y%m%d}_{ocr.image_hash}{'.pdf' if is_pdf else '.jpg'}"
    if is_img and data[:3] != b"\xff\xd8\xff":  # simpan sebagai JPEG agar seragam
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.open(io.BytesIO(data)).convert("RGB").save(buf, "JPEG", quality=85)
        data = buf.getvalue()
    path.write_bytes(data)

    type_ = r.direction
    hint = " ".join([r.merchant, r.memo, " ".join(n for n, _ in r.items[:8])])
    cat, conf, _ = categorize(db, uid, hint + (" transfer masuk" if r.doc_type == "transfer" and type_ == "income" else ""),
                              type_)
    acc_id, new_acc, reason = choose_account(db, uid, r)
    d = r.date or today()
    dup = db.find_duplicate(uid, r.amount, d, ocr.image_hash, r.ref_no or None)
    note = r.title + (f" — {r.memo}" if r.memo else "")

    scan_id = secrets.token_urlsafe(12)
    with _scan_lock:
        now = time.time()
        for k in [k for k, v in _scans.items() if v["expires"] < now]:
            _scans.pop(k, None)
        _scans[scan_id] = {"uid": uid, "path": str(path), "image_hash": ocr.image_hash, "ref_no": r.ref_no,
                           "raw_text": ocr.text[:4000], "merchant": r.merchant, "bank": r.bank,
                           "items": [] if r.doc_type == "transfer" else list(r.items),
                           "expires": now + SCAN_TTL}
    return {
        "scan_id": scan_id,
        "draft": {"type": type_, "amount": r.amount, "date": d.isoformat(), "note": note[:120],
                  "category_id": cat["id"], "account_id": acc_id if acc_id else ("new" if new_acc else None),
                  "new_account": new_acc, "fee": r.fee},
        "doc_type": r.doc_type, "confidence": r.confidence, "category_confidence": conf, "account_reason": reason,
        "bank": r.bank, "merchant": r.merchant, "ref_no": r.ref_no, "items": r.items[:30], "notes": r.notes,
        "amount_line": r.amount_line, "duplicate_of": dup["id"] if dup else None, "ocr_text": ocr.text[:3000],
        "alternatives": list(r.alternatives or []),
    }


# ============================================================ dompet
def add_account(db: DB, uid: int, data: dict) -> dict:
    name = _text(data.get("name"), 40)
    if not name:
        raise ApiError("Nama dompet wajib diisi")
    kind = data.get("kind") if data.get("kind") in KINDS else "bank"
    initial = float(data.get("initial") or 0)
    acc_id = db.add_account(uid, name, kind, initial)
    return {"account_id": acc_id}


def adjust_account(db: DB, uid: int, acc_id: int, data: dict) -> dict:
    acc_id = _own_account(db, uid, acc_id)
    try:
        target = float(data.get("balance"))
    except (TypeError, ValueError):
        raise ApiError("Saldo tidak valid") from None
    diff = target - db.balance(acc_id)
    db.run("UPDATE accounts SET initial_balance=initial_balance+? WHERE id=?", (diff, acc_id))
    return {"account_id": acc_id, "balance": db.balance(acc_id), "adjusted_by": diff}


def set_default_account(db: DB, uid: int, acc_id: int) -> dict:
    db.set_default_account(uid, _own_account(db, uid, acc_id))
    return {"ok": True}


def archive_account(db: DB, uid: int, acc_id: int) -> dict:
    acc_id = _own_account(db, uid, acc_id)
    if len(db.accounts(uid)) <= 1:
        raise ApiError("Minimal harus ada satu dompet")
    db.archive_account(acc_id)
    d = db.default_account(uid)
    if d:
        db.set_default_account(uid, d["id"])
    return {"archived": acc_id}


# ============================================================ budget
def set_budget(db: DB, uid: int, data: dict) -> dict:
    amount = _amount(data.get("amount"))
    cat = data.get("category_id")
    cat_id = None if cat in (None, "", "total") else _own_category(db, uid, cat, "expense")
    db.set_budget(uid, cat_id, amount)
    return {"ok": True}


def delete_budget(db: DB, uid: int, data: dict) -> dict:
    cat = data.get("category_id")
    cat_id = None if cat in (None, "", "total") else _own_category(db, uid, cat, "expense")
    db.delete_budget(uid, cat_id)
    return {"ok": True}
