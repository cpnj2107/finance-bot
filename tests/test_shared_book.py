"""Buku bersama: suami & istri (dua ID Telegram) mencatat ke satu buku keuangan."""
import asyncio
import os
import tempfile

import pytest

import tests.simulate as sim  # noqa: F401  (menyiapkan env & server Telegram palsu)

OWNER, WIFE = 900, 800   # ID istri lebih kecil: urutan di .env yang menentukan pemilik, bukan angka


@pytest.fixture()
def shared(monkeypatch):
    from bot import config
    from bot.db import DB
    monkeypatch.setattr(config, "ALLOWED_USER_ID_LIST", [OWNER, WIFE])
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", {OWNER, WIFE})
    monkeypatch.setattr(config, "SHARED_BOOK", True)
    return DB(tempfile.mktemp(suffix=".db"))


def _update(uid, text):
    from telegram import Update
    u = sim.upd(text=text)
    u["message"]["from"]["id"] = uid
    u["message"]["chat"]["id"] = uid
    u["message"]["from"]["first_name"] = "Istri" if uid == WIFE else "Suami"
    return u


def test_merge_and_shared_input(shared, monkeypatch):
    from bot import book
    db = shared
    # sebelum buku bersama: masing-masing punya buku sendiri
    db.ensure_user(OWNER, "Suami", OWNER)
    db.ensure_user(WIFE, "Istri", WIFE)
    cat_w = db.category_by_name(WIFE, "Makan & Minum", "expense")
    acc_w = db.default_account(WIFE)
    db.run("UPDATE accounts SET initial_balance=100000 WHERE id=?", (acc_w["id"],))
    db.add_tx(WIFE, "expense", 30000, category_id=cat_w["id"], account_id=acc_w["id"], note="bakso", entered_by=WIFE)
    db.add_account(WIFE, "Jago", "bank", 500000)
    db.set_budget(WIFE, cat_w["id"], 900000)
    db.add_tx(OWNER, "expense", 50000, category_id=db.category_by_name(OWNER, "Makan & Minum", "expense")["id"],
              account_id=db.default_account(OWNER)["id"], note="nasi padang")

    assert book.merge_members(db) == 1
    assert book.merge_members(db) == 0                         # aman dijalankan ulang
    assert db.q1("SELECT COUNT(*) n FROM transactions WHERE user_id=?", (WIFE,))["n"] == 0
    tot = db.totals(OWNER, None, None) if False else db.q1(
        "SELECT SUM(amount) s FROM transactions WHERE user_id=?", (OWNER,))
    assert tot["s"] == 80000
    names = {a["name"] for a in db.accounts(OWNER)}
    assert {"Tunai", "Jago"} <= names
    tunai = db.account_by_name(OWNER, "Tunai")
    assert db.balance(tunai["id"]) == 100000 - 80000            # saldo awal istri ikut digabung
    assert any(b["category_id"] == cat_w["id"] or b["amount"] == 900000 for b in db.budgets(OWNER))
    t = db.list_tx(OWNER, limit=0)
    bakso = next(r for r in t if r["note"] == "bakso")
    assert bakso["by_name"] == "Istri"


def test_telegram_flow(shared, monkeypatch):
    """Istri mencatat lewat Telegram -> masuk buku suami, tercatat 'oleh Istri'."""
    from bot import handlers as h
    from bot.main import build_app
    from bot import config
    db = shared
    monkeypatch.setattr(h, "db", db)
    monkeypatch.setattr(config, "TOKEN", "123:FAKE")

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        from telegram import Update
        for uid, text in [(WIFE, "/start"), (WIFE, "kopi 20rb"), (OWNER, "/start"), (OWNER, "bensin 50rb"),
                          (WIFE, "/saldo")]:
            await app.process_update(Update.de_json(_update(uid, text), app.bot))
        await app.shutdown()

    asyncio.run(run())
    rows = db.list_tx(OWNER, limit=0)
    assert sorted(r["note"] for r in rows) == ["bensin", "kopi"]
    assert {r["entered_by"] for r in rows} == {OWNER, WIFE}
    assert next(r for r in rows if r["note"] == "kopi")["by_name"].startswith("Istri")
    assert db.q1("SELECT COUNT(*) n FROM categories WHERE user_id=?", (WIFE,))["n"] == 0   # tanpa kategori ganda
    saldo = [p.get("text", "") for ep, p in sim.LOG if ep == "sendMessage"][-1]
    assert "70.000" in saldo                                    # istri melihat saldo buku bersama
    sim.LOG.clear()


def test_web_passcode_opens_shared_book(shared, monkeypatch):
    from bot import config, webauth
    db = shared
    db.ensure_user(WIFE, "Istri", WIFE, with_defaults=False)   # istri /start lebih dulu (ID lebih kecil)
    db.ensure_user(OWNER, "Suami", OWNER)
    monkeypatch.setattr(config, "WEB_PASSCODE_HASH", webauth.hash_passcode("uji-bersama-1"))
    monkeypatch.setattr(webauth, "send_telegram", lambda *a: True)
    webauth._fails.clear()
    webauth._ip_fails.clear()
    uid, err = webauth.login_passcode(db, "uji-bersama-1", "1.2.3.4", "test")
    assert uid == OWNER and not err
    os.environ.pop("X", None)
