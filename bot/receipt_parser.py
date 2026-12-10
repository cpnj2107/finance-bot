"""Ekstraksi data terstruktur dari teks OCR struk / invoice / bukti transfer.

Sepenuhnya berbasis aturan (regex + kamus + skor), tanpa LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from .utils import BULAN, parse_number, today

# ------------------------------------------------------------------ kamus
BANKS = {
    "BCA": r"\bbca\b|m-?bca|klikbca|mybca|bank central asia",
    "Mandiri": r"\bmandiri\b|livin",
    "BRI": r"\bbri\b|brimo|bank rakyat",
    "BNI": r"\bbni\b|wondr|bank negara",
    "BSI": r"\bbsi\b|bank syariah indonesia|byond",
    "CIMB Niaga": r"cimb|octo",
    "Permata": r"permata",
    "Danamon": r"danamon|d-bank",
    "BTN": r"\bbtn\b",
    "Jago": r"\bjago\b",
    "SeaBank": r"sea ?bank",
    "blu": r"\bblu\b|blu by bca",
    "Jenius": r"jenius|\bbtpn\b",
    "BPD DIY": r"bpd ?diy|bank bpd",
    "DANA": r"\bdana\b",
    "OVO": r"\bovo\b",
    "GoPay": r"go-?pay|gojek",
    "ShopeePay": r"shopee ?pay",
    "LinkAja": r"link ?aja",
    "Flip": r"\bflip\b",
}

KNOWN_MERCHANTS = [
    "Indomaret", "Alfamart", "Alfamidi", "Lawson", "FamilyMart", "Circle K", "Superindo", "Hypermart",
    "Transmart", "Lotte Mart", "Hero", "Giant", "Ranch Market", "Farmers Market", "Yogya", "Griya", "Mirota",
    "Pamella", "Gramedia", "Guardian", "Watsons", "Century", "Kimia Farma", "K24", "Ace Hardware", "Informa",
    "IKEA", "Mr DIY", "Miniso", "Uniqlo", "Matahari", "Ramayana", "Starbucks", "Janji Jiwa", "Kopi Kenangan",
    "Fore Coffee", "Point Coffee", "Chatime", "Mixue", "McDonald's", "KFC", "Burger King", "Pizza Hut",
    "Domino's", "HokBen", "Solaria", "Richeese", "A&W", "Wendy's", "J.CO", "Breadtalk", "Roti O", "Holland Bakery",
    "Pertamina", "Shell", "BP AKR", "Vivo", "PLN", "Telkomsel", "IndiHome", "Tokopedia", "Shopee", "Lazada",
    "Blibli", "Traveloka", "Tiket.com", "GoFood", "GrabFood", "ShopeeFood", "GoMart", "GrabMart", "GoSend",
    "GoRide", "GoCar", "GrabBike", "GrabCar", "Maxim", "inDrive", "Grab", "Gojek", "XXI", "CGV", "Cinepolis", "Mie Gacoan", "Bakmi GM",
    "Sate Khas Senayan", "Warunk Upnormal", "Es Teh Indonesia", "Haus!", "Tomoro Coffee",
    # minimarket / supermarket / department store
    "Alfa Express", "Indomaret Point", "AEON", "Lulu", "Foodhall", "Grand Lucky", "Diamond", "Tip Top",
    "Hari Hari", "Total Buah", "Toserba", "Borma", "Toko Merah", "Sogo", "Metro", "Centro", "Transmart",
    "Electronic City", "Erafone", "iBox", "Courts", "Hartono", "Sociolla", "Boots", "Apotek K24", "Viva Apotek",
    "Apotek Roxy", "Executive", "Zara", "H&M", "Pull&Bear", "Bershka", "Cotton On", "Sport Station",
    "Planet Sports", "Eiger", "The Body Shop", "Daiso", "Kawan Lama", "Ace", "Toys Kingdom", "Periplus",
    # makanan & minuman
    "Gong Cha", "Xing Fu Tang", "Excelso", "Kopi Soe", "Kopi Nako", "Sour Sally", "Tous Les Jours",
    "Paris Baguette", "Yoshinoya", "Marugame", "Pepper Lunch", "Ichiban Sushi", "Sushi Tei", "Genki Sushi",
    "Imperial Kitchen", "D'Cost", "Hanamasa", "Gokana", "Waroeng Steak", "Ayam Geprek Bensu", "Bebek Kaleyo",
    "Shihlin", "Chatime", "Hop Hop", "Dum Dum", "Kopi Kulo", "Lawson", "Subway", "Carl's Jr", "Texas Chicken",
    "Popeyes", "Yoshinoya", "Ramen Ya", "Raa Cha", "Sushi Hiro", "Steak 21", "Bakmi Naga", "Kenangan Signature",
    "Jiwa Toast", "Roti Boy", "Auntie Anne's", "Chatterbox", "Baskin Robbins", "Haagen-Dazs", "Dunkin",
    # SPBU / parkir / tol
    "BP", "Secure Parking", "Centrepark", "Sky Parking", "Jasa Marga",
]

# Nama PT di bagian bawah struk -> nama toko yang dikenal orang
CORP_MERCHANTS = [
    (r"midi\s*utama", "Alfamidi"), (r"sumber\s*alfaria", "Alfamart"), (r"indomarco", "Indomaret"),
    (r"lion\s*super\s*indo", "Superindo"), (r"matahari\s*putra\s*prima", "Hypermart"),
    (r"matahari\s*department", "Matahari"), (r"fast\s*food\s*indonesia", "KFC"),
    (r"rekso\s*nasional", "McDonald's"), (r"sari\s*coffee", "Starbucks"), (r"eka\s*bogainti", "HokBen"),
    (r"aeon\s*indonesia", "AEON"), (r"trans\s*retail", "Transmart"), (r"hero\s*supermarket", "Hero"),
    (r"sarimelati", "Pizza Hut"), (r"kopi\s*kenangan", "Kopi Kenangan"), (r"pertamina", "Pertamina"),
    (r"shell\s*indonesia", "Shell"), (r"aneka\s*petroindo|bp\s*akr", "BP AKR"), (r"lotte\s*shopping", "Lotte Mart"),
    (r"ace\s*hardware\s*indonesia", "Ace Hardware"), (r"home\s*center\s*indonesia", "Informa"),
    (r"eksekutif\s*menswear", "Executive"), (r"mitra\s*adiperkasa", ""), (r"global\s*digital\s*niaga", "Blibli"),
]

TOTAL_KEYS = [
    # (pola, bobot) – semakin besar semakin diprioritaskan
    (r"grand\s*total", 100),
    (r"total\s*(?:paid|payment)|amount\s*paid|total\s*yang\s*dibayar|total\s*dibayar", 99),
    (r"total\s*\(?\s*(?:incl|including|termasuk|sudah\s*termasuk)", 98),
    (r"total\s*(?:yang\s*)?(?:harus\s*)?(?:di)?bayar(?:kan)?", 98),
    (r"total\s*pembayaran", 97),
    (r"total\s*tagihan", 96),
    (r"(?:amount|balance)\s*due", 96),
    (r"jumlah\s*(?:yang\s*)?(?:di)?transfer", 95),
    (r"nominal\s*(?:transfer|transaksi|pembayaran)?", 94),
    (r"total\s*transaksi", 93),
    (r"total\s*belanja(?:an)?", 92),
    (r"total\s*(?:harga|amount|price)", 90),
    (r"jumlah\s*(?:pembayaran|bayar|tagihan)", 90),
    (r"total\s*(?:rp|idr)?", 85),
    (r"\bjumlah\b", 70),
    (r"\bamount\b", 70),
    (r"\bbayar\b", 60),
    (r"\btagihan\b", 60),
    (r"\bsub\s*-?\s*total\b", 40),
]
# baris yang TIDAK boleh dianggap total
EXCLUDE_KEYS = re.compile(
    r"tunai|cash|kembali|kembalian|change|diskon|discount|hemat|potongan|ppn|pajak|tax|service|"
    r"point|poin|saldo|balance(?!\s*due)|dpp|voucher|tip|biaya\s*admin|admin\s*fee|fee|total\s*item|"
    r"total\s*qty|jml\s*item|qty|kuantitas|no\.?\s*rek|rekening|npwp|telp|phone|hp\b|kartu|card|debit\s*bca|"
    r"limit|sisa|kurs",
    re.I,
)
MONEY_RE = re.compile(
    r"(?:(?:rp|idr)\s*\.?\s*)?(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d{4,9}(?:[.,]\d{2})?)(?![\d.,]*\d{4,})",
    re.I,
)

TRANSFER_HINTS = re.compile(
    r"transfer\s*berhasil|bukti\s*transfer|transaksi\s*berhasil|berhasil\s*(?:di)?kirim|m-?transfer|"
    r"rekening\s*tujuan|bank\s*tujuan|nama\s*penerima|penerima|beneficiary|bi-?fast|realtime online|"
    r"rtol|skn|rtgs|kirim\s*uang|transfer\s*ke|to\s*account|pembayaran\s*berhasil|payment\s*success|qris",
    re.I,
)
INCOMING_HINTS = re.compile(
    r"dana\s*masuk|uang\s*masuk|kamu\s*(?:telah\s*)?menerima|anda\s*(?:telah\s*)?menerima|diterima\s*dari|"
    r"terima\s*(?:uang|dana)|incoming|received\s*from|kredit\s*masuk|transfer\s*masuk|top\s*up\s*berhasil|"
    # mutasi bank: penanda CR = uang masuk (BCA: "TRSF E-BANKING CR", "SWITCHING CR", "500.000,00 CR")
    r"\b(?:e-?banking|switching|bi-?fast|otomatis|trf|trsf|transfer|setor(?:an)?|kliring|rtgs|skn|bunga)\s+cr\b|"
    r"\bcr\s+(?:trf|transfer|bi-?fast|switching)\b|\d[\d.,]*\s*cr\b|"
    r"^\s*kredit\b|mutasi\s*kredit|dana\s*diterima|uang\s*diterima|(?:has\s+been\s+)?credited|setoran\s*tunai",
    re.I | re.M,
)
# penanda DB = uang keluar (mengalahkan kata "masuk"/"diterima" lain di layar mutasi)
OUTGOING_MARK = re.compile(r"\d[\d.,]*\s*db\b|\b(?:e-?banking|switching|bi-?fast|trsf|trf)\s+db\b", re.I)
INVOICE_HINTS = re.compile(r"invoice|faktur|tagihan|bill\s*to|jatuh\s*tempo|due\s*date|kwitansi|kuitansi", re.I)

SKIP_MERCHANT_LINE = re.compile(
    r"^\W*$|jl\.?|jalan|telp|tel\.|phone|npwp|kasir|cashier|no\.?\s*\d|struk|receipt|www\.|http|@|"
    r"tanggal|date|jam|time|\d{2}[/:-]\d{2}|kota|kab\.?|kec\.?|rt\s*\d|blok|ruko|selamat|welcome|"
    r"transfer|berhasil|bukti|invoice|faktur|kwitansi|terima kasih|transaction|order\s*id|^hi\b|halo|"
    r"\b(?:senin|selasa|rabu|kamis|jumat|sabtu|minggu|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.I,
)


@dataclass
class ReceiptData:
    doc_type: str = "receipt"           # receipt | invoice | transfer
    direction: str = "expense"          # expense | income
    amount: float | None = None
    amount_line: str = ""
    date: date | None = None
    merchant: str = ""
    bank: str = ""
    recipient: str = ""
    sender: str = ""
    ref_no: str = ""
    fee: float = 0.0
    memo: str = ""
    pay_method: str = ""                # cash | noncash | "" (struk belanja)
    items: list[tuple[str, float]] = field(default_factory=list)
    confidence: float = 0.0
    notes: list[str] = field(default_factory=list)
    alternatives: list[float] = field(default_factory=list)   # angka total lain yang juga terbaca (perlu dipilih)

    @property
    def title(self) -> str:
        if self.doc_type == "transfer":
            who = self.recipient if self.direction == "expense" else self.sender
            arah = "ke" if self.direction == "expense" else "dari"
            base = f"Transfer {arah} {who}".strip() if who else "Transfer"
            return f"{base} ({self.bank})" if self.bank else base
        return self.merchant or ("Invoice" if self.doc_type == "invoice" else "Belanja")


# ------------------------------------------------------------------ helpers
def _fix_ocr_digits(s: str) -> str:
    """Perbaiki salah baca umum OCR di dalam konteks angka (O->0, l->1, S->5, B->8)."""
    def fix(m):
        return m.group(0).translate(str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1",
                                                   "S": "5", "B": "8", "Z": "2"}))
    return re.sub(r"(?<=[\d.,])[OoDlI|SBZ](?=[\d.,])|(?<=rp)[OoDlI|SBZ]|(?<=Rp )[OoDlI|SBZ]", fix, s)


def _money_values(line: str) -> list[float]:
    vals = []
    line = _fix_ocr_digits(line)
    for m in MONEY_RE.finditer(line):
        raw = m.group(1)
        v = parse_number(raw)
        if v is None:
            continue
        # angka 4-9 digit tanpa pemisah & tanpa Rp kemungkinan nomor (rekening, telp, kode)
        if re.fullmatch(r"\d{4,}", raw) and not re.search(r"rp|idr", m.group(0), re.I):
            if len(raw) > 7 or raw.startswith("0") or (2000 <= v <= 2100):
                continue
        if 100 <= v <= 5_000_000_000:
            vals.append(v)
    return vals


def _clean_lines(text: str) -> list[str]:
    lines = []
    for ln in text.splitlines():
        ln = re.sub(r"[ \t]+", " ", ln).strip()
        ln = re.sub(r"^[|!¦‘’“”\"'_~]+|[|!¦‘’“”\"'_~]+$", "", ln).strip()
        ln = re.sub(r"(?<=[A-Za-z])[“”\"’']+(?=\s*:)", "", ln)          # 'JUAL”:' -> 'JUAL:'
        ln = re.sub(r"(\d)([.,]) (\d{3})\b", r"\1\2\3", ln)  # '19. 900' -> '19.900'
        if ln:
            lines.append(ln)
    return lines


# ------------------------------------------------------------------ extractors
# baris kontak/identitas toko: angkanya nomor telepon, NPWP, kode pos — bukan nominal
CONTACT_LINE = re.compile(
    r"kritik|saran|telp|tlp|\btel\b|phone|wa\s*/\s*sms|whats\s*app|\bwa\s*[:.]|\bsms\b|hotline|call\s*cent|"
    r"customer\s*(?:care|service)|layanan\s*(?:konsumen|pelanggan)|pengaduan|npwp|\bfax\b|e-?mail|@|www\.|"
    r"\.co\.id|\.com\b|kode\s*pos|\bjl\.?\s|\bjalan\b|\brt\.?\s*\d|\brw\.?\s*\d|kav\.|alfacare|halo\s*\w+care",
    re.I)


def find_total(lines: list[str]) -> tuple[float | None, str, float]:
    """Return (nilai, baris, skor_keyakinan)."""
    candidates: list[tuple[float, float, str]] = []  # (skor, nilai, baris)
    n = len(lines)
    for i, ln in enumerate(lines):
        low = ln.lower()
        for pat, weight in TOTAL_KEYS:
            m = re.search(pat, low)
            if not m:
                continue
            # baris pengecualian (tunai, kembalian, ppn…) — kecuali pola kuat seperti grand total
            before = low[: m.start()]
            if EXCLUDE_KEYS.search(before + low[m.start(): m.end()]) and weight < 95:
                break
            if EXCLUDE_KEYS.search(low) and weight < 90 and not re.search(r"total", low):
                break
            # "Total handling fee", "Total diskon", "Total PPN" bukan total belanja
            if weight < 95 and re.search(r"total\b.*\b(?:fee|biaya|ongkir|diskon|discount|potongan|ppn|pajak|tax|hemat|"
                                         r"item|qty|berat|weight)", low) \
                    and not re.search(r"incl|termasuk|including", low):
                break
            vals = _money_values(ln[m.end():]) or _money_values(ln)
            if not vals and i + 1 < n and not EXCLUDE_KEYS.search(lines[i + 1]):
                vals = _money_values(lines[i + 1])
            if vals:
                # posisi lebih bawah sedikit lebih dipercaya untuk struk
                pos_bonus = (i / max(1, n)) * 5
                candidates.append((weight + pos_bonus, vals[-1], ln))
            break
    if candidates:
        candidates.sort(key=lambda c: c[0], reverse=True)
        top = candidates[0]
        conf = 0.9 if top[0] >= 85 else 0.7 if top[0] >= 60 else 0.5
        return top[1], top[2], conf

    # fallback: angka berformat rupiah terbesar, tapi abaikan baris tunai/kembalian/saldo
    best = None
    for ln in lines:
        if EXCLUDE_KEYS.search(ln) or CONTACT_LINE.search(ln):
            continue
        # deretan angka polos >= 6 digit (tanpa titik/koma, tanpa Rp) = nomor, bukan nominal
        clean = re.sub(r"(?<![\d.,])\d{6,}(?![\d.,])", " ", ln) if not re.search(r"rp|idr", ln, re.I) else ln
        for v in _money_values(clean):
            has_rp = bool(re.search(r"rp|idr", ln, re.I))
            score = v * (1.5 if has_rp else 1)
            if best is None or score > best[0]:
                best = (score, v, ln)
    if best:
        headline = re.fullmatch(r"\s*(?:rp|idr)\s*\.?\s*[\d.,]+\s*", best[2], re.I)
        return best[1], best[2], (0.8 if headline else 0.4)
    return None, "", 0.0


DATE_PATTERNS = [
    # 08/12/2026, 8-12-26, 08.12.2026
    (re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b"), "dmy"),
    # 2026-12-08
    (re.compile(r"\b(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})\b"), "ymd"),
    # 08 Des 2026 / 8 Desember 2026 / 08-Dec-2026
    (re.compile(r"\b(\d{1,2})[\s-]+([a-zA-Z]{3,9})\.?[\s-]+(\d{2,4})\b"), "dMy"),
    # Dec 08, 2026
    (re.compile(r"\b([a-zA-Z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\b"), "Mdy"),
]


def find_date(text: str) -> date | None:
    t = today()
    found: list[date] = []
    for rx, kind in DATE_PATTERNS:
        for m in rx.finditer(text):
            if re.search(r"(?:\bv|ver|versi|version)\s*\.?\s*$", text[max(0, m.start() - 8):m.start()], re.I):
                continue   # "V.2026.7.1" = versi aplikasi kasir, bukan tanggal
            try:
                a, b, c = m.groups()
                if kind == "dmy":
                    d, mo, y = int(a), int(b), int(c)
                    if mo > 12 and d <= 12:  # format AS mm/dd/yyyy
                        d, mo = mo, d
                elif kind == "ymd":
                    y, mo, d = int(a), int(b), int(c)
                elif kind == "dMy":
                    mo = BULAN.get(b.lower()[:9]) or BULAN.get(b.lower()[:3])
                    if not mo:
                        continue
                    d, y = int(a), int(c)
                else:
                    mo = BULAN.get(a.lower()) or BULAN.get(a.lower()[:3])
                    if not mo:
                        continue
                    d, y = int(b), int(c)
                if y < 100:
                    y += 2000
                dt = date(y, mo, d)
            except (ValueError, TypeError):
                continue
            # tanggal wajar: tidak lebih dari 2 hari ke depan & tidak lebih dari 3 tahun lalu
            if t - timedelta(days=3 * 365) <= dt <= t + timedelta(days=2):
                found.append(dt)
    return found[0] if found else None


EWALLETS = {"DANA", "OVO", "GoPay", "ShopeePay", "LinkAja"}

# Nama aplikasi/brand yang biasanya muncul di header bukti -> bank SUMBER yang paling pasti
APP_HINTS = [
    ("BCA", r"m-?bca|mybca|klikbca|bca mobile"),
    ("Mandiri", r"livin|mandiri online"),
    ("BRI", r"brimo"),
    ("BNI", r"wondr|bni mobile"),
    ("BSI", r"bsi mobile|byond"),
    ("CIMB Niaga", r"octo ?mobile|octo clicks"),
    ("Jago", r"\bjago\b"),
    ("SeaBank", r"sea ?bank"),
    ("blu", r"blu by bca|\bblu\b"),
    ("Jenius", r"jenius"),
    ("OVO", r"\bovo\b"),
    ("GoPay", r"go-?pay"),
    ("ShopeePay", r"shopee ?pay"),
    ("LinkAja", r"link ?aja"),
]
# baris yang menyebut bank TUJUAN / penerima (bukan dompet kita)
DEST_LINE = re.compile(r"tujuan|penerima|ke rekening|kepada|beneficiary|to account|destination|bank penerima", re.I)
# "DANA" (e-wallet) ditulis kapital; bedakan dari kata "dana" biasa (sumber dana, dana masuk, transfer dana)
DANA_RX = re.compile(r"(?<!SUMBER )(?<!TRANSFER )(?<!Sumber )\bDANA\b(?! MASUK| KELUAR| masuk| keluar| DARURAT)")


def _bank_in(text: str) -> list[tuple[int, str]]:
    low = text.lower()
    hits = []
    for name, pat in BANKS.items():
        if name == "DANA":
            m = DANA_RX.search(text)
        else:
            m = re.search(pat, low)
        if m:
            hits.append((m.start(), name))
    return sorted(hits)


def find_bank(text: str) -> str:
    """Tebak bank/e-wallet SUMBER bukti (aplikasi yang dipakai), bukan bank tujuan."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    # 1) nama aplikasi di bagian atas bukti
    for ln in lines[:10]:
        low = ln.lower()
        for name, pat in APP_HINTS:
            if re.search(pat, low):
                return name
        if DANA_RX.search(ln) and len(ln.strip()) <= 20:  # header "DANA"
            return "DANA"
    # 2) sebutan bank di baris yang bukan baris tujuan/penerima (dan bukan baris sesudah label tujuan)
    prev_dest = False
    for ln in lines:
        is_dest = bool(DEST_LINE.search(ln))
        if not is_dest and not prev_dest:
            hits = _bank_in(ln)
            if hits:
                return hits[0][1]
        prev_dest = is_dest and not _money_values(ln) and len(ln.split(":")[-1].strip()) < 3
    # 3) apa pun yang disebut paling awal
    hits = _bank_in(text)
    return hits[0][1] if hits else ""


