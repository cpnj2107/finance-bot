"""Merapikan hasil transkripsi pesan suara supaya bisa dibaca parser teks biasa.

    "dua puluh lima ribu"            -> "25000"
    "satu setengah juta"             -> "1500000"
    "2 juta 500 ribu"                -> "2500000"
    "Makan siang 25 ribu, parkir 5 ribu dan bensin 50 ribu."
                                     -> ["Makan siang 25000", "parkir 5000", "bensin 50000"]
"""
from __future__ import annotations

import re

from .utils import parse_amount

UNITS = {
    "nol": 0, "kosong": 0, "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7,
    "delapan": 8, "sembilan": 9, "sepuluh": 10, "sebelas": 11, "seratus": 100,
}
SMALL_MULT = {"belas": 10, "puluh": 10, "ratus": 100}
BIG = {"ribu": 1_000, "rb": 1_000, "juta": 1_000_000, "jt": 1_000_000,
       "miliar": 1_000_000_000, "milyar": 1_000_000_000, "triliun": 1_000_000_000_000}
SE_BIG = {"seribu": 1_000, "sejuta": 1_000_000, "semiliar": 1_000_000_000, "semilyar": 1_000_000_000}
HALF = {"setengah", "stengah"}
DIGITS_RX = re.compile(r"^(?:rp\.?)?(\d{1,3}(?:\.\d{3})+|\d+(?:[.,]\d+)?)$", re.I)
TOKEN_RX = re.compile(r"[A-Za-z]+\.?|\d[\d.,]*\d|\d|[^\sA-Za-z\d]+|\s+")
FILLER_RX = re.compile(r"^\s*(?:(?:tolong|coba|mohon|ya|oke|ok|halo|hai|catat(?:kan)?|catet|dicatat|tadi|barusan|"
                       r"habis|abis|saya|aku|gue|gw)\b[\s,]*)+", re.I)
SPLIT_RX = re.compile(r"(\s*[.,;!?](?=\s|$)|\s+(?:dan|terus|trus|lalu|kemudian|habis itu|abis itu|sama|plus)\s+)", re.I)


def _digit_value(tok: str) -> float | None:
    m = DIGITS_RX.match(tok)
    if not m:
        return None
    s = m.group(1)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        return float(s.replace(".", ""))
    return float(s.replace(",", "."))


def _is_num_word(w: str) -> bool:
    w = w.lower().rstrip(".")
    return w in UNITS or w in SMALL_MULT or w in BIG or w in SE_BIG or w in HALF or w == "koma"


def _evaluate(words: list[str]) -> tuple[float, bool] | None:
    """Nilai satu rangkaian kata/angka. Return (nilai, ada_kata_bilangan_atau_satuan)."""
    total = 0.0
    cur = 0.0
    last = 0.0
    wordy = False
    i = 0
    while i < len(words):
        raw = words[i]
        w = raw.lower().rstrip(".")
        dv = _digit_value(raw)
        if dv is not None:
            cur += dv
            last = dv
        elif w in UNITS:
            cur += UNITS[w]
            last = UNITS[w]
            wordy = True
        elif w == "belas":
            cur += 10
            last = 0
            wordy = True
        elif w in ("puluh", "ratus"):
            mult = SMALL_MULT[w]
            base = last if last else 1
            cur = cur - last + base * mult
            last = 0
            wordy = True
        elif w in HALF:
            cur += 0.5
            wordy = True
        elif w == "koma":
            dec = ""
            while i + 1 < len(words) and words[i + 1].lower() in UNITS and UNITS[words[i + 1].lower()] < 10:
                i += 1
                dec += str(UNITS[words[i].lower()])
            if not dec:
                return None
            cur += float("0." + dec)
            wordy = True
        elif w in SE_BIG:
            total += SE_BIG[w]
            cur = last = 0
            wordy = True
        elif w in BIG:
            total += (cur if cur else 1) * BIG[w]
            cur = last = 0
            wordy = True
        else:
            return None
        i += 1
    val = total + cur
    if val != int(val):          # pecahan tanpa satuan ribu/juta: biarkan apa adanya
        return None
    return val, wordy


