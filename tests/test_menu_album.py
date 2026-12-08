"""T1 menu tombol & T4 album beberapa foto sekaligus (simulator Telegram)."""
import asyncio
from pathlib import Path

import pytest

import tests.simulate as sim
from bot import config

SAMPLES = Path(__file__).parent / "samples"


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    from bot import handlers as h
    from bot.db import DB
    monkeypatch.setattr(config, "TOKEN", "123:FAKE")
    monkeypatch.setattr(config, "ALLOWED_USER_ID_LIST", [])
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    monkeypatch.setattr(config, "OWN_PEOPLE", [])
    monkeypatch.setattr(config, "RECEIPT_DIR", tmp_path / "r")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "finance.db")
    db = DB(tmp_path / "finance.db")
    monkeypatch.setattr(h, "db", db)
    import bot.inbox_bot as ib
    monkeypatch.setattr(ib, "db", db)
    monkeypatch.setattr(h, "ALBUM_WAIT", 0.3)
    sim.LOG.clear()
    return db


def texts():
    return [p.get("text", "") for ep, p in sim.LOG if ep in ("sendMessage", "editMessageText")]


def test_menu_buttons(app_env):
    from telegram import Update

    from bot.main import build_app
    db = app_env

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        kb = [p.get("reply_markup") for ep, p in sim.LOG if ep == "sendMessage"][-1]
        assert "Catat" in str(kb) and "Scan" in str(kb)
        await send(sim.upd(text="✍️ Catat"))
        assert any("Catat transaksi" in t for t in texts())
        await send(sim.upd(cb="ct:income"))
        await send(sim.upd(text="bonus proyek 750rb"))
        await send(sim.upd(text="📷 Scan"))
        assert any("beberapa sekaligus" in t for t in texts())
        await send(sim.upd(text="☰ Menu"))
        await send(sim.upd(cb="mn:insight"))
        await send(sim.upd(text="👛 Saldo"))
        await app.shutdown()

    asyncio.run(run())
    t = db.q1("SELECT type, amount FROM transactions WHERE note LIKE '%bonus%'")
    assert (t["type"], t["amount"]) == ("income", 750000)          # dipaksa jadi pemasukan lewat tombol


def test_announce_menu_once(app_env, monkeypatch):
    from bot import handlers as h
    db = app_env
    db.ensure_user(5, "A", 5)
    sent = []

    class Bot:
        async def send_message(self, chat, text, **kw):
            sent.append(chat)

    class App:
        bot = Bot()

    asyncio.run(h.announce_menu(App()))
    asyncio.run(h.announce_menu(App()))
    assert sent == [5]


@pytest.mark.skipif(not (SAMPLES / "struk_indomaret.jpg").exists(), reason="sampel tidak ada")
def test_album_two_photos(app_env):
    import shutil
    if not shutil.which("tesseract"):
        pytest.skip("tesseract tidak ada")
    from telegram import Update

    from bot.main import build_app
    db = app_env

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        await app.start()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        for f in ("struk_indomaret.jpg", "transfer_bca.png"):
            u = sim.upd(photo=str(SAMPLES / f))
            u["message"]["media_group_id"] = "G1"
            await send(u)
        for _ in range(150):
            await asyncio.sleep(0.2)
            if any("dokumen terbaca" in t for t in texts()):
                break
        summary = [t for t in texts() if "dokumen terbaca" in t]
        assert summary and "1." in summary[-1] and "2." in summary[-1]
        aid = None
        for ep, p in sim.LOG:
            if "al:ok:" in str(p.get("reply_markup", "")):
                aid = str(p["reply_markup"]).split("al:ok:")[1][:8]
        assert aid
        await send(sim.upd(cb=f"al:ok:{aid}"))
        await app.stop()
        await app.shutdown()

    asyncio.run(run())
    n = db.q1("SELECT COUNT(*) n FROM transactions WHERE source='ocr'")["n"]
    assert n >= 1