NONCASH_RX = re.compile(r"qris|debit|kartu|card|edc|flazz|e-?money|brizzi|tapcash|transfer|virtual account|\bva\b|"
                        r"go-?pay|\bovo\b|\bdana\b|shopee ?pay|link ?aja|non ?tunai|cashless", re.I)


_EWALLET_NAMES = {"ovo": "OVO", "gopay": "GoPay", "dana": "DANA", "shopeepay": "ShopeePay", "linkaja": "LinkAja",
                  "grabpay": "OVO"}
WALLET_BALANCE_RX = re.compile(r"\b(ovo|go-?pay|dana|shopee\s*pay|link\s*aja)\s*(?:cash|saldo|balance|wallet)\b", re.I)
# sebagian dibayar dengan poin/koin (bukan uang): "OVO Points : Rp 136", "Koin Shopee -Rp2.000"
POINTS_RX = re.compile(r"\b(?:points?|poin|coins?|koin)\b[^\n]{0,15}?rp\.?\s*-?\s*[\d.,]+", re.I)


def points_used(lines: list[str]) -> float:
    total = 0.0
    for ln in lines:
        if POINTS_RX.search(ln) and not re.search(r"dapat|earned|kumpul|bonus|cashback|reward", ln, re.I):
            m = re.search(r"rp\.?\s*-?\s*([\d.,]+)", ln[POINTS_RX.search(ln).start():], re.I)
            v = parse_number(m.group(1)) if m else None
            if v and 0 < v < 1_000_000:
                total += v
    return total


