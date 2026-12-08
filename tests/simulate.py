"""Simulator end-to-end: menjalankan bot sungguhan dengan server Telegram palsu.

Jalankan:  python -m tests.simulate
Tidak butuh internet / token asli. Semua panggilan API Telegram dicegat & dicetak.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(TELEGRAM_BOT_TOKEN="123:FAKE", DB_PATH=str(TMP / "t.db"), RECEIPT_DIR=str(TMP / "r"),
                  ALLOWED_USER_IDS="", DAILY_REMINDER="21:00")

from telegram import Update  # noqa: E402
from telegram.ext import Application  # noqa: E402
from telegram.request import BaseRequest  # noqa: E402

SAMPLES = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "samples"
UID = 777
LOG: list[tuple[str, dict]] = []
FILES: dict[str, bytes] = {}
_mid = [1000]


def _msg(text="", **extra):
    _mid[0] += 1
    return {"message_id": _mid[0], "date": 0, "chat": {"id": UID, "type": "private"},
            "from": {"id": 1, "is_bot": True, "first_name": "Bot"}, "text": text, **extra}


class FakeRequest(BaseRequest):
    async def initialize(self): ...
    async def shutdown(self): ...

    @property
    def read_timeout(self):
        return 5

    async def do_request(self, url, method, request_data=None, **kw):
        if "/file/bot" in url:
            return 200, FILES[url.rsplit("/", 1)[-1]]
        endpoint = url.rsplit("/", 1)[-1]
        params = {}
        if request_data:
            for k, v in request_data.parameters.items():
                params[k] = v
        LOG.append((endpoint, params))
        if request_data and endpoint in ("sendPhoto", "sendDocument"):
            out = TMP / "out"
            out.mkdir(exist_ok=True)
            for name, val in (request_data.multipart_data or {}).items():
                fn, content = val[0], val[1]
                (out / f"{len(list(out.iterdir())):02d}_{fn or name}").write_bytes(content)
        res: object = True
        if endpoint == "getMe":
            res = {"id": 1, "is_bot": True, "first_name": "Bot", "username": "fin_bot"}
        elif endpoint in ("sendMessage", "editMessageText"):
            res = _msg(params.get("text", ""))
        elif endpoint in ("sendPhoto", "sendDocument"):
            res = _msg()
        elif endpoint == "getFile":
            fid = params["file_id"]
            res = {"file_id": fid, "file_unique_id": fid, "file_path": f"docs/{fid}"}
        return 200, json.dumps({"ok": True, "result": res}).encode()


_uid = [0]


def upd(text=None, photo=None, doc=None, cb=None, caption=None, voice=None, duration=4):
    _uid[0] += 1
    user = {"id": UID, "is_bot": False, "first_name": "Jockie", "last_name": "Prabowo"}
    if cb:
        return {"update_id": _uid[0], "callback_query": {
            "id": str(_uid[0]), "from": user, "chat_instance": "x", "data": cb,
            "message": {"message_id": 5, "date": 0, "chat": {"id": UID, "type": "private"}, "text": "x"}}}
    m = {"message_id": 10 + _uid[0], "date": 0, "chat": {"id": UID, "type": "private"}, "from": user}
    if text is not None:
        m["text"] = text
        if text.startswith("/"):
            m["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    if photo:
        fid = f"ph{_uid[0]}"
        FILES[fid] = Path(photo).read_bytes()
        m["photo"] = [{"file_id": fid, "file_unique_id": fid, "width": 700, "height": 1200}]
    if doc:
        fid = f"dc{_uid[0]}"
        FILES[fid] = Path(doc).read_bytes()
        name = Path(doc).name
        mime = "application/pdf" if name.endswith(".pdf") else "text/csv" if name.endswith(".csv") else \
            "application/octet-stream"
        m["document"] = {"file_id": fid, "file_unique_id": fid, "file_name": name, "mime_type": mime}
    if voice is not None:
        fid = f"vc{_uid[0]}"
        FILES[fid] = voice
        m["voice"] = {"file_id": fid, "file_unique_id": fid, "duration": duration, "mime_type": "audio/ogg",
                      "file_size": len(voice)}
    if caption:
        m["caption"] = caption
    return {"update_id": _uid[0], "message": m}


def show(title):
    print(f"\n\033[1;36m>>> {title}\033[0m")
    for ep, p in LOG:
        if ep in ("getMe", "answerCallbackQuery", "sendChatAction", "deleteMessage", "setMyCommands"):
            continue
        txt = p.get("text") or p.get("caption") or ""
        kb = p.get("reply_markup")
        btns = ""
        if kb:
            kbj = json.loads(kb) if isinstance(kb, str) else kb
            if "inline_keyboard" in kbj:
                btns = " | ".join(b["text"] for row in kbj["inline_keyboard"] for b in row)
        extra = ""
        if ep in ("sendPhoto", "sendDocument"):
            extra = f"[{ep}]"
        print(f"[{ep}] {extra}\n{txt}" + (f"\n   ⌨ {btns[:160]}" if btns else ""))
    LOG.clear()


def last_buttons():
    """Ambil callback_data tombol dari pesan terakhir."""
    return []


async def main():
    from bot.main import build_app
    from bot.handlers import db

    app: Application = build_app(request=(FakeRequest(), FakeRequest()))
    await app.initialize()
    await app.start()  # job queue

    async def send(u, title):
        await app.process_update(Update.de_json(u, app.bot))
        await asyncio.sleep(0.05)
        show(title)

    await send(upd("/start"), "/start")
    await send(upd("/dompet tambah BCA bank 5jt"), "tambah dompet BCA")
    await send(upd("/dompet tambah DANA"), "tambah dompet DANA")
    await send(upd("/budget total 4jt"), "budget total")
    await send(upd("/budget makan 1jt"), "budget makan")
    await send(upd("makan siang 25rb"), "teks: makan siang 25rb")
    await send(upd("+7,5jt gaji @bca"), "teks: gaji")
    await send(upd("kopi kenangan 32rb @dana kemarin\nbensin 50k\nparkir 5rb\nnasi padang 900rb"), "multi baris")
    await send(upd("tf 500rb bca ke dana"), "transfer antar dompet")
    await send(upd("beli whiskas 85rb"), "kategori belum yakin")
    whiskas = db.last_tx(UID)["id"]
    cat_hewan = db.category_by_name(UID, "Keluarga & Anak", "expense")["id"]
    await send(upd(cb=f"tcs:{whiskas}:{cat_hewan}"), "pilih kategori (belajar)")
    await send(upd("whiskas 60rb"), "transaksi serupa -> otomatis hasil belajar")

    # OCR struk
    await send(upd(photo=SAMPLES / "struk_indomaret.jpg"), "foto struk Indomaret")
    pend = app.user_data[UID]["pending"]
    key = list(pend)[-1]
    await send(upd(cb=f"ps:{key}"), "simpan struk")
    await send(upd(photo=SAMPLES / "struk_indomaret.jpg"), "foto struk sama dikirim ulang (duplikat)")
    key = list(app.user_data[UID]["pending"])[-1]
    await send(upd(cb=f"pc:{key}"), "batal")

    await send(upd(photo=SAMPLES / "transfer_bca.png"), "bukti transfer BCA")
    key = list(app.user_data[UID]["pending"])[-1]
    await send(upd(cb=f"pe:{key}:note"), "ubah catatan")
    await send(upd("Arisan keluarga Desember"), "ketik catatan")
    await send(upd(cb=f"ps:{key}"), "simpan transfer")

    await send(upd(photo=SAMPLES / "dana_masuk.png"), "dana masuk (dark mode)")
    key = list(app.user_data[UID]["pending"])[-1]
    await send(upd(cb=f"ps:{key}"), "simpan dana masuk")

    await send(upd(doc=SAMPLES / "invoice_indihome.pdf"), "invoice PDF")
    key = list(app.user_data[UID]["pending"])[-1]
    await send(upd(cb=f"ps:{key}"), "simpan invoice")

    await send(upd(doc=SAMPLES / "mutasi_bca.csv"), "import mutasi CSV")
    key = list(app.user_data[UID]["imports"])[-1]
    await send(upd(cb=f"is:{key}"), "konfirmasi import")
    await send(upd(doc=SAMPLES / "mutasi_bca.csv"), "import ulang (harus dilewati)")
    key = list(app.user_data[UID]["imports"])[-1]
    await send(upd(cb=f"is:{key}"), "konfirmasi import ulang")

    await send(upd("/saldo"), "/saldo")
    await send(upd("/laporan"), "/laporan")
    await send(upd(cb="rp:minggu"), "laporan minggu (tombol)")
    await send(upd("/budget"), "/budget")
    await send(upd("/insight"), "/insight")
    await send(upd("/grafik"), "/grafik")
    await send(upd("/riwayat"), "/riwayat")
    await send(upd("/cari kopi"), "/cari kopi")
    await send(upd("/target tambah Dana Darurat 20jt 31/12/2027"), "target")
    await send(upd("/target isi 1 2jt"), "isi target")
    await send(upd("/target"), "list target")
    await send(upd("/hutang Budi 500rb tgl 10/12 beli ban"), "hutang")
    await send(upd("/piutang Andi 300rb"), "piutang")
    await send(upd("/hutang"), "list hutang")
    await send(upd("/bayar 1 200rb @bca"), "bayar sebagian")
    await send(upd("/rutin tambah bulanan 25 1,5jt sewa kos @bca"), "rutin")
    await send(upd("/rutin tambah harian 10rb parkir kantor"), "rutin harian")
    db.run("UPDATE recurring SET next_date=date('now','-2 day') WHERE note='parkir kantor'")
    from bot.handlers import job_daily, job_recurring

    class Ctx:
        bot = app.bot
    await job_recurring(Ctx())
    show("job transaksi rutin (3 hari tertunda)")
    await job_daily(Ctx())
    show("job pengingat harian")
    await send(upd("/dompet koreksi BCA 9.000.000"), "koreksi saldo")
    await send(upd("/export bulan"), "/export")
    await send(upd("/csv"), "/csv")
    await send(upd("/backup"), "/backup")
    await send(upd("/undo"), "/undo")
    await send(upd("📊 Laporan"), "tombol menu Laporan")
    await send(upd("halo"), "teks tanpa nominal")
    await send(upd("/kategori"), "/kategori")

    await app.stop()
    await app.shutdown()
    print("\n\033[1;32mSIMULASI SELESAI TANPA ERROR\033[0m")
    print("OUTPUT_DIR", TMP / "out")


if __name__ == "__main__":
    asyncio.run(main())