def _group_big(group: list[str]) -> int:
    w = group[-1].lower().rstrip(".")
    return BIG.get(w) or SE_BIG.get(w) or 0


def _split_run(run: list[str]) -> list[list[str]]:
    """Pisahkan rangkaian menjadi bilangan-bilangan: "25 ribu 30 ribu" -> dua bilangan,
    "2 juta 500 ribu" / "dua ribu lima ratus" -> satu bilangan."""
    groups: list[list[str]] = []
    cur: list[str] = []
    for t in run:
        cur.append(t)
        if _group_big(cur):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    numbers: list[list[str]] = []
    prev_big = 0
    for g in groups:
        big = _group_big(g)
        if numbers and prev_big:
            if big and big < prev_big:
                numbers[-1] += g
                prev_big = big
                continue
            if not big:
                words = [w.lower().rstrip(".") for w in g]
                res = _evaluate(g)
                spoken_tail = all(_digit_value(w) is None for w in words) and res and (
                    res[0] >= 100 or any(w in ("puluh", "belas") for w in words))
                if spoken_tail and res[0] < prev_big:
                    numbers[-1] += g
                    continue
        numbers.append(list(g))
        prev_big = big
    return numbers


def words_to_digits(text: str) -> str:
    """Ganti rangkaian bilangan (kata maupun angka+satuan) dengan angka biasa."""
    toks = TOKEN_RX.findall(text)
    out: list[str] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if _digit_value(t) is None and not _is_num_word(t):
            out.append(t)
            i += 1
            continue
        # kumpulkan rangkaian bilangan (dipisah spasi)
        j, run, last_idx = i, [], i
        while j < len(toks):
            tj = toks[j]
            if tj.isspace():
                j += 1
                continue
            if _digit_value(tj) is not None or _is_num_word(tj):
                # dua angka berturut-turut tanpa satuan di antaranya = dua bilangan berbeda
                if run and _digit_value(tj) is not None and _digit_value(run[-1]) is not None:
                    break
                run.append(tj)
                last_idx = j
                j += 1
                continue
            break
        first = run[0].lower().rstrip(".")
        if first in ("koma", "belas", "puluh", "ratus"):
            out.append(t)
            i += 1
            continue
        parts = []
        for num in _split_run(run):
            res = _evaluate(num)
            if res and res[1]:
                parts.append(str(int(res[0])))
            else:
                parts.append(" ".join(num))
        out.append(" ".join(parts))
        i = last_idx + 1
    return "".join(out)


def normalize(text: str) -> str:
    s = re.sub(r"\s+", " ", text or "").strip()
    s = words_to_digits(s)
    s = re.sub(r"\b(rupiah|perak)\b", " ", s, flags=re.I)
    s = re.sub(r"\s+([.,;!?])", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def _has_amount(s: str) -> bool:
    v, _ = parse_amount(s)
    return bool(v and v > 0)


def segments(text: str) -> list[str]:
    """Pecah ucapan menjadi satu baris per transaksi; potongan tanpa nominal digabung ke tetangganya
    (beserta kata sambungnya, mis. "makan dan minum 50 ribu" tetap utuh)."""
    s = normalize(text)
    parts = SPLIT_RX.split(s)          # [teks, pemisah, teks, pemisah, ...]
    pieces = [(parts[k], parts[k - 1] if k else "") for k in range(0, len(parts), 2)]
    out: list[str] = []
    buf = ""
    for txt, sep in pieces:
        txt = txt.strip(" ,.;")
        if not txt:
            continue
        joiner = f" {sep.strip()} " if buf and sep and sep.strip().isalpha() else " "
        if _has_amount(txt):
            out.append((buf + joiner + txt).strip() if buf else txt)
            buf = ""
        else:
            buf = (buf + joiner + txt).strip() if buf else txt
    if buf:
        if out:
            out[-1] = out[-1] + " " + buf
        else:
            out.append(buf)
    return [FILLER_RX.sub("", o).strip() or o for o in out]