def find_payment(lines: list[str]) -> tuple[str, str]:
    """Cara bayar di struk belanja: ('cash'|'noncash'|'', nama bank/e-wallet)."""
    for ln in lines:
        m = WALLET_BALANCE_RX.search(ln)
        if m and _money_values(ln):
            return "noncash", _EWALLET_NAMES[m.group(1).lower().replace("-", "").replace(" ", "")]
    for ln in lines:
        if re.search(r"\b(tunai|cash)\b", ln, re.I) and not re.search(r"non ?tunai|cashless|cashback", ln, re.I) \
                and _money_values(ln):
            return "cash", ""
    for ln in lines:
        if NONCASH_RX.search(ln) and not re.search(r"cashback|promo", ln, re.I):
            hits = _bank_in(ln)
            bank = hits[0][1] if hits else ""
            if not bank and re.search(r"\bdana\b", ln, re.I):
                bank = "DANA"
            return "noncash", bank
    return "", ""


def _letters(s: str) -> str:
    return re.sub(r"[^a-z0-9&]+", " ", s.lower()).strip()


def _fuzzy_known(line: str) -> str:
    """Cocokkan nama toko terkenal walau OCR salah 1-2 huruf ("ALFANIDI" -> Alfamidi)."""
    from difflib import SequenceMatcher

    words = _letters(line).split()
    best, best_r = "", 0.0
    for name in KNOWN_MERCHANTS:
        target = _letters(name)
        if len(target.replace(" ", "")) < 5:
            continue                      # nama pendek (KFC, BP, Hero) harus persis
        n = len(target.split())
        for i in range(0, max(1, len(words) - n + 1)):
            chunk = " ".join(words[i:i + n])
            if abs(len(chunk) - len(target)) > 2:
                continue
            r = SequenceMatcher(None, chunk, target).ratio()
            # setiap kata juga harus mirip ("kopi pak" bukan "kopi nako")
            if r < 0.84 or any(SequenceMatcher(None, a, b).ratio() < 0.75
                               for a, b in zip(chunk.split(), target.split())):
                continue
            if r > best_r:
                best, best_r = name, r
    return best


