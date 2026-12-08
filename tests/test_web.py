"""Test aplikasi web: login kode Telegram, keamanan (CSRF, sesi), API catat/edit/hapus, scan, dompet, budget."""
import json
import os
import tempfile
import urllib.error
import urllib.request

os.environ.setdefault("DB_PATH", tempfile.mktemp(suffix=".db"))
os.environ.setdefault("RECEIPT_DIR", tempfile.mkdtemp())

import pytest  # noqa: E402

from bot import config, web, webauth  # noqa: E402
from tests.demo_data import seed  # noqa: E402

SENT: list[tuple[int, str]] = []


@pytest.fixture(scope="module")
def server():
    db = seed(tempfile.mktemp(suffix=".db"))
    config.WEB_ENABLED, config.WEB_HOST, config.WEB_PORT, config.WEB_AUTH = True, "127.0.0.1", 0, "telegram"
    webauth.send_telegram = lambda chat_id, text: SENT.append((chat_id, text)) or True
    srv = web.start(db)
    yield f"http://127.0.0.1:{srv.server_address[1]}", db
    srv.shutdown()


def call(base, path, method="GET", body=None, cookie=None, headers=None, raw=None):
    h = {"X-Requested-With": "fetch"} if method != "GET" else {}
    h.update(headers or {})
    if cookie:
        h["Cookie"] = cookie
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def j(resp):
    return json.loads(resp[1])


def login(base):
    SENT.clear()
    st, body, _ = call(base, "/api/login/request", "POST", {})
    assert st == 200, body
    code = SENT[-1][1].split("<code>")[1].split("</code>")[0]
    st, _, hdr = call(base, "/api/login/verify", "POST", {"code": code})
    assert st == 200
    ck = hdr["Set-Cookie"]
    assert "HttpOnly" in ck and "SameSite=Strict" in ck
    return ck.split(";")[0]


@pytest.fixture(scope="module")
def sess(server):
    return login(server[0])


def test_shell_and_headers(server):
    base, _ = server
    st, body, hdr = call(base, "/")
    assert st == 200 and b'id="app"' in body
    assert "default-src 'self'" in hdr["Content-Security-Policy"] and hdr["X-Frame-Options"] == "DENY"
    assert b"<script>" not in body and b"onclick=" not in body          # CSP: tanpa skrip inline
    for p in ("/static/app.js", "/static/core.js", "/static/dashboard.js", "/static/app.css", "/sw.js",
              "/manifest.webmanifest", "/static/icons/icon-192.png"):
        assert call(base, p)[0] == 200, p
    assert call(base, "/static/../config.py")[0] == 404


def test_requires_login(server):
    base, _ = server
    for p in ("/api/me", "/api/summary", "/api/tx", "/export.xlsx", "/receipt?id=1"):
        assert call(base, p)[0] == 401, p
    assert call(base, "/api/me", cookie="fb_sess=palsu")[0] == 401


def test_wrong_code_and_reuse(server):
    base, _ = server
    assert call(base, "/api/login/verify", "POST", {"code": "000000"})[0] == 401
    SENT.clear()
    call(base, "/api/login/request", "POST", {})
    code = SENT[-1][1].split("<code>")[1].split("</code>")[0]
    assert call(base, "/api/login/verify", "POST", {"code": code})[0] == 200
    assert call(base, "/api/login/verify", "POST", {"code": code})[0] == 401      # sekali pakai
    webauth._fails.clear()


