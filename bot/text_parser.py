"""Parser input manual dalam bahasa sehari-hari.

Contoh yang dipahami:
    makan siang 25rb
    kopi 18.000 @gopay kemarin #kantor
    +5jt gaji @bca
    gaji 7,5jt
    bensin 50k tgl 3/12
    tf 1jt bca ke dana          (transfer antar dompet)
    pindah 200rb dari bca > tunai
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .categorizer import categorize, guess_type
from .db import DB
from .utils import parse_amount, parse_date_text, today

TRANSFER_RE = re.compile(r"^\s*(tf|transfer|pindah|pindahkan|mutasi|topup|top up|isi)\b", re.I)


@dataclass
class ParsedTx:
    type: str
    amount: float
    note: str
    date: date
    category_id: int | None = None
    category_name: str = ""
    category_icon: str = ""
    confidence: float = 0.0
    account_id: int | None = None
    account_name: str = ""
    to_account_id: int | None = None
    to_account_name: str = ""
    tags: list[str] = field(default_factory=list)
    merchant: str = ""


def _clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" -+,.:;")
    return s


def parse_line(db: DB, user_id: int, line: str) -> ParsedTx | None:
    raw = line.strip()
    if not raw:
        return None

    amount, span = parse_amount(raw)
    if amount is None or amount <= 0:
        return None
    rest = raw[: span[0]] + " " + raw[span[1]:]

    tags = re.findall(r"#(\w+)", rest)
    rest = re.sub(r"#\w+", " ", rest)

    d, rest = parse_date_text(rest)
    d = d or today()

    # ---- transfer antar dompet
    if TRANSFER_RE.match(rest):
        body = TRANSFER_RE.sub(" ", rest, count=1)
        m = re.search(r"(?:dari\s+)?([\w .-]+?)\s*(?:ke|>|->|→|to)\s*([\w .-]+)", body, re.I)
        if m:
            src = db.account_by_name(user_id, m.group(1).strip().split()[-1])
            dst = db.account_by_name(user_id, m.group(2).strip().split()[0])
            if src and dst and src["id"] != dst["id"]:
                return ParsedTx(
                    type="transfer", amount=amount, note=f"Transfer {src['name']} → {dst['name']}",
                    date=d, account_id=src["id"], account_name=src["name"],
                    to_account_id=dst["id"], to_account_name=dst["name"], tags=tags,
                    category_icon="🔁", category_name="Transfer", confidence=1,
                )

    # ---- dompet: @nama
    acc = None
    m = re.search(r"@([\w.-]+)", rest)
    if m:
        acc = db.account_by_name(user_id, m.group(1))
        rest = rest[: m.start()] + rest[m.end():]
    if not acc:
        acc = db.default_account(user_id)

    type_ = guess_type(raw)
    note = _clean(rest)
    note = re.sub(r"^(rp\.?)\s*", "", note, flags=re.I)

    # kategori eksplisit: "kopi 20rb /makan"
    cat = None
    m = re.search(r"(?:^|\s)/([\w&]+)", note)
    if m:
        cat = db.category_by_name(user_id, m.group(1), type_) or db.category_by_name(user_id, m.group(1))
        if cat:
            type_ = cat["type"]
            note = _clean(note[: m.start()] + note[m.end():])
    conf = 1.0
    if not cat:
        cat, conf, _ = categorize(db, user_id, note, type_)

    if not note:
        note = cat["name"]

    return ParsedTx(
        type=type_, amount=amount, note=note[:120], date=d,
        category_id=cat["id"], category_name=cat["name"], category_icon=cat["icon"], confidence=conf,
        account_id=acc["id"] if acc else None, account_name=acc["name"] if acc else "", tags=tags,
    )


def parse_message(db: DB, user_id: int, text: str) -> list[ParsedTx]:
    out = []
    for line in re.split(r"[\n;]+", text):
        p = parse_line(db, user_id, line)
        if p:
            out.append(p)
    return out