def _known_in(text_low: str) -> str:
    for name in KNOWN_MERCHANTS:
        if re.search(rf"(?<![a-z]){re.escape(name.lower())}(?![a-z])", text_low):
            return name
    return ""


HEADER_JUNK = re.compile(
    r"selamat|welcome|terima\s*kasih|thank|bill\b|order\b|meja|table|nota|bon\b|tax\s*invoice|pos\b|"
    r"member|cabang|branch|outlet|store\s*\d|shift|no\.|^\s*\d|copy|reprint|duplicate|customer|pelanggan|"
    r"dine\s*in|take\s*away|pesanan|antrian|queue|guest|tamu|pax\b|kode|code|struk|receipt", re.I)


def find_merchant(lines: list[str], text: str) -> str:
    low = text.lower()
    head = lines[:8]
    # 1. nama toko terkenal di bagian atas struk (persis, lalu toleran salah eja)
    hit = _known_in("\n".join(head).lower())
    if hit:
        return hit
    for ln in head:
        hit = _fuzzy_known(ln)
        if hit:
            return hit
    # 2. nama PT pemilik jaringan (biasanya di kaki struk)
    for rx, name in CORP_MERCHANTS:
        if name and re.search(rx, low):
            return name
    # 3. nama terkenal di bagian mana pun
    hit = _known_in(low)
    if hit:
        return hit
    # 4. baris pertama yang tampak seperti nama (huruf dominan, pendek, bukan alamat/salam/nomor)
    for ln in head:
        clean = re.sub(r"[^A-Za-z0-9&.'\- ]", " ", ln).strip()
        letters = sum(ch.isalpha() for ch in clean)
        if letters < 3 or letters / max(1, len(clean)) < 0.6 or len(clean.split()) > 6:
            continue
        if SKIP_MERCHANT_LINE.search(ln) or HEADER_JUNK.search(ln):
            continue
        if not re.search(r"[aeiouAEIOU]", clean) or max((len(w) for w in clean.split()), default=0) < 3:
            continue                      # sampah OCR seperti "Ca Ga", "Pt Ty"
        return re.sub(r"\s+", " ", clean).title()[:40]
    return ""