def test_csrf(server, sess):
    base, _ = server
    body = json.dumps({"type": "expense", "amount": 1000, "account_id": 1}).encode()
    req = urllib.request.Request(base + "/api/tx", data=body, method="POST",
                                 headers={"Cookie": sess, "Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 403
    st = call(base, "/api/tx", "POST", {"type": "expense", "amount": 1000}, cookie=sess,
              headers={"Origin": "https://jahat.example"})[0]
    assert st == 403


def test_read_api(server, sess):
    base, _ = server
    m = j(call(base, "/api/me", cookie=sess))
    assert m["accounts"] and m["categories"] and m["version"]
    s = j(call(base, "/api/summary?period=bulan", cookie=sess))
    assert s["totals"]["count"] > 0 and "category_compare" in s
    t = j(call(base, "/api/tx?period=semua", cookie=sess))
    assert t["rows"] and "category_id" in t["rows"][0]
    st, body, hdr = call(base, "/export.xlsx?period=bulan", cookie=sess)
    assert st == 200 and body[:2] == b"PK"


def test_crud(server, sess):
    base, db = server
    m = j(call(base, "/api/me", cookie=sess))
    acc = m["accounts"][0]["id"]
    before = db.balance(acc)
    r = j(call(base, "/api/tx", "POST", {"type": "expense", "amount": 25000, "note": "makan siang warteg",
                                          "account_id": acc}, cookie=sess))
    tid = r["tx"]["id"]
    assert r["tx"]["category"] and r["balance"]["value"] == before - 25000
    food = next(c for c in m["categories"] if c["type"] == "expense" and c["name"] != r["tx"]["category"])
    r = j(call(base, f"/api/tx/{tid}", "PUT", {"amount": 30000, "category_id": food["id"], "note": "makan malam"},
               cookie=sess))
    assert r["tx"]["amount"] == 30000 and r["tx"]["category_id"] == food["id"]
    # validasi: nominal & kepemilikan
    assert call(base, "/api/tx", "POST", {"type": "expense", "amount": -5, "account_id": acc}, cookie=sess)[0] == 400
    assert call(base, "/api/tx", "POST", {"type": "expense", "amount": 5, "account_id": 999999}, cookie=sess)[0] == 400
    assert call(base, "/api/tx/999999", "PUT", {"amount": 1}, cookie=sess)[0] == 404
    # transfer
    if len(m["accounts"]) > 1:
        acc2 = m["accounts"][1]["id"]
        r = j(call(base, "/api/tx", "POST", {"type": "transfer", "amount": 1000, "account_id": acc,
                                              "to_account_id": acc2}, cookie=sess))
        assert r["tx"]["to_account_id"] == acc2
        call(base, f"/api/tx/{r['tx']['id']}", "DELETE", cookie=sess)
    assert j(call(base, f"/api/tx/{tid}", "DELETE", cookie=sess))["deleted"] == tid
    assert call(base, f"/api/tx/{tid}", "DELETE", cookie=sess)[0] == 404
    assert db.balance(acc) == before


def test_quick(server, sess):
    base, _ = server
    r = j(call(base, "/api/quick", "POST", {"text": "kopi 18rb\n+50rb bonus"}, cookie=sess))
    assert [i["amount"] for i in r["items"]] == [18000, 50000] and r["items"][1]["type"] == "income"
    r = j(call(base, "/api/quick", "POST", {"text": "kopi 18rb", "save": True}, cookie=sess))
    assert len(r["saved"]) == 1
    assert call(base, "/api/quick", "POST", {"text": "halo"}, cookie=sess)[0] == 400


def test_accounts_budget(server, sess):
    base, db = server
    r = j(call(base, "/api/accounts", "POST", {"name": "Jago", "kind": "bank", "initial": 100000}, cookie=sess))
    aid = r["account_id"]
    r = j(call(base, f"/api/accounts/{aid}/adjust", "POST", {"balance": 250000}, cookie=sess))
    assert r["balance"] == 250000
    assert j(call(base, f"/api/accounts/{aid}/default", "POST", {}, cookie=sess))["ok"]
    assert j(call(base, f"/api/accounts/{aid}", "DELETE", cookie=sess))["archived"] == aid
    assert j(call(base, "/api/budgets", "POST", {"category_id": "total", "amount": 5e6}, cookie=sess))["ok"]
    s = j(call(base, "/api/summary?period=bulan", cookie=sess))
    assert any(b["is_total"] and b["amount"] == 5e6 for b in s["budgets"])
    assert j(call(base, "/api/budgets?category_id=total", "DELETE", cookie=sess))["ok"]


def test_scan_rejects_junk(server, sess):
    base, _ = server
    st, body, _ = call(base, "/api/scan?name=x.txt", "POST", raw=b"hello world", cookie=sess,
                       headers={"Content-Type": "text/plain"})
    assert st == 400 and "Format" in json.loads(body)["error"]


def test_scan_flow(server, sess):
    """Scan bukti transfer contoh -> draft -> simpan dengan scan_id."""
    import shutil
    from pathlib import Path

    sample = Path(__file__).parent / "samples" / "transfer_bca.png"
    if shutil.which("tesseract") is None or not sample.exists():
        pytest.skip("Tesseract / sampel tidak tersedia")
    base, db = server
    r = j(call(base, "/api/scan?name=transfer.png", "POST", raw=sample.read_bytes(), cookie=sess,
               headers={"Content-Type": "image/png"}))
    assert r["draft"]["amount"] and r["scan_id"]
    d = r["draft"]
    body = {k: d[k] for k in ("type", "amount", "date", "note", "category_id", "account_id")}
    if d["account_id"] == "new":
        body["new_account"] = d["new_account"]
    body["scan_id"] = r["scan_id"]
    out = j(call(base, "/api/tx", "POST", body, cookie=sess))
    assert out["tx"]["source"] == "ocr" and out["tx"]["has_receipt"]
    st, img, _ = call(base, f"/receipt?id={out['tx']['id']}", cookie=sess)
    assert st == 200 and img[:3] == b"\xff\xd8\xff"
    # scan_id sekali pakai
    assert call(base, "/api/tx", "POST", body, cookie=sess)[0] == 400


def test_logout(server):
    base, _ = server
    ck = login(base)
    assert call(base, "/api/me", cookie=ck)[0] == 200
    call(base, "/api/logout", "POST", {}, cookie=ck)
    assert call(base, "/api/me", cookie=ck)[0] == 401


def test_keepalive_connection(server, sess):
    """Beberapa permintaan POST di satu koneksi (seperti browser) tidak boleh saling mengganggu."""
    import http.client
    from urllib.parse import urlparse

    base, _ = server
    u = urlparse(base)
    c = http.client.HTTPConnection(u.hostname, u.port)
    h = {"X-Requested-With": "fetch", "Content-Type": "application/json", "Cookie": sess}
    for _ in range(3):
        c.request("POST", "/api/quick", body=json.dumps({"text": "kopi 10rb"}), headers=h)
        r = c.getresponse()
        assert r.status == 200, r.read()
        r.read()
    c.request("POST", "/api/login/request", body="{}", headers=h)
    c.getresponse().read()
    c.request("GET", "/api/me", headers=h)
    assert c.getresponse().status == 200
    c.close()


def test_passcode_login(server):
    """Mode passcode: kode Telegram nonaktif, passcode benar masuk, salah dibatasi per IP."""
    base, _ = server
    from bot import webauth as wa
    old = config.WEB_PASSCODE_HASH
    config.WEB_PASSCODE_HASH = wa.hash_passcode("rahasia-uji-99")
    wa._fails.clear()
    wa._ip_fails.clear()
    try:
        assert j(call(base, "/api/auth"))["mode"] == "passcode"
        assert call(base, "/api/login/request", "POST", {})[0] == 400          # kode Telegram dimatikan
        SENT.clear()
        st, _, hdr = call(base, "/api/login/passcode", "POST", {"passcode": "rahasia-uji-99"})
        assert st == 200 and "HttpOnly" in hdr["Set-Cookie"]
        ck = hdr["Set-Cookie"].split(";")[0]
        assert call(base, "/api/me", cookie=ck)[0] == 200
        for _ in range(wa.MAX_PASS_FAILS_IP):
            assert call(base, "/api/login/passcode", "POST", {"passcode": "salah"})[0] == 401
        # terkunci: passcode benar pun ditolak sementara
        assert call(base, "/api/login/passcode", "POST", {"passcode": "rahasia-uji-99"})[0] == 429
        # CSRF tetap berlaku
        req = urllib.request.Request(base + "/api/login/passcode", data=b'{"passcode":"x"}', method="POST",
                                     headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403
    finally:
        config.WEB_PASSCODE_HASH = old
        wa._fails.clear()
        wa._ip_fails.clear()
    assert j(call(base, "/api/auth"))["mode"] == "telegram"


def test_passcode_hash_cli():
    import subprocess
    import sys
    from pathlib import Path

    from bot import webauth as wa
    out = subprocess.run([sys.executable, "-m", "bot.webauth"], input="120000\n", capture_output=True, text=True,
                         cwd=Path(__file__).parent.parent).stdout.strip()
    assert out.startswith("pbkdf2_sha256$")
    old = config.WEB_PASSCODE_HASH
    try:
        config.WEB_PASSCODE_HASH = out
        assert wa.check_passcode("120000") and not wa.check_passcode("120001") and not wa.check_passcode("")
    finally:
        config.WEB_PASSCODE_HASH = old


def test_instance_env_isolated(tmp_path):
    """Bot tambahan hanya membaca .env miliknya (FINANCEBOT_ENV), bukan .env bot utama."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).parent.parent
    main_dir = tmp_path / "utama"
    main_dir.mkdir()
    (main_dir / ".env").write_text("TELEGRAM_BOT_TOKEN=1:UTAMA\nWEB_PASSCODE=rahasia-utama\nWEB_PORT=8080\n")
    inst = tmp_path / "crabby"
    (inst / "data").mkdir(parents=True)
    (inst / ".env").write_text(f"TELEGRAM_BOT_TOKEN=2:CRABBY\nDB_PATH={inst}/data/finance.db\n"
                               f"RECEIPT_DIR={inst}/data/receipts\nWEB_PORT=8081\nWEB_APP_NAME=Crabby\n"
                               "WEB_APP_COLOR=#0f9d58\n")
    code = ("from bot import config as c; print(c.TOKEN, c.WEB_PORT, c.WEB_APP_NAME, c.WEB_APP_COLOR, "
            "repr(c.WEB_PASSCODE), c.DB_PATH)")
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(root), "FINANCEBOT_ENV": str(inst / ".env")}
    out = subprocess.run([sys.executable, "-c", code], cwd=main_dir, env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["2:CRABBY", "8081", "Crabby", "#0f9d58", "''", f"{inst}/data/finance.db"]


def test_app_name_and_color(server):
    base, _ = server
    old = (config.WEB_APP_NAME, config.WEB_APP_COLOR)
    config.WEB_APP_NAME, config.WEB_APP_COLOR = "Crabby", "#0f9d58"
    try:
        body = call(base, "/")[1].decode()
        assert "<title>Crabby</title>" in body and "{{" not in body and 'content="#0f9d58"' in body
        man = j(call(base, "/manifest.webmanifest"))
        assert man["short_name"] == "Crabby" and man["theme_color"] == "#0f9d58"
        from bot.icons import png
        assert png("icon-192.png", "#0f9d58") != png("icon-192.png", "#2370cd")
    finally:
        config.WEB_APP_NAME, config.WEB_APP_COLOR = old


def test_pdf_download(server, sess):
    base, _ = server
    st, body, hdr = call(base, "/laporan.pdf?period=bulanlalu", cookie=sess)
    assert st == 200 and body[:4] == b"%PDF" and "attachment" in hdr["Content-Disposition"]
    assert call(base, "/laporan.pdf?period=bulan")[0] == 401
