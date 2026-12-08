"""Test dashboard web: API, keamanan PIN, dan akses file bukti."""
import json
import os
import tempfile
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

os.environ.setdefault("DB_PATH", tempfile.mktemp(suffix=".db"))
os.environ.setdefault("RECEIPT_DIR", tempfile.mkdtemp())

import pytest  # noqa: E402

from bot import config, web  # noqa: E402
from tests.demo_data import seed  # noqa: E402


@pytest.fixture(scope="module")
def server():
    db = seed(tempfile.mktemp(suffix=".db"))
    config.WEB_ENABLED, config.WEB_HOST, config.WEB_PORT = True, "127.0.0.1", 0
    srv = web.start(db)
    yield f"http://127.0.0.1:{srv.server_address[1]}", db
    srv.shutdown()


def get(url, opener=None):
    with (opener or urllib.request.build_opener()).open(url) as r:
        return r.status, r.read()


def test_pages_and_api(server):
    base, _ = server
    st, body = get(base + "/")
    assert st == 200 and b"Dashboard Keuangan" in body
    from pathlib import Path
    if (Path(web.STATIC) / "chart.umd.min.js").exists():  # di repository Git file ini diunduh saat setup
        st, body = get(base + "/static/chart.umd.min.js")
        assert st == 200 and b"Chart.js" in body[:200]
    s = json.loads(get(base + "/api/summary?period=bulan")[1])
    assert s["totals"]["income"] > 0 and s["accounts"] and s["budgets"] and s["trend"]
    assert s["totals"]["projection"] is None or s["totals"]["projection"] >= s["totals"]["expense"]
    for p in ("minggu", "bulanlalu", "3bulan", "tahun"):
        assert "totals" in json.loads(get(base + f"/api/summary?period={p}")[1])
    tx = json.loads(get(base + "/api/tx?period=tahun&q=kopi")[1])
    assert tx["rows"] and all("kopi" in r["note"] for r in tx["rows"])
    st, body = get(base + "/export.xlsx?period=bulan")
    assert body[:2] == b"PK"


def test_receipt_and_path_safety(server):
    base, db = server
    rid = db.q1("SELECT id FROM transactions WHERE receipt_path IS NOT NULL")["id"]
    st, body = get(base + f"/receipt?id={rid}")
    assert st == 200 and body[:2] == b"\xff\xd8"
    with pytest.raises(urllib.error.HTTPError):
        get(base + "/static/../db.py")


def test_pin_required(server):
    base, _ = server
    web.Handler.pin = "2468"
    try:
        st, body = get(base + "/")
        assert b"Masukkan PIN" in body
        with pytest.raises(urllib.error.HTTPError) as e:
            get(base + "/api/summary")
        assert e.value.code == 401
        jar = CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        op.open(urllib.request.Request(base + "/login", data=b"pin=2468", method="POST")).read()
        st, body = get(base + "/api/summary", op)
        assert st == 200 and b"totals" in body
    finally:
        web.Handler.pin = ""