def header_signature(text: str) -> str:
    """Sidik jari kepala struk (nama/alamat toko), untuk mengingat nama toko yang pernah dikoreksi pengguna."""
    out = []
    for ln in _clean_lines(text)[:10]:
        if re.search(r"\d{2}[/:-]\d{2}|kasir|cashier|tanggal|date|jam|time|no\.|bon\b|struk|receipt", ln, re.I):
            continue
        t = re.sub(r"[^a-z]+", "", ln.lower())
        if len(t) >= 4:
            out.append(t)
        if len(out) == 3:
            break
    return "|".join(out)[:120]


def _value_after(label_rx: str, lines: list[str]) -> str:
    for i, ln in enumerate(lines):
        m = re.search(label_rx + r"\s*[:\-]?\s*(.*)$", ln, re.I)
        if m:
            val = m.group(1).strip(" :-")
            if not val and i + 1 < len(lines):
                val = lines[i + 1].strip()
            if val:
                return val
    return ""


def _tidy_name(s: str) -> str:
    s = re.sub(r"\b\d[\d\s*xX.-]{5,}\b", "", s)      # buang nomor rekening
    s = re.sub(r"\b(rp|idr)\b.*$", "", s, flags=re.I)
    s = re.sub(r"\b(bank|bca|bri|bni|mandiri|via|saldo)\b.*$", "", s, flags=re.I)
    s = re.sub(r"[^A-Za-z .'-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .-")
    return s.title()[:40] if len(s) >= 3 else ""


def _first_name_after(patterns: list[str], lines: list[str]) -> str:
    for pat in patterns:
        v = _tidy_name(_value_after(pat, lines))
        if v:
            return v
    return ""


def find_party(lines: list[str], incoming: bool) -> tuple[str, str]:
    """Return (penerima, pengirim)."""
    recipient = _first_name_after([
        r"nama\s*penerima", r"beneficiary\s*name", r"nama\s*tujuan", r"\bpenerima\b", r"\bkepada\b",
        r"dikirim\s*ke", r"transfer\s*ke", r"to\s*account", r"rekening\s*tujuan", r"payment\s*to", r"^ke\b",
    ], lines)
    sender = _first_name_after([
        r"nama\s*pengirim", r"\bpengirim\b", r"diterima\s*dari", r"received\s*from", r"\bdari\b",
        r"\bfrom\b", r"\bsender\b",
    ], lines)
    return recipient, sender


def find_memo(lines: list[str]) -> str:
    v = _value_after(r"(?:berita|catatan|keterangan|deskripsi|remark|note|pesan)", lines)
    return re.sub(r"\s+", " ", v).strip()[:60]


def find_ref(lines: list[str]) -> str:
    v = _value_after(
        r"(?:no\.?\s*ref(?:erensi)?|nomor\s*referensi|reference(?:\s*no)?|ref\s*no|no\.?\s*transaksi|"
        r"id\s*transaksi|transaction\s*id|no\.?\s*invoice|invoice\s*(?:no|number|#)|nomor\s*invoice|"
        r"no\.?\s*faktur|trx\s*id|kode\s*transaksi)",
        lines,
    )
    m = re.search(r"[A-Za-z0-9/-]{6,}", v)
    return m.group(0) if m else ""


