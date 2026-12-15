"""Lapisan database SQLite: skema, seed kategori default, dan semua query."""
from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,            -- Telegram user id
    name TEXT,
    chat_id INTEGER,
    reminder_on INTEGER DEFAULT 1,
    default_account_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    kind TEXT DEFAULT 'cash',          -- cash | bank | ewallet | credit
    initial_balance REAL DEFAULT 0,
    archived INTEGER DEFAULT 0,
    UNIQUE(user_id, name)
);

CREATE TABLE IF NOT EXISTS tx_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tx_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    qty REAL NOT NULL DEFAULT 1,
    amount REAL NOT NULL,
    category_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_tx_items_tx ON tx_items(tx_id);
CREATE INDEX IF NOT EXISTS idx_tx_items_name ON tx_items(user_id, name);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    type TEXT NOT NULL,                -- expense | income
    icon TEXT DEFAULT '📦',
    keywords TEXT DEFAULT '',          -- dipisah koma, dipakai auto-kategori
    UNIQUE(user_id, name, type)
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    type TEXT NOT NULL,                -- expense | income | transfer
    amount REAL NOT NULL,
    category_id INTEGER,
    account_id INTEGER,
    to_account_id INTEGER,
    date TEXT NOT NULL,                -- YYYY-MM-DD
    note TEXT DEFAULT '',
    merchant TEXT DEFAULT '',
    source TEXT DEFAULT 'manual',      -- manual | ocr | recurring | debt | goal
    receipt_path TEXT,
    image_hash TEXT,
    ref_no TEXT,                       -- no. referensi transfer / invoice
    raw_text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_tx_user_date ON transactions(user_id, date);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category_id INTEGER,               -- NULL = total semua pengeluaran
    amount REAL NOT NULL,
    UNIQUE(user_id, category_id)
);

CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    target REAL NOT NULL,
    saved REAL DEFAULT 0,
    deadline TEXT,
    done INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                -- hutang (saya berhutang) | piutang (orang berhutang ke saya)
    person TEXT NOT NULL,
    amount REAL NOT NULL,
    paid REAL DEFAULT 0,
    note TEXT DEFAULT '',
    due TEXT,
    settled INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS recurring (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    type TEXT NOT NULL,
    amount REAL NOT NULL,
    category_id INTEGER,
    account_id INTEGER,
    note TEXT DEFAULT '',
    freq TEXT NOT NULL,                -- harian | mingguan | bulanan | tahunan
    next_date TEXT NOT NULL,
    active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS bank_map (           -- bank terdeteksi di bukti -> dompet pilihan pengguna
    user_id INTEGER NOT NULL,
    bank TEXT NOT NULL,
    account_id INTEGER NOT NULL,
    PRIMARY KEY(user_id, bank)
);

CREATE TABLE IF NOT EXISTS merchant_map (
    user_id INTEGER NOT NULL,
    keyword TEXT NOT NULL,
    category_id INTEGER NOT NULL,
    hits INTEGER DEFAULT 1,
    PRIMARY KEY(user_id, keyword)
);
"""

DEFAULT_CATEGORIES = [
    # (nama, tipe, ikon, kata kunci)
    ("Makan & Minum", "expense", "🍜",
     "makan,minum,sarapan,lunch,dinner,makan siang,makan malam,nasi,bakso,mie,mi ayam,soto,sate,ayam,kopi,coffee,"
     "kafe,cafe,resto,restoran,warteg,warung,padang,gofood,grabfood,shopeefood,starbucks,janji jiwa,kopi kenangan,"
     "fore,mcd,mcdonald,kfc,burger,pizza,hokben,solaria,richeese,chatime,mixue,es teh,jajan,snack,cemilan,gorengan,"
     "roti,martabak,seblak,boba,teh,juice,jus,food,beverage,bakery,dimsum,geprek,pecel,gudeg,angkringan,"
     "carrisatsbn,carrisa tsbn,milo,kinder,hi lo,hilo,yeos,pronas,abon,kornet,corned,sarden,sardines,kecap,"
     "saos,saus,sambal,mayones,keju,cheese,yogurt,yakult,ultra milk,indomie,mie sedaap,mi instan,mie instan,"
     "biskuit,wafer,coklat,chocolate,permen,kacang,keripik,chitato,potato,oreo,pocari,le minerale,teh botol,"
     "coca cola,sprite,fanta,nescafe,good day,kapal api,la fonte,pasta,spaghetti,sosis,nugget,bango,sirup,"
     "marjan,frisian flag,dancow,bear brand,susu,cimory,sari roti,tango,beng beng,silverqueen,qtela,sup,sop,service charge,biaya layanan restoran"),
    ("Belanja Harian", "expense", "🛒",
     "belanja,indomaret,alfamart,alfamidi,superindo,hypermart,giant,transmart,lotte,carrefour,hero,sayur,"
     "beras,minyak,telur,gula,deterjen,detergen,rinso,so klin,soklin,attack,daia,downy,molto,pewangi,sunlight,mama lemon,sabun cuci,super pell,wipol,porstex,baygon,hit,stella,kantong plastik,plastic bag,plastic shop,tisu,tissue,paseo,galon,aqua,gas,lpg,pasar,"
     "groceries,grocery,supermarket,minimarket,toko,sembako"),
    ("Perawatan Diri", "expense", "🧴",
     "perawatan diri,sabun mandi,sabun,sampo,shampoo,odol,pasta gigi,sikat gigi,pepsodent,closeup,close up,"
     "sensodyne,ciptadent,lux,lifebuoy,dettol,giv,nuvo,shinzui,biore,gillette,gillet,cukur,foamy,"
     "sunsilk,pantene,clear,dove,emeron,head shoulders,deodoran,rexona,ponds,garnier,wardah,citra,vaseline,"
     "nivea,marina,skincare,kosmetik,lipstik,parfum,gatsby,conditioner,handbody,hand body,lotion,kapas,"
     "cotton bud,pembalut,softex,charm,laurier,salon,barbershop,perawatan wajah,perawatan rambut,perawatan kulit,perawatan kuku,facial,creambath,cat rambut,cat kuku,kutek"),
    ("Transportasi", "expense", "🚗",
     "bensin,pertamax,pertalite,solar,spbu,pertamina,shell,bp akr,vivo,parkir,tol,e-toll,etoll,gojek,goride,"
     "gocar,grab,grabbike,grabcar,maxim,ojek,ojol,taksi,taxi,bluebird,krl,commuter,mrt,lrt,transjakarta,"
     "busway,kereta,kai,tiket kereta,bus,angkot"),
    ("Tagihan & Utilitas", "expense", "💡",
     "listrik,pln,token,air,pdam,internet,wifi,indihome,biznet,first media,myrepublic,iconnet,pulsa,paket data,"
     "kuota,telkomsel,xl,indosat,im3,tri,smartfren,axis,bpjs,iuran,tagihan,cicilan,kredit,angsuran,ipl,"
     "netflix,spotify,youtube premium,disney,vidio,langganan,subscription,asuransi,premi"),
    ("Rumah", "expense", "🏠",
     "sewa,kontrakan,kos,kost,kosan,renovasi,perabot,furniture,ikea,informa,ace hardware,mr diy,tukang,"
     "listrik rumah,cat,semen,laundry,cuci"),
    ("Maintenance", "expense", "🔧",
     # umum
     "maintenance,maintenence,pemeliharaan,perawatan,perbaikan,reparasi,servis,service,sparepart,spare part,"
     "suku cadang,onderdil,"
     # kendaraan
     "service motor,servis motor,service mobil,servis mobil,bengkel,ganti oli,oli,tune up,spooring,balancing,"
     "ban,ganti ban,tambal ban,aki,ganti aki,kampas rem,minyak rem,busi,rantai motor,gear set,filter udara,"
     "radiator,shockbreaker,kaki kaki,ketok magic,body repair,poles mobil,"
     # elektronik & peralatan
     "servis ac,service ac,cuci ac,isi freon,freon,servis kulkas,servis mesin cuci,servis tv,servis laptop,"
     "service laptop,servis hp,service hp,ganti lcd,ganti baterai,cat mobil,cat motor,cuci motor,cuci mobil,salon mobil"),
    ("Kesehatan", "expense", "💊",
     "obat,apotek,apotik,kimia farma,k24,century,guardian,dokter,klinik,rumah sakit,rs,puskesmas,vitamin,"
     "halodoc,alodokter,periksa,lab,gigi,kacamata,optik,betadine,hansaplast,minyak kayu putih,tolak angin,antangin,promag,paracetamol,panadol,bodrex,mixagrip"),
    ("Pendidikan", "expense", "📚",
     "sekolah,spp,kuliah,ukt,kursus,les,buku,gramedia,alat tulis,atk,seminar,pelatihan,course,udemy,training"),
    ("Keluarga & Anak", "expense", "👨‍👩‍👧",
     "anak,susu anak,popok,pampers,diaper,mainan,orang tua,ortu,kirim ortu,istri,suami,keluarga,uang saku,promina,sun bubur,cerelac,milna,bubur bayi"),
    ("Hiburan & Gaya Hidup", "expense", "🎮",
     "nonton,bioskop,xxi,cgv,cinepolis,game,steam,top up game,diamond,liburan,wisata,hotel,traveloka,tiket.com,"
     "konser,karaoke,gym,fitness,hobi,potong rambut,barbershop,salon,skincare,kosmetik,baju,pakaian,sepatu,"
     "shopee,tokopedia,lazada,blibli,tiktok shop,zalora,uniqlo,h&m,erigo"),
    ("Sosial & Donasi", "expense", "🤲",
     "sedekah,infaq,infak,zakat,donasi,sumbangan,kondangan,kado,hadiah,amplop,arisan,kolekte,persembahan,perpuluhan,"
     "ultah,ulang tahun,wedding,weeding,nikahan,pernikahan,resepsi,lamaran,duka,berduka,takziah,melayat,lelayu,"
     "karangan bunga,bunga papan,bunga duka,bunga ucapan,parsel,hampers"),
    ("Biaya Admin", "expense", "🏦",
     "admin,adm,biaya adm,biaya admin,biaya transfer,fee,materai,meterai,potongan,pajak,denda,maintenance kartu,biaya kartu,iuran kartu"),
    ("Hutang & Piutang", "expense", "🤝", "bayar hutang,cicil hutang,pinjaman,pinjam,paylater,kredivo,akulaku,spaylater"),
    ("Lainnya", "expense", "📦", ""),
    ("Gaji", "income", "💼", "gaji,salary,payroll,upah,thr,lembur,insentif"),
    ("Bonus", "income", "🎁", "bonus,komisi,reward,cashback,hadiah,angpao"),
    ("Usaha / Jualan", "income", "🏪", "jualan,penjualan,omzet,usaha,dagang,order,pesanan,customer,pelanggan"),
    ("Freelance", "income", "🧑‍💻", "freelance,proyek,project,fee jasa,honor,honorarium,jasa"),
    ("Investasi", "income", "📈", "dividen,bunga,deposito,return,profit,kupon,sbn,reksadana,saham"),
    ("Transfer Masuk", "income", "📥", "transfer masuk,terima,dikirim,kiriman,dari"),
    ("Hutang & Piutang", "income", "🤝", "pelunasan,bayar utang,kembalikan pinjaman,dapat pinjaman"),
    ("Pemasukan Lain", "income", "💰", ""),
]

DEFAULT_ACCOUNTS = [("Tunai", "cash")]


class DB:
    def __init__(self, path: Path | str | None = None):
        self.path = str(path or config.DB_PATH)
        from .tgbackup import apply_pending

        apply_pending(self.path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, detect_types=0)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(transactions)")}
        if "entered_by" not in cols:  # siapa yang mencatat (buku bersama)
            self.conn.execute("ALTER TABLE transactions ADD COLUMN entered_by INTEGER")
            self.conn.commit()
        self._migrate_v2()
        self._migrate_v3()
        self._migrate_v4()
        self._sync_default_keywords()

    def _migrate_v2(self):
        """Sekali jalan: kategori bawaan baru (Perawatan Diri) untuk pengguna lama + pindahkan kata kunci
        perawatan diri (sabun, sampo, odol, pasta gigi) dari Belanja Harian."""
        try:
            if self.conn.execute("PRAGMA user_version").fetchone()[0] >= 2:
                return
            with self.lock:
                owners = [r[0] for r in self.conn.execute(
                    "SELECT DISTINCT user_id FROM categories WHERE type='expense'").fetchall()]
                new = [(n, t, ic, kw) for n, t, ic, kw in DEFAULT_CATEGORIES if n == "Perawatan Diri"]
                for uid in owners:
                    for n, t, ic, kw in new:
                        self.conn.execute("INSERT OR IGNORE INTO categories(user_id,name,type,icon,keywords) "
                                          "VALUES(?,?,?,?,?)", (uid, n, t, ic, kw))
                moved = {"sabun", "sampo", "shampoo", "odol", "pasta gigi"}
                for r in self.conn.execute("SELECT id, keywords FROM categories WHERE name='Belanja Harian' "
                                           "AND type='expense'").fetchall():
                    kws = [k for k in (r["keywords"] or "").split(",") if k and k.strip() not in moved]
                    self.conn.execute("UPDATE categories SET keywords=? WHERE id=?", (",".join(kws), r["id"]))
                self.conn.execute("PRAGMA user_version=2")
                self.conn.commit()
        except sqlite3.Error:
            pass

    def _migrate_v3(self):
        """Sekali jalan: kategori bawaan baru Maintenance (servis kendaraan, elektronik & peralatan; bukan rumah) untuk
        pengguna lama + pindahkan kata kunci servis kendaraan dari Transportasi. Urusan rumah tetap di Rumah."""
        try:
            if self.conn.execute("PRAGMA user_version").fetchone()[0] >= 3:
                return
            with self.lock:
                owners = [r[0] for r in self.conn.execute(
                    "SELECT DISTINCT user_id FROM categories WHERE type='expense'").fetchall()]
                new = [(n, t, ic, kw) for n, t, ic, kw in DEFAULT_CATEGORIES if n == "Maintenance"]
                for uid in owners:
                    for n, t, ic, kw in new:
                        self.conn.execute("INSERT OR IGNORE INTO categories(user_id,name,type,icon,keywords) "
                                          "VALUES(?,?,?,?,?)", (uid, n, t, ic, kw))
                moves = {"Transportasi": {"service motor", "servis motor", "ganti oli", "oli", "bengkel", "ban"}}
                for cat, moved in moves.items():
                    for r in self.conn.execute("SELECT id, keywords FROM categories WHERE name=? AND type='expense'",
                                               (cat,)).fetchall():
                        kws = [k for k in (r["keywords"] or "").split(",") if k and k.strip() not in moved]
                        self.conn.execute("UPDATE categories SET keywords=? WHERE id=?", (",".join(kws), r["id"]))
                self.conn.execute("PRAGMA user_version=3")
                self.conn.commit()
        except sqlite3.Error:
            pass

    def _migrate_v4(self):
        """Sekali jalan: kategori Rumah kembali ke kata kunci semula (aturan rumah kini di categorizer)."""
        try:
            if self.conn.execute("PRAGMA user_version").fetchone()[0] >= 4:
                return
            with self.lock:
                moved = {"perbaikan rumah", "perawatan rumah", "servis rumah", "service rumah"}
                for r in self.conn.execute("SELECT id, keywords FROM categories WHERE name='Rumah' "
                                           "AND type='expense'").fetchall():
                    kws = [k for k in (r["keywords"] or "").split(",") if k and k.strip() not in moved]
                    self.conn.execute("UPDATE categories SET keywords=? WHERE id=?", (",".join(kws), r["id"]))
                self.conn.execute("PRAGMA user_version=4")
                self.conn.commit()
        except sqlite3.Error:
            pass

    def _sync_default_keywords(self):
        """Tambahkan kata kunci bawaan yang BARU (belum pernah ditawarkan) ke kategori bawaan pengguna.
        Kata kunci bawaan yang sudah pernah ditawarkan lalu dihapus pengguna tidak dikembalikan."""
        try:
            with self.lock:
                self.conn.execute("CREATE TABLE IF NOT EXISTS default_kw_offered("
                                  "category_id INTEGER NOT NULL, keyword TEXT NOT NULL, "
                                  "PRIMARY KEY(category_id, keyword))")
                rows = self.conn.execute("SELECT id, name, type, keywords FROM categories").fetchall()
                defaults = {(n, t): kw for n, t, _, kw in DEFAULT_CATEGORIES}
                for r in rows:
                    kw = defaults.get((r["name"], r["type"]))
                    if not kw:
                        continue
                    offered = {x[0] for x in self.conn.execute(
                        "SELECT keyword FROM default_kw_offered WHERE category_id=?", (r["id"],))}
                    have = [k for k in (r["keywords"] or "").split(",") if k]
                    new = [k for k in kw.split(",") if k and k not in offered]
                    add = [k for k in new if k not in have]
                    if add:
                        self.conn.execute("UPDATE categories SET keywords=? WHERE id=?", (",".join(have + add), r["id"]))
                    self.conn.executemany("INSERT OR IGNORE INTO default_kw_offered(category_id, keyword) VALUES(?,?)",
                                          [(r["id"], k) for k in new])
                self.conn.commit()
        except sqlite3.Error:
            pass

    @contextmanager
    def tx(self):
        with self.lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def q(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def q1(self, sql: str, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchone()

    def run(self, sql: str, params=()) -> int:
        with self.tx() as c:
            cur = c.execute(sql, params)
            return cur.lastrowid

    # ------------------------------------------------------------ users
    def ensure_user(self, user_id: int, name: str, chat_id: int | None, with_defaults: bool = True) -> bool:
        """Buat user + data default bila belum ada. Return True jika user baru.

        with_defaults=False: anggota buku bersama (kategori & dompet memakai milik pemilik buku)."""
        row = self.q1("SELECT id FROM users WHERE id=?", (user_id,))
        if row:
            if chat_id is not None:
                self.run("UPDATE users SET name=?, chat_id=? WHERE id=?", (name, chat_id, user_id))
            return False
        with self.tx() as c:
            c.execute("INSERT INTO users(id,name,chat_id) VALUES(?,?,?)", (user_id, name, chat_id))
            if not with_defaults:
                return True
            for n, t, ic, kw in DEFAULT_CATEGORIES:
                cur = c.execute(
                    "INSERT OR IGNORE INTO categories(user_id,name,type,icon,keywords) VALUES(?,?,?,?,?)",
                    (user_id, n, t, ic, kw),
                )
                if cur.rowcount:   # kata kunci bawaan dicatat sudah ditawarkan (hapusan pengguna tidak dikembalikan)
                    c.executemany("INSERT OR IGNORE INTO default_kw_offered(category_id, keyword) VALUES(?,?)",
                                  [(cur.lastrowid, k) for k in kw.split(",") if k])
            for n, k in DEFAULT_ACCOUNTS:
                cur = c.execute("INSERT OR IGNORE INTO accounts(user_id,name,kind) VALUES(?,?,?)", (user_id, n, k))
                c.execute("UPDATE users SET default_account_id=? WHERE id=?", (cur.lastrowid, user_id))
        return True

    def user(self, user_id: int):
        return self.q1("SELECT * FROM users WHERE id=?", (user_id,))

    def all_users(self):
        return self.q("SELECT * FROM users")

    def set_reminder(self, user_id: int, on: bool):
        self.run("UPDATE users SET reminder_on=? WHERE id=?", (int(on), user_id))

    # ------------------------------------------------------------ accounts
    def accounts(self, user_id: int, include_archived=False):
        sql = "SELECT * FROM accounts WHERE user_id=?" + ("" if include_archived else " AND archived=0")
        return self.q(sql + " ORDER BY id", (user_id,))

    def account_by_name(self, user_id: int, name: str):
        name = name.strip().lower().replace("_", " ")
        rows = self.accounts(user_id)
        for r in rows:
            if r["name"].lower().replace("_", " ") == name:
                return r
        for r in rows:
            if r["name"].lower().startswith(name) or name in r["name"].lower():
                return r
        # kebalikannya: dompet "CIMB" cocok dengan nama terdeteksi "CIMB Niaga"
        for r in rows:
            n = r["name"].lower().replace("_", " ")
            if len(n) >= 3 and re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", name):
                return r
        return None

    def bank_account(self, user_id: int, bank: str):
        row = self.q1("""SELECT a.* FROM bank_map m JOIN accounts a ON a.id=m.account_id
                         WHERE m.user_id=? AND m.bank=? AND a.archived=0""", (user_id, bank))
        return row

    def remember_bank_account(self, user_id: int, bank: str, account_id: int):
        self.run("""INSERT INTO bank_map(user_id,bank,account_id) VALUES(?,?,?)
                    ON CONFLICT(user_id,bank) DO UPDATE SET account_id=excluded.account_id""",
                 (user_id, bank, account_id))

    def add_account(self, user_id: int, name: str, kind: str = "bank", initial: float = 0) -> int:
        existing = self.q1("SELECT id FROM accounts WHERE user_id=? AND lower(name)=lower(?)", (user_id, name))
        if existing:
            self.run("UPDATE accounts SET archived=0, initial_balance=?, kind=? WHERE id=?",
                     (initial, kind, existing["id"]))
            return existing["id"]
        return self.run("INSERT INTO accounts(user_id,name,kind,initial_balance) VALUES(?,?,?,?)",
                        (user_id, name, kind, initial))

    def archive_account(self, account_id: int):
        self.run("UPDATE accounts SET archived=1 WHERE id=?", (account_id,))

    def set_default_account(self, user_id: int, account_id: int):
        self.run("UPDATE users SET default_account_id=? WHERE id=?", (account_id, user_id))

    def default_account(self, user_id: int):
        u = self.user(user_id)
        if u and u["default_account_id"]:
            acc = self.q1("SELECT * FROM accounts WHERE id=? AND archived=0", (u["default_account_id"],))
            if acc:
                return acc
        accs = self.accounts(user_id)
        return accs[0] if accs else None

    def balance(self, account_id: int, until: date | None = None) -> float:
        acc = self.q1("SELECT initial_balance FROM accounts WHERE id=?", (account_id,))
        if not acc:
            return 0.0
        cond, params = "", [account_id]
        if until:
            cond = " AND date<=?"
            params.append(until.isoformat())
        inc = self.q1(f"SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE account_id=? AND type='income'{cond}", params)["s"]
        exp = self.q1(f"SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE account_id=? AND type IN ('expense','transfer'){cond}", params)["s"]
        tin = self.q1(f"SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE to_account_id=? AND type='transfer'{cond}", params)["s"]
        return acc["initial_balance"] + inc - exp + tin

    def total_balance(self, user_id: int) -> float:
        return sum(self.balance(a["id"]) for a in self.accounts(user_id))

    # ------------------------------------------------------------ categories
    def categories(self, user_id: int, type_: str | None = None):
        if type_:
            return self.q("SELECT * FROM categories WHERE user_id=? AND type=? ORDER BY id", (user_id, type_))
        return self.q("SELECT * FROM categories WHERE user_id=? ORDER BY type, id", (user_id,))

    def category(self, cat_id: int):
        return self.q1("SELECT * FROM categories WHERE id=?", (cat_id,))

    def category_by_name(self, user_id: int, name: str, type_: str | None = None):
        name = name.strip().lower()
        for r in self.categories(user_id, type_):
            if r["name"].lower() == name:
                return r
        for r in self.categories(user_id, type_):
            if r["name"].lower().startswith(name) or name in r["name"].lower():
                return r
        return None

    def fallback_category(self, user_id: int, type_: str):
        name = "Lainnya" if type_ == "expense" else "Pemasukan Lain"
        return self.category_by_name(user_id, name, type_) or self.categories(user_id, type_)[-1]

    def add_category(self, user_id: int, name: str, type_: str, icon: str = "📦", keywords: str = "") -> int:
        return self.run(
            "INSERT OR REPLACE INTO categories(user_id,name,type,icon,keywords) VALUES(?,?,?,?,?)",
            (user_id, name, type_, icon, keywords),
        )

    def add_keywords(self, cat_id: int, words: list[str]):
        cat = self.category(cat_id)
        kws = [k for k in (cat["keywords"] or "").split(",") if k]
        for w in words:
            w = w.strip().lower()
            if w and w not in kws:
                kws.append(w)
        self.run("UPDATE categories SET keywords=? WHERE id=?", (",".join(kws), cat_id))

    # ------------------------------------------------------------ merchant learning
    def learn(self, user_id: int, keyword: str, category_id: int):
        keyword = keyword.strip().lower()[:60]
        if len(keyword) < 3:
            return
        self.run(
            """INSERT INTO merchant_map(user_id,keyword,category_id) VALUES(?,?,?)
               ON CONFLICT(user_id,keyword) DO UPDATE SET category_id=excluded.category_id, hits=hits+1""",
            (user_id, keyword, category_id),
        )

    def learned(self, user_id: int):
        return self.q("SELECT * FROM merchant_map WHERE user_id=? ORDER BY hits DESC", (user_id,))

    # ------------------------------------------------------------ transactions
    def add_tx(self, user_id: int, type_: str, amount: float, *, category_id=None, account_id=None,
               to_account_id=None, date_: date | None = None, note="", merchant="", source="manual",
               receipt_path=None, image_hash=None, ref_no=None, raw_text=None, entered_by=None) -> int:
        from .book import ACTOR
        from .utils import today

        d = (date_ or today()).isoformat()
        return self.run(
            """INSERT INTO transactions(user_id,type,amount,category_id,account_id,to_account_id,date,note,
               merchant,source,receipt_path,image_hash,ref_no,raw_text,entered_by)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (user_id, type_, abs(amount), category_id, account_id, to_account_id, d, note, merchant, source,
             receipt_path, image_hash, ref_no, raw_text, entered_by if entered_by is not None else ACTOR.get()),
        )

    def get_tx(self, tx_id: int, user_id: int | None = None):
        sql = """SELECT t.*, c.name cat_name, c.icon cat_icon, a.name acc_name, b.name to_acc_name,
                        CASE WHEN t.entered_by IS NOT NULL AND t.entered_by != t.user_id THEN ub.name END by_name
                 FROM transactions t
                 LEFT JOIN categories c ON c.id=t.category_id
                 LEFT JOIN accounts a ON a.id=t.account_id
                 LEFT JOIN accounts b ON b.id=t.to_account_id
                 LEFT JOIN users ub ON ub.id=t.entered_by
                 WHERE t.id=?"""
        params = [tx_id]
        if user_id is not None:
            sql += " AND t.user_id=?"
            params.append(user_id)
        return self.q1(sql, params)

    def update_tx(self, tx_id: int, **fields):
        if not fields:
            return
        if "date" in fields and isinstance(fields["date"], date):
            fields["date"] = fields["date"].isoformat()
        cols = ", ".join(f"{k}=?" for k in fields)
        self.run(f"UPDATE transactions SET {cols} WHERE id=?", (*fields.values(), tx_id))

    # ------------------------------------------------------------ rincian barang (struk)
    def add_items(self, tx_id: int, user_id: int, items) -> int:
        """items: [(nama, nominal) | (nama, nominal, category_id)]. Jumlah dari akhiran "×2" pada nama."""
        rows = []
        for it in items or []:
            name, amount = str(it[0]).strip(), float(it[1] or 0)
            if not name or amount <= 0:
                continue
            cat = it[2] if len(it) > 2 else None
            qty = 1.0
            m = re.search(r"\s*×\s*(\d+(?:[.,]\d+)?)\s*$", name)
            if m:
                qty = float(m.group(1).replace(",", "."))
                name = name[: m.start()].strip()
            rows.append((tx_id, user_id, name[:60], qty, amount, cat))
        if rows:
            with self.tx() as c:
                c.executemany("INSERT INTO tx_items(tx_id,user_id,name,qty,amount,category_id) VALUES(?,?,?,?,?,?)", rows)
        return len(rows)

    def tx_items(self, tx_id: int, user_id: int):
        return self.q("SELECT * FROM tx_items WHERE tx_id=? AND user_id=? ORDER BY id", (tx_id, user_id))

    def item_count(self, tx_id: int) -> int:
        return self.q1("SELECT COUNT(*) n FROM tx_items WHERE tx_id=?", (tx_id,))["n"]

    def delete_tx(self, tx_id: int, user_id: int) -> bool:
        with self.tx() as c:
            c.execute("DELETE FROM tx_items WHERE tx_id=? AND user_id=?", (tx_id, user_id))
            cur = c.execute("DELETE FROM transactions WHERE id=? AND user_id=?", (tx_id, user_id))
            return cur.rowcount > 0

    def last_tx(self, user_id: int):
        return self.q1("SELECT id FROM transactions WHERE user_id=? ORDER BY id DESC LIMIT 1", (user_id,))

    def list_tx(self, user_id: int, start: date | None = None, end: date | None = None, limit: int = 20,
                offset: int = 0, search: str | None = None, type_: str | None = None,
                category_id: int | None = None, account_id: int | None = None):
        sql = """SELECT t.*, c.name cat_name, c.icon cat_icon, a.name acc_name, b.name to_acc_name,
                        CASE WHEN t.entered_by IS NOT NULL AND t.entered_by != t.user_id THEN ub.name END by_name
                 FROM transactions t
                 LEFT JOIN categories c ON c.id=t.category_id
                 LEFT JOIN accounts a ON a.id=t.account_id
                 LEFT JOIN accounts b ON b.id=t.to_account_id
                 LEFT JOIN users ub ON ub.id=t.entered_by
                 WHERE t.user_id=?"""
        p: list = [user_id]
        if start:
            sql += " AND t.date>=?"; p.append(start.isoformat())
        if end:
            sql += " AND t.date<=?"; p.append(end.isoformat())
        if search:
            sql += " AND (t.note LIKE ? OR t.merchant LIKE ? OR c.name LIKE ? OR t.ref_no LIKE ?)"
            like = f"%{search}%"
            p += [like, like, like, like]
        if type_:
            sql += " AND t.type=?"; p.append(type_)
        if category_id:
            sql += " AND t.category_id=?"; p.append(category_id)
        if account_id:
            sql += " AND (t.account_id=? OR t.to_account_id=?)"; p += [account_id, account_id]
        sql += " ORDER BY t.date DESC, t.id DESC"
        if limit:
            sql += " LIMIT ? OFFSET ?"; p += [limit, offset]
        return self.q(sql, p)

    def recent_tx(self, user_id: int, limit: int = 8, offset: int = 0, type_: str | None = None):
        """Transaksi yang paling baru DICATAT (urut id), bukan urut tanggal transaksi."""
        sql = """SELECT t.*, c.name cat_name, c.icon cat_icon, a.name acc_name, b.name to_acc_name,
                        CASE WHEN t.entered_by IS NOT NULL AND t.entered_by != t.user_id THEN ub.name END by_name,
                        (SELECT COUNT(*) FROM tx_items i WHERE i.tx_id=t.id) n_items
                 FROM transactions t
                 LEFT JOIN categories c ON c.id=t.category_id
                 LEFT JOIN accounts a ON a.id=t.account_id
                 LEFT JOIN accounts b ON b.id=t.to_account_id
                 LEFT JOIN users ub ON ub.id=t.entered_by
                 WHERE t.user_id=?"""
        p: list = [user_id]
        if type_:
            sql += " AND t.type=?"; p.append(type_)
        sql += " ORDER BY t.id DESC LIMIT ? OFFSET ?"
        p += [limit, offset]
        return self.q(sql, p)

    def find_duplicate(self, user_id: int, amount: float, d: date, image_hash: str | None = None,
                       ref_no: str | None = None):
        if image_hash:
            r = self.q1("SELECT id FROM transactions WHERE user_id=? AND image_hash=?", (user_id, image_hash))
            if r:
                return r
        if ref_no:
            r = self.q1("SELECT id FROM transactions WHERE user_id=? AND ref_no=?", (user_id, ref_no))
            if r:
                return r
        return self.q1(
            "SELECT id FROM transactions WHERE user_id=? AND amount=? AND date=? AND source='ocr'",
            (user_id, abs(amount), d.isoformat()),
        )

    def totals(self, user_id: int, start: date, end: date) -> dict:
        rows = self.q(
            """SELECT type, COALESCE(SUM(amount),0) s, COUNT(*) n FROM transactions
               WHERE user_id=? AND date BETWEEN ? AND ? GROUP BY type""",
            (user_id, start.isoformat(), end.isoformat()),
        )
        res = {"income": 0.0, "expense": 0.0, "transfer": 0.0, "count": 0}
        for r in rows:
            res[r["type"]] = r["s"]
            res["count"] += r["n"]
        return res

    def by_category(self, user_id: int, start: date, end: date, type_: str = "expense"):
        return self.q(
            """SELECT c.id, COALESCE(c.name,'Tanpa kategori') name, COALESCE(c.icon,'❔') icon,
                      SUM(t.amount) total, COUNT(*) n
               FROM transactions t LEFT JOIN categories c ON c.id=t.category_id
               WHERE t.user_id=? AND t.type=? AND t.date BETWEEN ? AND ?
               GROUP BY c.id ORDER BY total DESC""",
            (user_id, type_, start.isoformat(), end.isoformat()),
        )

    def daily_series(self, user_id: int, start: date, end: date):
        return self.q(
            """SELECT date, type, SUM(amount) total FROM transactions
               WHERE user_id=? AND date BETWEEN ? AND ? AND type IN ('income','expense')
               GROUP BY date, type ORDER BY date""",
            (user_id, start.isoformat(), end.isoformat()),
        )

    def monthly_series(self, user_id: int, months: int = 6):
        return self.q(
            """SELECT substr(date,1,7) ym, type, SUM(amount) total FROM transactions
               WHERE user_id=? AND type IN ('income','expense') AND date>=date('now', ?)
               GROUP BY ym, type ORDER BY ym""",
            (user_id, f"-{months} months"),
        )

    def top_merchants(self, user_id: int, start: date, end: date, limit=5):
        return self.q(
            """SELECT COALESCE(NULLIF(merchant,''), note) m, SUM(amount) total, COUNT(*) n
               FROM transactions WHERE user_id=? AND type='expense' AND date BETWEEN ? AND ?
               GROUP BY lower(m) ORDER BY total DESC LIMIT ?""",
            (user_id, start.isoformat(), end.isoformat(), limit),
        )

    def days_with_tx(self, user_id: int, d: date) -> int:
        return self.q1("SELECT COUNT(*) n FROM transactions WHERE user_id=? AND date=?",
                       (user_id, d.isoformat()))["n"]

    # ------------------------------------------------------------ budgets
    def set_budget(self, user_id: int, category_id: int | None, amount: float):
        existing = self.q1(
            "SELECT id FROM budgets WHERE user_id=? AND category_id IS ?", (user_id, category_id)
        )
        if existing:
            self.run("UPDATE budgets SET amount=? WHERE id=?", (amount, existing["id"]))
        else:
            self.run("INSERT INTO budgets(user_id,category_id,amount) VALUES(?,?,?)", (user_id, category_id, amount))

    def delete_budget(self, user_id: int, category_id: int | None):
        self.run("DELETE FROM budgets WHERE user_id=? AND category_id IS ?", (user_id, category_id))

    def budgets(self, user_id: int):
        return self.q(
            """SELECT b.*, c.name cat_name, c.icon cat_icon FROM budgets b
               LEFT JOIN categories c ON c.id=b.category_id WHERE b.user_id=?
               ORDER BY b.category_id IS NOT NULL, c.name""",
            (user_id,),
        )

    def spent(self, user_id: int, start: date, end: date, category_id: int | None = None) -> float:
        sql = "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='expense' AND date BETWEEN ? AND ?"
        p = [user_id, start.isoformat(), end.isoformat()]
        if category_id:
            sql += " AND category_id=?"
            p.append(category_id)
        return self.q1(sql, p)["s"]

    # ------------------------------------------------------------ goals
    def add_goal(self, user_id: int, name: str, target: float, deadline: date | None = None) -> int:
        return self.run("INSERT INTO goals(user_id,name,target,deadline) VALUES(?,?,?,?)",
                        (user_id, name, target, deadline.isoformat() if deadline else None))

    def goals(self, user_id: int, include_done=False):
        return self.q("SELECT * FROM goals WHERE user_id=?" + ("" if include_done else " AND done=0") + " ORDER BY id",
                      (user_id,))

    def goal(self, goal_id: int, user_id: int):
        return self.q1("SELECT * FROM goals WHERE id=? AND user_id=?", (goal_id, user_id))

    def goal_add(self, goal_id: int, amount: float):
        self.run("UPDATE goals SET saved=saved+? WHERE id=?", (amount, goal_id))
        self.run("UPDATE goals SET done=1 WHERE id=? AND saved>=target", (goal_id,))

    def delete_goal(self, goal_id: int, user_id: int):
        self.run("DELETE FROM goals WHERE id=? AND user_id=?", (goal_id, user_id))

    # ------------------------------------------------------------ debts
    def add_debt(self, user_id: int, kind: str, person: str, amount: float, note="", due: date | None = None) -> int:
        return self.run("INSERT INTO debts(user_id,kind,person,amount,note,due) VALUES(?,?,?,?,?,?)",
                        (user_id, kind, person, amount, note, due.isoformat() if due else None))

    def debts(self, user_id: int, include_settled=False):
        return self.q("SELECT * FROM debts WHERE user_id=?" + ("" if include_settled else " AND settled=0")
                      + " ORDER BY kind, due IS NULL, due, id", (user_id,))

    def debt(self, debt_id: int, user_id: int):
        return self.q1("SELECT * FROM debts WHERE id=? AND user_id=?", (debt_id, user_id))

    def pay_debt(self, debt_id: int, amount: float):
        self.run("UPDATE debts SET paid=paid+? WHERE id=?", (amount, debt_id))
        self.run("UPDATE debts SET settled=1 WHERE id=? AND paid>=amount", (debt_id,))

    def debts_due(self, user_id: int, until: date):
        return self.q("SELECT * FROM debts WHERE user_id=? AND settled=0 AND due IS NOT NULL AND due<=?",
                      (user_id, until.isoformat()))

    # ------------------------------------------------------------ recurring
    def add_recurring(self, user_id: int, type_: str, amount: float, category_id, account_id, note: str,
                      freq: str, next_date: date) -> int:
        return self.run(
            """INSERT INTO recurring(user_id,type,amount,category_id,account_id,note,freq,next_date)
               VALUES(?,?,?,?,?,?,?,?)""",
            (user_id, type_, amount, category_id, account_id, note, freq, next_date.isoformat()),
        )

    def recurring(self, user_id: int):
        return self.q(
            """SELECT r.*, c.name cat_name, c.icon cat_icon, a.name acc_name FROM recurring r
               LEFT JOIN categories c ON c.id=r.category_id LEFT JOIN accounts a ON a.id=r.account_id
               WHERE r.user_id=? AND r.active=1 ORDER BY next_date""",
            (user_id,),
        )

    def delete_recurring(self, rec_id: int, user_id: int):
        self.run("UPDATE recurring SET active=0 WHERE id=? AND user_id=?", (rec_id, user_id))

    def due_recurring(self, d: date):
        return self.q("SELECT * FROM recurring WHERE active=1 AND next_date<=?", (d.isoformat(),))

    def advance_recurring(self, rec_id: int, next_date: date):
        self.run("UPDATE recurring SET next_date=? WHERE id=?", (next_date.isoformat(), rec_id))


def next_occurrence(d: date, freq: str) -> date:
    if freq == "harian":
        return d + timedelta(days=1)
    if freq == "mingguan":
        return d + timedelta(weeks=1)
    if freq == "tahunan":
        try:
            return d.replace(year=d.year + 1)
        except ValueError:
            return d.replace(year=d.year + 1, day=28)
    # bulanan (jaga tanggal 29-31)
    y, m = (d.year, d.month + 1) if d.month < 12 else (d.year + 1, 1)
    import calendar

    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)
