"""Pesan suara: angka-kata, pemecahan per transaksi, layanan suara (palsu) & alur konfirmasi di Telegram."""
import asyncio
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

import tests.simulate as sim
from bot import config, spoken


@pytest.mark.parametrize("said,expect", [
    ("dua puluh lima ribu", "25000"),
    ("satu setengah juta", "1500000"),
    ("setengah juta", "500000"),
    ("2 juta 500 ribu", "2500000"),
    ("dua juta lima ratus ribu", "2500000"),
    ("seratus dua puluh lima ribu", "125000"),
    ("dua belas ribu", "12000"),
    ("seribu lima ratus", "1500"),
    ("25 ribu 30 ribu", "25000 30000"),
    ("satu koma lima juta", "1500000"),
    ("Rp25.000", "Rp25.000"),
    ("tanggal tiga desember", "tanggal 3 desember"),
    ("kopi 18 ribu 3 hari lalu", "kopi 18000 3 hari lalu"),
    ("lima belas ribu rupiah", "15000"),
])
def test_normalize(said, expect):
    assert spoken.normalize(said) == expect


def test_segments():
    assert spoken.segments("Makan siang 25 ribu, parkir 5 ribu dan bensin 50 ribu.") == \
        ["Makan siang 25000", "parkir 5000", "bensin 50000"]
    assert spoken.segments("Tolong catat makan dan minum 50 ribu.") == ["makan dan minum 50000"]
    assert spoken.segments("Tadi beli bensin, 50 ribu.") == ["beli bensin 50000"]
    assert spoken.segments("Transfer 500 ribu dari BCA ke GoPay.") == ["Transfer 500000 dari BCA ke GoPay"]


# ------------------------------------------------------------------ layanan suara palsu (tanpa model)
class FakeEngine:
    model_name = "fake"
    lock = threading.Lock()
    model = None
    reply = ""

    def load(self):
        return None

    def transcribe(self, path):
        data = open(path, "rb").read()
        return {"text": self.reply, "seconds": 0.1, "duration": 3.0, "model": "fake", "bytes": len(data)}


@pytest.fixture()
def stt_server(monkeypatch):
    from bot import stt
    eng = FakeEngine()
    monkeypatch.setattr(stt, "ENGINE", eng)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), stt.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(stt, "STT_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    yield eng
    srv.shutdown()


def test_stt_http(stt_server):
    from bot import stt
    stt_server.reply = "kopi dua puluh ribu"
    assert stt.available()
    res = stt.transcribe(b"OggS-fake-audio")
    assert res["text"] == "kopi dua puluh ribu" and res["bytes"] == 15
    with pytest.raises(stt.SttError):
        stt.transcribe(b"")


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
    sim.LOG.clear()
    return db


def _texts():
    return [p.get("text", "") for ep, p in sim.LOG if ep in ("sendMessage", "editMessageText")]


def _last_kb():
    for ep, p in reversed(sim.LOG):
        if p.get("reply_markup"):
            kb = p["reply_markup"]
            return json.loads(kb) if isinstance(kb, str) else kb if isinstance(kb, dict) else kb.to_dict()
    return {}


def _cb(prefix):
    for row in _last_kb().get("inline_keyboard", []):
        for b in row:
            if b.get("callback_data", "").startswith(prefix):
                return b["callback_data"]
    raise AssertionError(f"tombol {prefix} tidak ada: {_last_kb()}")


def test_voice_flow(app_env, stt_server):
    from telegram import Update

    from bot.main import build_app
    db = app_env

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        uid = db.q1("SELECT id FROM users")["id"]
        db.add_account(uid, "GoPay", "ewallet") if not db.account_by_name(uid, "gopay") else None

        # 1) dua transaksi dalam satu pesan suara, dompet disebut lisan -> konfirmasi -> simpan
        stt_server.reply = "Makan siang dua puluh lima ribu, parkir lima ribu pakai GoPay."
        await send(sim.upd(voice=b"OggS-audio-1"))
        card = _texts()[-1]
        assert "Saya dengar" in card and "2 transaksi" in card and "25.000" in card
        assert db.q1("SELECT COUNT(*) n FROM transactions")["n"] == 0          # belum disimpan sebelum konfirmasi
        await send(sim.upd(cb=_cb("vc:ok:")))
        rows = db.q("SELECT t.amount, a.name acc FROM transactions t LEFT JOIN accounts a ON a.id=t.account_id "
                    "ORDER BY t.id")
        assert [r["amount"] for r in rows] == [25000, 5000]
        assert rows[1]["acc"] == "GoPay"
        # tombol yang sama ditekan lagi -> tidak dobel
        await send(sim.upd(cb="vc:ok:deadbeef"))
        assert db.q1("SELECT COUNT(*) n FROM transactions")["n"] == 2

        # 2) batal
        stt_server.reply = "gaji lima juta"
        await send(sim.upd(voice=b"OggS-audio-2"))
        await send(sim.upd(cb=_cb("vc:no:")))
        assert "Dibatalkan" in _texts()[-1]
        assert db.q1("SELECT COUNT(*) n FROM transactions")["n"] == 2

        # 3) tanpa nominal -> hanya tombol ketik ulang/batal
        stt_server.reply = "halo apa kabar"
        await send(sim.upd(voice=b"OggS-audio-3"))
        assert "Belum ada <b>nominal</b>" in _texts()[-1]
        await send(sim.upd(cb=_cb("vc:ed:")))
        assert "apa kabar" in _texts()[-1]

        # 4) jenis dipaksa dari tombol ✍️ Catat -> Pemasukan
        await send(sim.upd(cb="ct:income"))
        stt_server.reply = "jual barang bekas tiga ratus ribu"
        await send(sim.upd(voice=b"OggS-audio-4"))
        await send(sim.upd(cb=_cb("vc:ok:")))
        t = db.q1("SELECT type, amount FROM transactions ORDER BY id DESC LIMIT 1")
        assert (t["type"], t["amount"]) == ("income", 300000)

        # 5) terlalu panjang
        await send(sim.upd(voice=b"x", duration=600))
        assert "terlalu panjang" in _texts()[-1]
        await app.shutdown()

    asyncio.run(run())


def test_voice_service_off(app_env, monkeypatch):
    from telegram import Update

    from bot import stt
    from bot.main import build_app
    monkeypatch.setattr(stt, "STT_URL", "http://127.0.0.1:9")       # tidak ada layanan

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        await app.process_update(Update.de_json(sim.upd(voice=b"OggS"), app.bot))
        assert "belum aktif" in _texts()[-1] and "financebot suara" in _texts()[-1]
        await app.shutdown()

    asyncio.run(run())


def test_decode_real_ogg_opus(tmp_path):
    """Format voice note Telegram (OGG/Opus) bisa dibaca dekoder faster-whisper (bila terpasang)."""
    av = pytest.importorskip("av")
    fw_audio = pytest.importorskip("faster_whisper.audio")
    import numpy as np
    path = tmp_path / "vn.ogg"
    with av.open(str(path), "w", format="ogg") as out:
        st = out.add_stream("libopus", rate=48000)
        st.layout = "mono"
        t = np.arange(48000 * 2) / 48000
        pcm = (0.3 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16).reshape(1, -1)
        fr = av.AudioFrame.from_ndarray(pcm, format="s16", layout="mono")
        fr.sample_rate = 48000
        for p in st.encode(fr):
            out.mux(p)
        for p in st.encode(None):
            out.mux(p)
    audio = fw_audio.decode_audio(str(path))
    assert 1.8 < len(audio) / 16000 < 2.3