def find_fee(lines: list[str]) -> float:
    for ln in lines:
        if re.search(r"biaya\s*(admin|transfer|layanan)|admin\s*fee|transfer\s*fee|biaya\s*transaksi", ln, re.I):
            vals = [v for v in _money_values(ln) if v < 50_000]
            if vals:
                return vals[-1]
            m = re.search(r"(?:rp|idr)\s*\.?\s*(\d{1,2}[.,]?\d{3})", ln, re.I)
            if m:
                return parse_number(m.group(1)) or 0.0
    return 0.0


ADDRESS_RX = re.compile(r"\bindonesia\b|jakarta|jawa\s|kota\s|kab\.|kec\.|\bjl\.|jalan\s|\bblok\b|\bruko\b|\brt\s*\d|"
                        r"\brw\s*\d|kelurahan|kecamatan|provinsi", re.I)


def find_items(lines: list[str], total: float | None) -> list[tuple[str, float]]:
    items = []
    for ln in lines:
        if EXCLUDE_KEYS.search(ln) or re.search(r"total|jumlah|bayar|tanggal|date|harga\s*jual|subtotal|grand", ln, re.I):
            continue
        if ADDRESS_RX.search(ln):
            continue
        m = re.match(r"^(.*?[A-Za-z]{3,}.*?)\s+(?:\d+\s*[xX@]\s*[\d.,]+\s+)?((?:rp\.?\s*)?[\d.,]{3,})\s*$", ln, re.I)
        if not m:
            continue
        # angka polos 5 digit di akhir baris tanpa "Rp" biasanya kode pos / kode barang
        if re.fullmatch(r"\d{5}", m.group(2).strip()):
            continue
        vals = _money_values(m.group(2))
        if not vals:
            continue
        v = vals[-1]
        if total and v > total and not re.search(r"diskon|discount|potongan|promo|voucher", "\n".join(lines), re.I):
            continue
        name = re.sub(r"\s*@\s*(?:rp\.?\s*)?[\d.,]+\s*$", "", m.group(1), flags=re.I)   # "@Rp50.900"
        # kolom "QTY HARGA" di struk supermarket: "PEPSODENT PASTA/G 1 14,290" -> nama + jumlah
        col = re.search(r"\s+(\d{1,3})\s+(?:rp\.?\s*)?\d{1,3}(?:[.,]\d{3})+\s*$", name, re.I)
        col_qty = None
        if col:
            col_qty = int(col.group(1))
            name = name[:col.start()]
        name = re.sub(r"\s+\d+\s*$", "", name).strip(" .:-")
        name = re.sub(r"\s+\w?\s*[xX@]\s*[\d.,]+$", "", name)
        qty = re.match(r"^(\d{1,3})\s*[xX]?\s+(?=\S*[A-Za-z])", name)                     # "2 Ricebox" / "2x Ricebox"
        if qty:
            name = f"{name[qty.end():].strip()} ×{qty.group(1)}" if qty.group(1) != "1" else name[qty.end():].strip()
        name = re.sub(r"^\[[^\]]{1,6}\]\s*", "", name)                                      # "[GM] Ricebox"
        if col_qty and col_qty > 1 and "×" not in name:
            name = f"{name} ×{col_qty}"
        if 2 < len(name) <= 48:
            items.append((name[:40].title() if name.isupper() else name[:40], v))
    return items[:25]


def _line_value(lines: list[str], rx: str, exclude: str | None = None) -> float | None:
    for ln in lines:
        if re.search(rx, ln, re.I) and not (exclude and re.search(exclude, ln, re.I)):
            vals = _money_values(ln)
            if vals:
                return vals[-1]
    return None


# nomor kartu yang disamarkan: "1234-56**-****-7890", "1234 56** **** 7890", "123456******7890"
CARD_RX = re.compile(r"\b\d{4}[-\s]?[\d*xX]{2,4}[-\s]?[*xX]{4}[-\s]?\d{4}\b|\b\d{4,6}[*xX]{4,}\d{4}\b")
PAYMENT_LINE_RX = re.compile(r"pembayaran|payment|bayar\b|debit|kredit|credit\s*card|qris|edc", re.I)


def _payment_line_value(lines: list[str]) -> float | None:
    """Baris cara bayar di struk ("Pembayaran-BCA (DEBIT) :"); nominalnya sering ada di baris berikutnya,
    bersama nomor kartu yang disamarkan ("1234-56**-****-7890 151,190")."""
    for i, ln in enumerate(lines):
        if not PAYMENT_LINE_RX.search(ln) or re.search(r"total|kembali|change|tunai|cash", ln, re.I):
            continue
        vals = _money_values(CARD_RX.sub(" ", ln))
        if vals:
            return vals[-1]
        if i + 1 < len(lines) and not re.search(r"total|kembali|change|tunai|cash", lines[i + 1], re.I):
            nxt = CARD_RX.sub(" ", lines[i + 1])
            vals = _money_values(nxt)
            if vals:
                return vals[-1]
    return None


def _close(a: float, b: float) -> bool:
    """Dua angka total yang 'mirip' (salah baca OCR satu-dua digit), bukan angka lain sama sekali."""
    return a > 0 and b > 0 and 0.7 <= a / b <= 1.43


def _mutation_sender(lines: list[str]) -> str:
    """Pengirim di layar mutasi bank: "TRANSFER DR 014 BUDI SANTOSO" atau baris nama setelah "500.000,00 CR"."""
    for ln in lines:
        m = re.search(r"\b(?:dari|dr)\.?\s+(?:\d{3}\s+)?([A-Za-z][A-Za-z .']{2,40})$", ln, re.I)
        if m and not re.search(r"\bbank\b|rekening|mandiri|bca|bri|bni", m.group(1), re.I):
            return m.group(1).strip().title()
    for i, ln in enumerate(lines[:-1]):
        if re.search(r"\d[\d.,]*\s*cr\b", ln, re.I):
            nxt = lines[i + 1].strip()
            if re.fullmatch(r"[A-Z][A-Z .']{2,40}", nxt) and 1 <= len(nxt.split()) <= 5:
                return nxt.title()
    return ""


