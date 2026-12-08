"""Fungsi bantu: format rupiah, parsing nominal & tanggal berbahasa Indonesia."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import config

TZ = ZoneInfo(config.TIMEZONE)

BULAN = {
    "jan": 1, "januari": 1, "january": 1,
    "feb": 2, "februari": 2, "february": 2, "pebruari": 2,
    "mar": 3, "maret": 3, "march": 3,
    "apr": 4, "april": 4,
    "mei": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7,
    "agu": 8, "agt": 8, "agus": 8, "agustus": 8, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oktober": 10, "oct": 10, "october": 10,
    "nov": 11, "nop": 11, "november": 11, "nopember": 11,
    "des": 12, "desember": 12, "dec": 12, "december": 12,
}
NAMA_BULAN = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
              "Agustus", "September", "Oktober", "November", "Desember"]


def now() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    return now().date()


def rupiah(amount: float, sign: bool = False) -> str:
    """1500000 -> 'Rp1.500.000'."""
    neg = amount < 0
    s = f"{abs(round(amount)):,.0f}".replace(",", ".")
    prefix = "-" if neg else ("+" if sign and amount > 0 else "")
    return f"{prefix}Rp{s}"


def short_rupiah(amount: float) -> str:
    a = abs(amount)
    if a >= 1_000_000_000:
        v = f"{a / 1_000_000_000:.1f}M"
    elif a >= 1_000_000:
        v = f"{a / 1_000_000:.1f}jt"
    elif a >= 1_000:
        v = f"{a / 1_000:.0f}rb"
    else:
        v = f"{a:.0f}"
    return ("-" if amount < 0 else "") + v.replace(".0", "")


# ---------------------------------------------------------------- nominal
_MULT = {
    "rb": 1e3, "ribu": 1e3, "k": 1e3, "rbu": 1e3,
    "jt": 1e6, "juta": 1e6, "jeti": 1e6,
    "miliar": 1e9, "milyar": 1e9, "m": 1e9,
}
AMOUNT_RE = re.compile(
    r"(?<![\w.,])(?:rp\.?\s*)?(\d+(?:[.,]\d+)*)\s*(rb|ribu|rbu|k|jt|juta|jeti|miliar|milyar|m)?(?![\w])",
    re.IGNORECASE,
)


def parse_number(num: str) -> float | None:
    """Mengubah string angka gaya Indonesia/Inggris menjadi float.

    '1.500.000' -> 1500000, '1,5' -> 1.5, '25.000,00' -> 25000, '1,250,000.00' -> 1250000
    """
    num = num.strip()
    if not num:
        return None
    if "." in num and "," in num:
        if num.rfind(",") > num.rfind("."):  # 25.000,50 (ID)
            num = num.replace(".", "").replace(",", ".")
        else:  # 1,250,000.00 (EN)
            num = num.replace(",", "")
    elif "," in num:
        parts = num.split(",")
        if len(parts) > 2 or (len(parts[-1]) == 3 and len(parts) == 2 and len(parts[0]) <= 3):
            num = num.replace(",", "")  # 1,500 / 1,500,000 ribuan
        else:
            num = num.replace(",", ".")  # desimal 1,5
    elif "." in num:
        parts = num.split(".")
        if len(parts) > 2 or len(parts[-1]) == 3:
            num = num.replace(".", "")  # 1.500.000 ribuan
        # else desimal 1.5
    try:
        return float(num)
    except ValueError:
        return None


def parse_amount(text: str) -> tuple[float | None, tuple[int, int] | None]:
    """Mencari nominal pertama dalam teks bebas. Return (nilai, (start, end))."""
    for m in AMOUNT_RE.finditer(text):
        val = parse_number(m.group(1))
        if val is None:
            continue
        suf = (m.group(2) or "").lower()
        if suf:
            val *= _MULT[suf]
        elif val < 100 and not re.search(r"rp", m.group(0), re.I):
            # angka kecil tanpa satuan kemungkinan bukan nominal (mis. "2 porsi")
            continue
        return val, m.span()
    return None, None


# ---------------------------------------------------------------- tanggal
def parse_date_text(text: str, base: date | None = None) -> tuple[date | None, str]:
    """Mendeteksi kata tanggal di input manual. Return (tanggal, teks_tanpa_tanggal)."""
    base = base or today()
    t = text
    rules = [
        (r"\b(kemarin lusa|kmrn lusa)\b", lambda m: base - timedelta(days=2)),
        (r"\b(kemarin|kemaren|kmrn|kmr|yesterday)\b", lambda m: base - timedelta(days=1)),
        (r"\b(hari ini|hr ini|today)\b", lambda m: base),
        (r"\b(\d{1,2})\s+hari\s+(?:yang\s+|yg\s+)?lalu\b", lambda m: base - timedelta(days=int(m.group(1)))),
    ]
    for pat, fn in rules:
        m = re.search(pat, t, re.I)
        if m:
            return fn(m), (t[: m.start()] + t[m.end():]).strip()
    pre = r"\b(?:(?:tgl|tanggal)\.?\s*)?"
    m = re.search(pre + r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", t, re.I)
    if m:
        d = _safe_date(m.group(3), m.group(2), m.group(1), base)
        if d:
            return d, (t[: m.start()] + t[m.end():]).strip()
    m = re.search(pre + r"(\d{1,2})\s+([a-z]{3,9})\.?(?:\s+(\d{4}))?\b", t, re.I)
    if m and m.group(2).lower() in BULAN:
        d = _safe_date(m.group(3), BULAN[m.group(2).lower()], m.group(1), base)
        if d:
            return d, (t[: m.start()] + t[m.end():]).strip()
    return None, text


def _safe_date(y, mth, d, base: date) -> date | None:
    try:
        no_year = not y
        y = int(y) if y else base.year
        if y < 100:
            y += 2000
        res = date(y, int(mth), int(d))
        # tanpa tahun & jatuh jauh di masa depan (mis. Januari mengetik "27 desember") -> tahun lalu
        if no_year and res > base + timedelta(days=60):
            res = date(y - 1, int(mth), int(d)) if not (int(mth) == 2 and int(d) == 29) else res
        return res
    except (ValueError, TypeError):
        return None


def month_range(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return start, end


def period_range(period: str, ref: date | None = None) -> tuple[date, date, str]:
    """'hari', 'minggu', 'bulan', 'bulanlalu', 'tahun' -> (awal, akhir, label)."""
    ref = ref or today()
    p = (period or "bulan").lower()
    if p in ("hari", "today", "harian"):
        return ref, ref, f"Hari ini ({ref:%d/%m/%Y})"
    if p in ("kemarin",):
        d = ref - timedelta(days=1)
        return d, d, f"Kemarin ({d:%d/%m/%Y})"
    if p in ("minggu", "pekan", "week", "mingguan"):
        s = ref - timedelta(days=ref.weekday())
        return s, s + timedelta(days=6), f"Minggu ini ({s:%d/%m} – {s + timedelta(days=6):%d/%m})"
    if p in ("bulanlalu", "lalu", "lastmonth"):
        y, m = (ref.year, ref.month - 1) if ref.month > 1 else (ref.year - 1, 12)
        s, e = month_range(y, m)
        return s, e, f"{NAMA_BULAN[m]} {y}"
    if p in ("tahun", "year", "tahunan"):
        return date(ref.year, 1, 1), date(ref.year, 12, 31), f"Tahun {ref.year}"
    m = re.fullmatch(r"(\d{1,2})[/-](\d{4})", p)
    if m:
        s, e = month_range(int(m.group(2)), int(m.group(1)))
        return s, e, f"{NAMA_BULAN[int(m.group(1))]} {m.group(2)}"
    s, e = month_range(ref.year, ref.month)
    return s, e, f"{NAMA_BULAN[ref.month]} {ref.year}"


def progress_bar(ratio: float, width: int = 10) -> str:
    ratio = max(0.0, ratio)
    filled = min(width, round(ratio * width))
    return "█" * filled + "░" * (width - filled)


def esc(s: str) -> str:
    """Escape HTML untuk parse_mode HTML Telegram."""
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