def cross_check(lines: list[str], total: float, items: list[tuple[str, float]]):
    """Validasi nominal dengan sumber lain di struk yang sama.

    Return (nominal_final, delta_keyakinan, catatan)."""
    sources: dict[str, float] = {}
    cash = _line_value(lines, r"\b(tunai|cash|uang\s*diterima)\b", r"total")
    change = _line_value(lines, r"kembali|kembalian|change")
    if cash and change is not None and cash > change:
        sources["tunai − kembalian"] = round(cash - change, 2)
    paid = _line_value(lines, r"paid\s*with|dibayar\s*(?:dengan|pakai|via)|bayar\s*(?:pakai|dengan|via)|"
                              r"metode\s*pembayaran|payment\s*method")
    if not paid:
        paid = _payment_line_value(lines)
    if paid:
        sources["baris pembayaran"] = paid
    # ada diskon / ongkir / biaya layanan -> subtotal & jumlah item memang berbeda dari total yang dibayar
    adjusted = any(re.search(r"diskon|discount|potongan|promo|voucher|hemat|cashback|ongkir|ongkos\s*kirim|delivery|"
                             r"handling|biaya\s*(?:layanan|pengiriman|penanganan|kemasan|lain)|service\s*fee|other\s*fee|"
                             r"packaging|asuransi", ln, re.I) and _money_values(ln) for ln in lines)
    if not adjusted:
        sub = _line_value(lines, r"harga\s*jual|sub\s*-?\s*total|total\s*belanja", r"grand")
        if sub:
            sources["subtotal/harga jual"] = sub
        if len(items) >= 2:
            sources["jumlah item"] = round(sum(v for _, v in items), 2)
    if not sources:
        return total, 0.0, None

    def same(a, b):
        return abs(a - b) <= 1.0

    # voting: tiap sumber 1 suara, baris TOTAL 1,5 suara (seri -> TOTAL menang)
    votes: list[tuple[float, float, list[str]]] = [(total, 1.5, ["total"])]
    for k, v in sources.items():
        for i, (val, w, names) in enumerate(votes):
            if same(val, v):
                votes[i] = (val, w + 1, names + [k])
                break
        else:
            votes.append((v, 1.0, [k]))
    best = max(votes, key=lambda x: x[1])
    # angka total dari baris lain (bukan jumlah item) yang tidak sepakat -> perlu dipilih pengguna
    strong = {"total", "baris pembayaran", "subtotal/harga jual", "tunai − kembalian"}
    alts = [val for val, _w, names in votes
            if not same(val, best[0]) and set(names) & strong and _close(val, best[0])]
    if alts:
        r_alts = [round(a, 2) for a in alts]
        return best[0], -0.4, ("⚠️ Angka total terbaca berbeda: " +
                               " vs ".join(rupiah_plain(v) for v in [best[0]] + r_alts) +
                               ". Pilih yang sesuai struk.", r_alts)
    if same(best[0], total):
        agree = [n for n in best[2] if n != "total"]
        if agree:
            return total, 0.1, f"Total cocok dengan {', '.join(agree)} ✔"
    else:
        return best[0], 0.0, (f"Nominal dikoreksi {rupiah_plain(total)} → {rupiah_plain(best[0])} "
                              f"(cocok dengan {' & '.join(best[2])})")
    if "tunai − kembalian" in sources:
        return total, -0.35, (f"⚠️ Total {rupiah_plain(total)} tidak cocok dengan tunai − kembalian "
                              f"({rupiah_plain(sources['tunai − kembalian'])}). Mohon cek nominal.")
    return total, 0.0, None


def rupiah_plain(v: float) -> str:
    return "Rp" + f"{v:,.0f}".replace(",", ".")


# ------------------------------------------------------------------ main
def parse_receipt(text: str) -> ReceiptData:
    lines = _clean_lines(text)
    full = "\n".join(lines)
    r = ReceiptData()

    is_transfer = bool(TRANSFER_HINTS.search(full))
    is_invoice = bool(INVOICE_HINTS.search(full))
    incoming = bool(INCOMING_HINTS.search(full))
    if incoming and OUTGOING_MARK.search(full) and not re.search(r"\d[\d.,]*\s*cr\b|\s(?:banking|switching|trsf|trf)\s+cr\b",
                                                                  full, re.I):
        incoming = False

    if (is_transfer or incoming) and not re.search(r"struk|kasir|cashier|qty|harga", full, re.I):
        r.doc_type = "transfer"
    elif is_invoice:
        r.doc_type = "invoice"
    r.direction = "income" if incoming else "expense"

    r.amount, r.amount_line, amt_conf = find_total(lines)
    r.date = find_date(full)
    if r.doc_type == "transfer":
        r.bank = find_bank(full)
        r.pay_method = "noncash"
    elif r.doc_type == "receipt":
        # di struk, nama bank biasanya hanya muncul pada cara bayar (DEBIT BCA, QRIS ...)
        r.pay_method, r.bank = find_payment(lines)
    else:  # invoice: bank yang tertulis biasanya rekening tujuan penjual, bukan milik kita
        r.pay_method = "noncash"
        for ln in lines:   # tapi "OVO Cash : Rp…" di e-receipt aplikasi = dompet yang kita pakai
            m = WALLET_BALANCE_RX.search(ln)
            if m and _money_values(ln):
                r.bank = _EWALLET_NAMES[m.group(1).lower().replace("-", "").replace(" ", "")]
                break
    r.ref_no = find_ref(lines)
    r.fee = find_fee(lines)

    if r.doc_type == "transfer":
        r.recipient, r.sender = find_party(lines, incoming)
        if incoming and not r.sender:
            r.sender = _mutation_sender(lines)
        r.memo = find_memo(lines)
        r.merchant = r.recipient if r.direction == "expense" else r.sender
    else:
        r.merchant = find_merchant(lines, full)
        r.items = find_items(lines, r.amount)

    # validasi silang nominal (tunai-kembalian, subtotal, jumlah item)
    if r.amount and r.doc_type != "transfer":
        res = cross_check(lines, r.amount, r.items)
        fixed, delta, note = res[0], res[1], res[2]
        if isinstance(note, tuple):
            note, r.alternatives = note
        if fixed != r.amount:
            r.amount = fixed
            r.items = find_items(lines, fixed)
            amt_conf = 0.9
        amt_conf = max(0.1, min(1.0, amt_conf + delta))
        if note:
            r.notes.append(note)

    # sebagian dibayar pakai poin/koin: yang keluar dari dompet hanya sisanya
    pts = points_used(lines) if r.amount else 0
    if 0 < pts < r.amount * 0.5:
        r.amount = round(r.amount - pts, 2)
        r.notes.append(f"Rp{pts:,.0f} dibayar dengan poin/koin".replace(",", ".") +
                       ", jadi yang tercatat keluar dari dompet hanya sisanya")

    score = amt_conf * 0.7 + (0.15 if r.date else 0) + (0.15 if (r.merchant or r.bank) else 0)
    r.confidence = round(score, 2)
    if not r.date:
        r.notes.append("Tanggal tidak terbaca, memakai tanggal hari ini")
    return r


# ------------------------------------------------------------------ voting antar hasil OCR
def parse_ocr(res) -> ReceiptData:
    """Parse hasil OCR. Bila OCR membaca dengan beberapa varian (foto kecil/buram), nominal & tanggal
    ditentukan lewat voting; angka total lain yang sering muncul menjadi pilihan (alternatives)."""
    base = parse_receipt(res.text)
    variants = [v for v in (getattr(res, "variants", None) or []) if v and v[0].strip()]
    low = getattr(res, "low_res", False)
    if low:
        w, h = getattr(res, "size", (0, 0))
        base.notes.append(f"Foto beresolusi rendah ({w}×{h} px). Untuk hasil terbaik, foto struk dari dekat "
                          "dan kirim sebagai foto biasa (bukan screenshot yang diperkecil).")
    if len(variants) < 4:
        return base
    parsed = [(parse_receipt(t), c) for t, c, _m in variants]
    votes: dict[float, float] = {}
    for r, c in parsed:
        if r.amount:
            a = round(r.amount, 2)
            votes[a] = votes.get(a, 0) + 1 + max(0.0, c) / 100
    if not votes:
        return base
    sub = _logic_votes(votes, [t for t, _c, _m in variants])
    winner = max(votes, key=lambda a: (votes[a], a == base.amount))
    total_w = sum(votes.values())
    result = base
    if base.amount is None or round(base.amount, 2) != winner:
        cands = [(r, c) for r, c in parsed if r.amount and round(r.amount, 2) == winner]
        result = max(cands, key=lambda rc: (len(rc[0].items), rc[1]))[0]
        result.notes = [n for n in result.notes if not n.startswith("Foto beresolusi")] + \
            [n for n in base.notes if n.startswith("Foto beresolusi")]
    # tanggal & merchant: ambil yang paling sering terbaca bila hasil terpilih tidak punya
    if not result.date:
        dates: dict = {}
        for r, _c in parsed:
            if r.date:
                dates[r.date] = dates.get(r.date, 0) + 1
        if dates:
            ref = today()
            result.date = max(dates, key=lambda d: (dates[d], -abs((ref - d).days)))
            result.notes = [n for n in result.notes if not n.startswith("Tanggal tidak terbaca")]
    if not result.merchant and result.doc_type != "transfer":
        ms: dict = {}
        for r, _c in parsed:
            if r.merchant:
                ms[r.merchant] = ms.get(r.merchant, 0) + 1
        if ms:
            result.merchant = max(ms, key=ms.get)
    alts = [a for a, wv in sorted(votes.items(), key=lambda kv: -kv[1])
            if a != winner and wv >= 0.3 * votes[winner] and _close(a, winner)][:2]
    for a in result.alternatives:
        if a != winner and a not in alts and _close(a, winner):
            alts.append(a)
    share = votes[winner] / total_w
    donation = winner - sub if sub else 0
    if 0 < donation < 1000 and any(re.search(r"sedekah|donasi|baznas|round\s*up|pembulatan|kemanusiaan", t, re.I)
                                   for t, _c, _m in variants):
        result.notes.append(f"Termasuk sedekah/donasi pembulatan {rupiah_plain(donation)} "
                            f"(belanja {rupiah_plain(sub)}).")
    result.notes = [n for n in result.notes if not n.startswith("⚠️ Angka total terbaca berbeda")]
    if alts:
        result.alternatives = alts[:3]
        result.notes.append("⚠️ Angka total terbaca berbeda: " +
                            " vs ".join(rupiah_plain(v) for v in [winner] + alts[:3]) + ". Pilih yang sesuai struk.")
        result.confidence = min(result.confidence, 0.5)
    else:
        result.alternatives = []
        if share >= 0.6:
            result.notes.append(f"Nominal dipastikan dari {len(parsed)} kali pembacaan ✔")
    if low:
        result.confidence = min(result.confidence, 0.75)
    return result


def _majority(values: list[float]) -> tuple[float | None, int]:
    cnt: dict[float, int] = {}
    for v in values:
        if v:
            cnt[v] = cnt.get(v, 0) + 1
    if not cnt:
        return None, 0
    v = max(cnt, key=cnt.get)
    return v, cnt[v]


def _logic_votes(votes: dict[float, float], texts: list[str]) -> float | None:
    """Bukti hitungan dari semua hasil baca: (1) total = tunai − kembalian; (2) total tidak mungkin di bawah
    jumlah harga barang ('Total Item'/subtotal) bila tidak ada diskon — struk Alfamidi/Indomaret sering
    membulatkan ke atas untuk donasi, jadi total sedikit di atas subtotal."""
    subs, cash, change = [], [], []
    discount = False
    for t in texts:
        lines = _clean_lines(t)
        subs.append(_line_value(lines, r"total\s*item|sub\s*-?\s*total|harga\s*jual"))
        cash.append(_line_value(lines, r"\btunai\b|\bcash\b", r"kembali|change"))
        change.append(_line_value(lines, r"kembali|change"))
        discount = discount or bool(re.search(r"diskon|discount|potongan|hemat|voucher|promo", t, re.I))
    sub, n_sub = _majority(subs)
    tun, _ = _majority(cash)
    kem, _ = _majority(change)
    if tun and kem and tun > kem and (tun - kem) in votes:
        votes[tun - kem] += 3
    if sub and n_sub >= 2 and not discount:
        for a in list(votes):
            if a < sub * 0.98:
                votes[a] *= 0.3                     # di bawah jumlah barang: mustahil tanpa diskon
            elif a <= sub * 1.15:
                votes[a] += 2                       # sama/sedikit di atas subtotal (PPN, donasi pembulatan)
    return sub if n_sub >= 2 else None

