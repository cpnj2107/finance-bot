"use strict";
// Aplikasi web Keuangan: login, navigasi, catat, scan, transaksi, dompet & budget.

const TYPE_LBL = { expense: "Pengeluaran", income: "Pemasukan", transfer: "Transfer" };
const KIND_LBL = { cash: "Tunai", bank: "Rekening bank", ewallet: "E-wallet", credit: "Kartu kredit" };
const DOC_LBL = { receipt: "Struk belanja", invoice: "Invoice / tagihan", transfer: "Bukti transfer" };

const App = {
  meta: null, view: null, dirty: { home: true, tx: true, more: true },

  // ------------------------------------------------------------ start & login
  async start() {
    try {
      this.meta = await api("/api/me");
    } catch (e) {
      if (e.status === 401) { this.showLogin(); return; }
      { $("#boot").innerHTML = `<p class="sub" style="padding:24px;text-align:center">Tidak bisa terhubung ke server.<br>${esc(e.message)}<br><br><button class="btn" id="retryBoot">Coba lagi</button></p>`;
        $("#retryBoot").addEventListener("click", () => location.reload()); }
      return;
    }
    $("#boot").hidden = true; $("#login").hidden = true; $("#app").hidden = false;
    this.applyMeta();
    this.route();
  },
  async showLogin() {
    $("#boot").hidden = true; $("#app").hidden = true; $("#login").hidden = false;
    ["#loginPass", "#loginStep1", "#loginStep2"].forEach(s => $(s).hidden = true); $("#loginMsg").textContent = ""; $("#loginTitle").textContent = "Masuk";
    let mode = "telegram";
    try { mode = (await api("/api/auth")).mode; } catch { /* pakai bawaan */ }
    if (mode === "passcode") {
      $("#loginSub").textContent = "Masukkan passcode kamu.";
      $("#loginPass").hidden = false; $("#passcode").value = ""; $("#passcode").focus();
    } else {
      $("#loginSub").textContent = "Bot akan mengirim kode 6 angka ke Telegram kamu. Tanpa password.";
      $("#loginStep1").hidden = false;
    }
  },
  async reloadMeta() { this.meta = await api("/api/me"); this.applyMeta(); },
  applyMeta() {
    const m = this.meta;
    $("#who").textContent = m.name ? "· " + m.name : "";
    $("#meName").textContent = m.name || `ID ${m.uid}`;
    $("#verTxt").textContent = m.version;
    $("#fCat").innerHTML = '<option value="">Semua kategori</option>' + catOptions(null, true);
    $("#fAcc").innerHTML = '<option value="">Semua dompet</option>' + activeAccounts().map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join("");
  },
  touch() { this.dirty = { home: true, tx: true, more: true }; this.reloadMeta().catch(() => {}); },

  // ------------------------------------------------------------ navigasi
  route() { this.show((location.hash || "#home").slice(1)); },
  show(v) {
    if (!$("#v-" + v)) v = "home";
    this.view = v;
    $$(".view").forEach(s => s.hidden = s.id !== "v-" + v);
    $$("#nav [data-view]").forEach(b => b.toggleAttribute("aria-current", b.dataset.view === v));
    if (v !== this._last) { this._last = v; window.scrollTo(0, 0); }
    if (v === "home" && this.dirty.home) { this.dirty.home = false; Dash.load(); }
    if (v === "tx" && this.dirty.tx) { this.dirty.tx = false; Tx.load(true); }
    if (v === "more") More.render();
    if (v === "add") Add.init();
  },
};

const activeAccounts = () => App.meta.accounts.filter(a => !a.archived);
function catOptions(type, grouped = false, sel = null) {
  const cats = App.meta.categories;
  const opt = c => `<option value="${c.id}" ${c.id === sel ? "selected" : ""}>${esc(c.icon)} ${esc(c.name)}</option>`;
  if (grouped) return ["expense", "income"].map(t => `<optgroup label="${TYPE_LBL[t]}">${cats.filter(c => c.type === t).map(opt).join("")}</optgroup>`).join("");
  return cats.filter(c => c.type === type).map(opt).join("");
}
function accOptions(sel, extra = "") {
  return extra + activeAccounts().map(a => `<option value="${a.id}" ${a.id === sel ? "selected" : ""}>${esc(a.icon)} ${esc(a.name)}</option>`).join("");
}

// ================================================================ formulir transaksi (dipakai ulang)
/**
 * mode: "add" | "edit" | "scan". d: data awal. onSubmit(payload, form) -> Promise.
 */
function txForm(form, d, { mode, onSubmit, onDelete, receiptId }) {
  d = Object.assign({ type: "expense", amount: null, note: "", category_id: null, date: todayISO(),
    account_id: App.meta.default_account_id, to_account_id: null }, d || {});
  const origCat = d.category_id, origAcc = d.account_id;
  form.innerHTML = `
    <div class="typeseg" role="radiogroup" aria-label="Jenis transaksi">
      ${["expense", "income", "transfer"].map(t => `<label><input type="radio" name="type" value="${t}" ${d.type === t ? "checked" : ""}><span>${TYPE_LBL[t]}</span></label>`).join("")}
    </div>
    <label class="lbl">Nominal</label>
    <div class="amt"><span>Rp</span><input name="amount" inputmode="decimal" enterkeyhint="next" placeholder="0" required value="${fmtInput(d.amount)}" aria-label="Nominal"></div>
    <div class="amt-hint" aria-live="polite"></div>
    <label class="lbl">Keterangan</label>
    <input name="note" maxlength="200" value="${esc(d.note)}" placeholder="mis. makan siang, bensin, gaji">
    <div class="f-cat"><label class="lbl">Kategori</label><select name="category_id"></select></div>
    <div class="two">
      <div><label class="lbl f-acc-lbl">Dompet</label><select name="account_id"></select></div>
      <div class="f-to"><label class="lbl">Ke dompet</label><select name="to_account_id">${accOptions(d.to_account_id)}</select></div>
    </div>
    <label class="lbl">Tanggal</label>
    <input type="date" name="date" value="${esc(d.date)}" max="${todayISO()}">
    <p class="err" role="alert"></p>
    <div class="actions">
      <button type="submit" class="btn primary block">${mode === "edit" ? "Simpan perubahan" : "Simpan"}</button>
      ${receiptId ? `<button type="button" class="btn" data-act="receipt">Lihat bukti</button>` : ""}
      ${mode === "edit" ? `<button type="button" class="btn danger" data-act="delete">Hapus</button>` : ""}
    </div>`;
  const F = n => form.elements[n];
  const newAcc = d.account_id === "new" && d.new_account
    ? `<option value="new" selected>➕ Dompet baru: ${esc(d.new_account.name)} (${KIND_LBL[d.new_account.kind] || d.new_account.kind})</option>` : "";
  F("account_id").innerHTML = accOptions(d.account_id, newAcc);
  if (!F("to_account_id").value || +F("to_account_id").value === +F("account_id").value) {
    const other = activeAccounts().find(a => a.id !== +F("account_id").value); if (other && !d.to_account_id) F("to_account_id").value = other.id; }

  const fillCats = () => {
    const t = form.querySelector("[name=type]:checked").value;
    const cur = +F("category_id").value || d.category_id;
    const auto = mode === "add" ? `<option value="">✨ Otomatis dari keterangan</option>` : "";
    F("category_id").innerHTML = auto + catOptions(t, false, cur);
    if (mode !== "add" && !F("category_id").value) F("category_id").selectedIndex = 0;
    form.querySelector(".f-cat").hidden = t === "transfer";
    form.querySelector(".f-to").hidden = t !== "transfer";
    form.querySelector(".f-acc-lbl").textContent = t === "transfer" ? "Dari dompet" : t === "income" ? "Masuk ke dompet" : "Dari dompet";
    form.classList.toggle("is-income", t === "income");
  };
  fillCats();
  form.querySelectorAll("[name=type]").forEach(r => r.addEventListener("change", () => { d.category_id = null; fillCats(); }));

  const amt = F("amount"), hint = form.querySelector(".amt-hint");
  amt.addEventListener("input", () => { const v = parseAmt(amt.value);
    hint.textContent = v && /[a-z]/i.test(amt.value) ? "= " + fmtRpRaw(v) : ""; });
  amt.addEventListener("blur", () => { const v = parseAmt(amt.value); if (v) { amt.value = fmtInput(v); hint.textContent = ""; } });

  form.querySelector("[data-act=delete]")?.addEventListener("click", () => onDelete && onDelete());
  form.querySelector("[data-act=receipt]")?.addEventListener("click", () => Dash.showReceipt(receiptId));

  form.onsubmit = async e => {
    e.preventDefault();
    const err = form.querySelector(".err"); err.textContent = "";
    const type = form.querySelector("[name=type]:checked").value, amount = parseAmt(amt.value);
    if (!amount) { err.textContent = "Isi nominal yang benar, mis. 25000 atau 25rb."; amt.focus(); return; }
    const p = { type, amount, note: F("note").value.trim(), date: F("date").value || todayISO() };
    const acc = F("account_id").value;
    p.account_id = acc === "new" ? "new" : +acc;
    if (acc === "new") p.new_account = d.new_account;
    if (type === "transfer") {
      p.to_account_id = +F("to_account_id").value;
      if (p.to_account_id === p.account_id) { err.textContent = "Dompet asal dan tujuan tidak boleh sama."; return; }
    } else {
      const c = F("category_id").value; if (c) p.category_id = +c;
      p.learn = mode === "add" ? !!c : (!!c && +c !== origCat);
    }
    p.account_changed = acc !== String(origAcc);
    const btn = form.querySelector("[type=submit]"); btn.disabled = true;
    try { await onSubmit(p, form); }
    catch (ex) { err.textContent = ex.message; }
    finally { btn.disabled = false; }
  };
  return { focus: () => amt.focus() };
}

function savedToast(res, verb = "Tersimpan") {
  const t = res.tx, sign = t.type === "income" ? "+" : t.type === "expense" ? "−" : "";
  let msg = `✅ ${verb}: ${t.type === "transfer" ? "🔁 " + esc(t.account) + " → " + esc(t.to_account) : esc(t.icon || "") + " " + esc(t.category || "")} <b>${sign}${fmtRpRaw(t.amount)}</b>`;
  if (res.created_account) msg += `<br>Dompet baru dibuat: ${esc(res.created_account)}`;
  if (res.alert) msg += `<br>${esc(res.alert)}`;
  toast(msg, res.alert ? "warn" : "ok");
}

// ================================================================ CATAT
const Add = {
  ready: false,
  init() {
    if (this.ready) return; this.ready = true;
    this.form(); this.quick();
  },
  form(keep) {
    const f = txForm($("#addForm"), keep, { mode: "add", onSubmit: async p => {
      const res = await api("/api/tx", { method: "POST", body: p });
      savedToast(res); App.touch();
      this.form({ type: p.type, account_id: p.account_id === "new" ? null : p.account_id, date: p.date });
    } });
    if (!keep && matchMedia("(min-width:821px)").matches) f.focus();
  },
  quick() {
    const ta = $("#quickText"), prev = $("#quickPreview"), btn = $("#quickSave");
    let deb, seq = 0;
    const preview = async () => {
      const text = ta.value.trim(), my = ++seq;
      if (!text) { prev.innerHTML = ""; btn.disabled = true; return; }
      try {
        const r = await api("/api/quick", { method: "POST", body: { text } });
        if (my !== seq) return;
        prev.innerHTML = r.items.map(i => `<div class="qi"><span>${i.type === "transfer" ? "Pindah dana, " + esc(i.account) + " ke " + esc(i.to_account) : esc(i.category) + ", " + esc(i.account)}<small>${esc(i.note)}, ${fmtDate(i.date)}</small></span>
          <b class="num ${i.type === "income" ? "inc" : ""}">${i.type === "income" ? "+" : i.type === "expense" ? "−" : ""}${fmtRpRaw(i.amount)}</b></div>`).join("");
        btn.disabled = false; btn.textContent = r.items.length > 1 ? `Simpan ${r.items.length} transaksi` : "Simpan";
      } catch (e) { if (my === seq) { prev.innerHTML = `<div class="qi muted">${esc(e.message)}</div>`; btn.disabled = true; } }
    };
    ta.addEventListener("input", () => { clearTimeout(deb); deb = setTimeout(preview, 350); });
    $("#quickEx").addEventListener("click", e => { const b = e.target.closest(".ex"); if (!b) return;
      ta.value = b.textContent; ta.focus(); ta.dispatchEvent(new Event("input")); });
    ta.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !btn.disabled) { e.preventDefault(); $("#quickForm").requestSubmit(); } });
    $("#quickForm").addEventListener("submit", async e => {
      e.preventDefault(); if (btn.disabled) return; btn.disabled = true;
      try {
        const r = await api("/api/quick", { method: "POST", body: { text: ta.value, save: true } });
        toast(`✅ ${r.saved.length} transaksi tersimpan`, "ok"); ta.value = ""; prev.innerHTML = ""; App.touch();
      } catch (ex) { toast("❌ " + esc(ex.message), "err"); btn.disabled = false; }
    });
  },
};

// ================================================================ SCAN
const Scan = {
  objUrl: null,
  init() {
    ["#scanCam", "#scanFile"].forEach(s => $(s).addEventListener("change", e => { const f = e.target.files[0]; e.target.value = ""; if (f) this.run(f); }));
  },
  stage(which) { $("#scanPick").hidden = which !== "pick"; $("#scanBusy").hidden = which !== "busy"; $("#scanResult").hidden = which !== "result"; },
  async prepare(file) {
    if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) return { blob: file, type: "application/pdf" };
    // perkecil foto besar di HP agar unggah cepat (tetap cukup tajam untuk OCR)
    try {
      const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
      const MAX = 2200, scale = Math.min(1, MAX / Math.max(bmp.width, bmp.height));
      if (scale === 1 && file.size < 2.5e6 && /jpe?g|png|webp/.test(file.type)) return { blob: file, type: file.type };
      const c = document.createElement("canvas"); c.width = Math.round(bmp.width * scale); c.height = Math.round(bmp.height * scale);
      c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
      const blob = await new Promise(r => c.toBlob(r, "image/jpeg", 0.9));
      return { blob, type: "image/jpeg" };
    } catch { return { blob: file, type: file.type || "application/octet-stream" }; }
  },
  upload(blob, type, name) {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open("POST", "/api/scan?name=" + encodeURIComponent(name.slice(0, 80)));
      x.setRequestHeader("X-Requested-With", "fetch"); x.setRequestHeader("Content-Type", type);
      x.upload.onprogress = e => { if (e.lengthComputable) $("#scanProg").style.width = (e.loaded / e.total * 60) + "%"; };
      x.upload.onload = () => { $("#scanStage").textContent = "Membaca dokumen…"; $("#scanProg").classList.add("indet"); };
      x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch { /* */ }
        if (x.status === 401) { App.showLogin(); return reject(new Error("Sesi berakhir")); }
        x.status < 300 ? resolve(j) : reject(new Error(j.error || "Gagal (" + x.status + ")")); };
      x.onerror = () => reject(new Error("Koneksi terputus saat mengunggah"));
      x.timeout = 120000; x.ontimeout = () => reject(new Error("Waktu habis. Coba foto dengan ukuran lebih kecil."));
      x.send(blob);
    });
  },
  async run(file) {
    this.stage("busy"); $("#scanStage").textContent = "Mengunggah…"; $("#scanProg").style.width = "0"; $("#scanProg").classList.remove("indet");
    try {
      const { blob, type } = await this.prepare(file);
      const r = await this.upload(blob, type, file.name || "foto.jpg");
      if (this.objUrl) URL.revokeObjectURL(this.objUrl);
      this.objUrl = type.startsWith("image/") ? URL.createObjectURL(blob) : null;
      this.show(r);
    } catch (e) {
      this.stage("pick"); toast("❌ " + esc(e.message), "err");
    }
  },
  show(r) {
    this.stage("result");
    $("#scanThumb").innerHTML = this.objUrl ? `<img src="${this.objUrl}" alt="Foto yang dipindai">` : `<div class="pdf">PDF</div>`;
    const conf = r.confidence >= .75 ? ["st-good", "Yakin"] : r.confidence >= .45 ? ["st-warn", "Cukup yakin"] : ["st-bad", "Kurang yakin, mohon cek"];
    const rows = [
      ["Jenis", DOC_LBL[r.doc_type] || r.doc_type],
      ["Pembacaan nominal", `<span class="${conf[0]}">${conf[1]}</span>`],
      r.bank && ["Bank / aplikasi", esc(r.bank)],
      r.merchant && [r.doc_type === "transfer" ? (r.draft.type === "income" ? "Pengirim" : "Penerima") : "Merchant", esc(r.merchant)],
      r.ref_no && ["No. referensi", esc(r.ref_no)],
      r.draft.fee && ["Biaya admin", fmtRpRaw(r.draft.fee) + " (dicatat terpisah)"],
      r.account_reason && ["Dompet", esc(r.account_reason)],
    ].filter(Boolean);
    const who = r.merchant ? `<div class="scan-who">${esc(r.merchant)}</div>` : "";
    $("#scanInfo").innerHTML = `<div class="scan-lbl">Terbaca dari ${esc((DOC_LBL[r.doc_type] || "dokumen").toLowerCase())}</div><div class="scan-amt num">${fmtRpRaw(r.draft.amount || 0)}</div>${who}` + (r.duplicate_of ? `<div class="warnbox">Sepertinya sudah pernah dicatat (transaksi #${r.duplicate_of}). Periksa dulu agar tidak dobel.</div>` : "") +
      `<dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>` +
      (r.items.length ? `<details><summary>${r.items.length} item terbaca</summary><table>${r.items.map(([n, v]) => `<tr><td>${esc(n)}</td><td class="r num">${fmtRpRaw(v)}</td></tr>`).join("")}</table></details>` : "") +
      (r.notes.length ? `<p class="hint">${r.notes.map(esc).join("<br>")}</p>` : "");
    if (r.alternatives && r.alternatives.length) {
      const box = document.createElement("div"); box.className = "warnbox altpick";
      box.innerHTML = "Angka total terbaca berbeda. Pilih yang sesuai struk: " +
        [r.draft.amount].concat(r.alternatives).map(a => `<button type="button" class="chip" data-amt="${a}">${fmtRpRaw(a)}</button>`).join(" ");
      box.addEventListener("click", e => {
        const b = e.target.closest("[data-amt]"); if (!b) return;
        const inp = $("#scanForm").elements.amount; inp.value = fmtInput(+b.dataset.amt);
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        box.querySelectorAll(".chip").forEach(c => c.classList.toggle("on", c === b));
      });
      $("#scanInfo").prepend(box);
    }
    $("#scanText").textContent = r.ocr_text || "";
    const d = Object.assign({}, r.draft);
    txForm($("#scanForm"), d, { mode: "scan", onSubmit: async p => {
      p.scan_id = r.scan_id; p.fee = r.draft.fee || 0;
      const res = await api("/api/tx", { method: "POST", body: p });
      savedToast(res); App.touch(); this.stage("pick");
    } });
    const actions = $("#scanForm .actions");
    const again = document.createElement("button"); again.type = "button"; again.className = "btn"; again.textContent = "Scan ulang";
    again.addEventListener("click", () => this.stage("pick")); actions.appendChild(again);
  },
};

// ================================================================ TRANSAKSI
const Tx = {
  rows: [], page: 0, more: false,
  params() {
    const f = { period: $("#fPeriod").value, page: this.page, q: $("#fQ").value.trim(), type: $("#fType").value, cat: $("#fCat").value, acc: $("#fAcc").value };
    Object.keys(f).forEach(k => f[k] === "" && delete f[k]);
    return new URLSearchParams(f).toString();
  },
  async load(reset) {
    if (reset) { this.page = 0; this.rows = []; }
    try {
      const d = await api("/api/tx?" + this.params());
      this.rows = reset ? d.rows : this.rows.concat(d.rows); this.more = d.has_more;
      $("#txHint").textContent = `${d.count} transaksi`;
      this.sums = [d.sum_expense, d.sum_income];
      this.render();
    } catch (e) { if (e.status !== 401) $("#txList").innerHTML = `<div class="empty">Gagal memuat: ${esc(e.message)}</div>`; }
  },
  render() {
    if (this.sums) $("#txSum").innerHTML = `<span>Uang keluar<b class="num c-out">${fmtRp(this.sums[0])}</b></span><span>Uang masuk<b class="num c-in">${fmtRp(this.sums[1])}</b></span>`;
    if (!this.rows.length) { $("#txList").innerHTML = `<div class="empty">Tidak ada transaksi.<br><button class="btn" data-go="add">Catat transaksi</button></div>`; $("#moreBtn").hidden = true; return; }
    const groups = [];
    this.rows.forEach(t => { const g = groups[groups.length - 1]; if (g && g.date === t.date) g.items.push(t); else groups.push({ date: t.date, items: [t] }); });
    const src = { ocr: "dari struk", email: "dari Gmail", import: "impor", web: "dari web", recurring: "rutin", debt: "hutang" };
    const today = todayISO();
    $("#txList").innerHTML = groups.map(g => {
      const net = g.items.reduce((a, t) => a + (t.type === "income" ? t.amount : t.type === "expense" ? -t.amount : 0), 0);
      const dd = new Date(g.date + "T00:00:00");
      const lbl = (g.date === today ? "Hari ini, " : "") + dd.toLocaleDateString("id-ID", { weekday: "long", day: "numeric", month: "short", year: "numeric" });
      return `<div class="day"><div class="day-h"><span>${lbl}</span><span class="num">${net > 0 ? "+" : ""}${fmtRp(net)}</span></div>` +
        g.items.map(t => { const extra = [src[t.source], t.by ? "oleh " + t.by.split(" ")[0] : ""].filter(Boolean).join(", ");
          return `<button class="txi" data-id="${t.id}">
          <span class="mid"><b>${esc(t.note || "-")}</b><small>${t.type === "transfer" ? "Pindah dana, " + esc(t.account) + " ke " + esc(t.to_account) : esc(t.category || "-") + ", " + esc(t.account || "-")}</small></span>
          <span class="r"><span class="num amt-${t.type}">${t.type === "income" ? "+" : t.type === "expense" ? "−" : ""}${fmtRp(t.amount)}</span>${extra ? `<small>${esc(extra)}</small>` : ""}</span></button>`; }).join("") + "</div>";
    }).join("");
    $("#moreBtn").hidden = !this.more;
  },
  async edit(id) {
    let t;
    try { t = (await api("/api/tx/" + id)).tx; } catch (e) { toast("❌ " + esc(e.message), "err"); return; }
    $("#editTitle").textContent = `Ubah transaksi #${t.id}`;
    txForm($("#editForm"), t, { mode: "edit", receiptId: t.has_receipt ? t.id : null,
      onSubmit: async p => { const res = await api("/api/tx/" + id, { method: "PUT", body: p });
        $("#editDlg").close(); savedToast(res, "Diperbarui"); App.touch(); this.load(true); if (App.view === "home") Dash.load(); },
      onDelete: async () => {
        if (!confirm(`Hapus transaksi ini?\n${t.note} · ${fmtRpRaw(t.amount)}\n\nTindakan ini tidak bisa dibatalkan.`)) return;
        try { await api("/api/tx/" + id, { method: "DELETE" }); $("#editDlg").close(); toast("🗑 Transaksi dihapus", "ok"); App.touch(); this.load(true); if (App.view === "home") Dash.load(); }
        catch (e) { toast("❌ " + esc(e.message), "err"); } } });
    if (t.items && t.items.length) {
      const det = document.createElement("details"); det.className = "items";
      det.innerHTML = `<summary>${t.items.length} barang di struk</summary><table>${t.items.map(i =>
        `<tr><td>${esc(i.name)}${i.qty && i.qty !== 1 ? " ×" + i.qty : ""}</td><td class="r num">${fmtRpRaw(i.amount)}</td></tr>`).join("")}</table>`;
      $("#editForm").insertBefore(det, $("#editForm .actions"));
    }
    $("#editDlg").showModal();
  },
  init() {
    let deb; $("#fQ").addEventListener("input", () => { clearTimeout(deb); deb = setTimeout(() => this.load(true), 300); });
    ["#fType", "#fCat", "#fAcc", "#fPeriod"].forEach(s => $(s).addEventListener("change", () => this.load(true)));
    $("#moreBtn").addEventListener("click", () => { this.page++; this.load(false); });
    $("#txList").addEventListener("click", e => { const b = e.target.closest(".txi"); if (b) this.edit(b.dataset.id); });
  },
};

// ================================================================ dialog tanya (dompet & budget)
function ask(title, html, onSubmit, submitLabel = "Simpan") {
  $("#askTitle").textContent = title;
  const f = $("#askForm");
  f.innerHTML = html + `<p class="err" role="alert"></p><div class="actions"><button class="btn primary block" type="submit">${submitLabel}</button></div>`;
  f.onsubmit = async e => {
    e.preventDefault(); const btn = f.querySelector("[type=submit]"); btn.disabled = true; f.querySelector(".err").textContent = "";
    try { await onSubmit(f); $("#askDlg").close(); } catch (ex) { f.querySelector(".err").textContent = ex.message; } finally { btn.disabled = false; }
  };
  $("#askDlg").showModal();
  f.querySelector("input,select")?.focus();
  return f;
}

// ================================================================ LAINNYA
const More = {
  async render() {
    const accs = activeAccounts();
    $("#accList").innerHTML = accs.map(a => `<button class="acc acc-btn" data-acc="${a.id}">
      <span><span>${esc(a.name)}${a.default ? '<span class="tag">default</span>' : ""}</span><span class="k">${KIND_LBL[a.kind] || a.kind}</span></span>
      <span class="num ${a.balance < 0 ? "neg" : ""}">${fmtRp(a.balance)}</span></button>`).join("") +
      `<div class="acc"><strong>Total</strong><strong class="num">${fmtRp(accs.reduce((s, a) => s + a.balance, 0))}</strong></div>`;
    if (!this.dirtyBud && this.budgets) return this.renderBud();
    try { const s = await api("/api/summary?period=bulan"); this.budgets = s.budgets; $("#budMoreHint").textContent = `Bulan ${s.budget_month}`; this.renderBud(); }
    catch { /* abaikan */ }
  },
  renderBud() {
    $("#budList").innerHTML = this.budgets.length ? this.budgets.map(b => `<button class="acc acc-btn" data-bud="${b.category_id ?? "total"}" data-amt="${b.amount}">
      <span>${esc(b.name)}<span class="k">terpakai ${fmtRp(b.spent)} (${Math.round(b.ratio * 100)}%)</span></span><span class="num">${fmtRp(b.amount)}</span></button>`).join("")
      : `<div class="empty">Belum ada budget. Tambahkan supaya diberi peringatan saat hampir habis.</div>`;
  },
  account(id) {
    const a = App.meta.accounts.find(x => x.id === +id);
    const f = ask(a.name, `
      <p class="hint">Saldo tercatat: <b class="num">${fmtRpRaw(a.balance)}</b></p>
      <label class="lbl">Saldo sebenarnya sekarang (lihat di aplikasi bank / dompet)</label>
      <div class="amt"><span>Rp</span><input name="bal" inputmode="decimal" placeholder="${fmtInput(Math.max(0, a.balance))}"></div>
      <p class="hint">Koreksi saldo tidak dihitung sebagai pemasukan/pengeluaran.</p>
      <div class="row-btns">${a.default ? "" : '<button type="button" class="btn" data-a="default">Jadikan default</button>'}
        <button type="button" class="btn danger" data-a="archive">Arsipkan</button></div>`,
      async f2 => { const raw = f2.elements.bal.value.trim(), neg = raw.startsWith("-");
        const v = raw.replace(/^-/, "") === "0" ? 0 : parseAmt(raw.replace(/^-/, ""));
        if (v === null) throw new Error("Isi saldo yang benar, mis. 1.250.000");
        await api(`/api/accounts/${a.id}/adjust`, { method: "POST", body: { balance: neg ? -v : v } });
        toast("✅ Saldo dikoreksi", "ok"); App.touch(); setTimeout(() => More.render(), 300); }, "Simpan saldo");
    f.querySelector("[data-a=default]")?.addEventListener("click", async () => {
      await api(`/api/accounts/${a.id}/default`, { method: "POST", body: {} }); $("#askDlg").close(); toast("⭐ Dompet default diganti", "ok"); App.touch(); setTimeout(() => More.render(), 300); });
    f.querySelector("[data-a=archive]").addEventListener("click", async () => {
      if (!confirm(`Arsipkan dompet "${a.name}"? Riwayat transaksinya tetap tersimpan.`)) return;
      try { await api(`/api/accounts/${a.id}`, { method: "DELETE" }); $("#askDlg").close(); toast("🗄 Dompet diarsipkan", "ok"); App.touch(); setTimeout(() => More.render(), 300); }
      catch (e) { f.querySelector(".err").textContent = e.message; } });
  },
  addAccount() {
    ask("Dompet baru", `<label class="lbl">Nama</label><input name="name" maxlength="40" required placeholder="mis. BCA, GoPay, Tunai">
      <label class="lbl">Jenis</label><select name="kind">${Object.entries(KIND_LBL).map(([k, v]) => `<option value="${k}" ${k === "bank" ? "selected" : ""}>${v}</option>`).join("")}</select>
      <label class="lbl">Saldo saat ini</label><div class="amt"><span>Rp</span><input name="initial" inputmode="decimal" placeholder="0"></div>`,
      async f => { await api("/api/accounts", { method: "POST", body: { name: f.elements.name.value, kind: f.elements.kind.value, initial: parseAmt(f.elements.initial.value) || 0 } });
        toast("✅ Dompet ditambahkan", "ok"); App.touch(); setTimeout(() => More.render(), 300); });
  },
  budget(cat, amount) {
    const isNew = cat === undefined;
    const f = ask(isNew ? "Budget baru" : "Ubah budget", `
      <label class="lbl">Kategori</label><select name="cat" ${isNew ? "" : "disabled"}><option value="total">Total semua pengeluaran</option>${catOptions("expense", false, cat === "total" ? null : +cat)}</select>
      <label class="lbl">Batas per bulan</label><div class="amt"><span>Rp</span><input name="amount" inputmode="decimal" required value="${amount ? fmtInput(amount) : ""}" placeholder="mis. 1,5jt"></div>
      ${isNew ? "" : '<div class="row-btns"><button type="button" class="btn danger" data-a="del">Hapus budget</button></div>'}`,
      async f2 => { const v = parseAmt(f2.elements.amount.value); if (!v) throw new Error("Isi nominal budget");
        await api("/api/budgets", { method: "POST", body: { category_id: f2.elements.cat.value, amount: v } });
        toast("✅ Budget disimpan", "ok"); this.dirtyBud = true; App.touch(); this.render(); this.dirtyBud = false; });
    if (!isNew) f.elements.cat.value = String(cat);
    f.querySelector("[data-a=del]")?.addEventListener("click", async () => {
      await api("/api/budgets?category_id=" + encodeURIComponent(cat), { method: "DELETE" });
      $("#askDlg").close(); toast("🗑 Budget dihapus", "ok"); this.dirtyBud = true; App.touch(); this.render(); this.dirtyBud = false; });
  },
  init() {
    $("#accList").addEventListener("click", e => { const b = e.target.closest("[data-acc]"); if (b) this.account(b.dataset.acc); });
    $("#budList").addEventListener("click", e => { const b = e.target.closest("[data-bud]"); if (b) this.budget(b.dataset.bud, +b.dataset.amt); });
    $("#addAccBtn").addEventListener("click", () => this.addAccount());
    $("#addBudBtn").addEventListener("click", () => this.budget());
    $("#logoutBtn").addEventListener("click", async () => { if (!confirm("Keluar dari aplikasi di perangkat ini?")) return;
      await api("/api/logout", { method: "POST", body: {} }).catch(() => {}); App.showLogin(); });
    $("#reloadBtn").addEventListener("click", () => location.reload());
    $("#gmailBtn").addEventListener("click", async () => {
      if (!$("#gmailBox").hidden && !confirm("Buat skrip baru? Skrip lama di Gmail akan berhenti berfungsi.")) return;
      try { const r = await api("/api/gmail", { method: "POST", body: {} });
        $("#gmailScript").value = r.script; $("#gmailBox").hidden = false; $("#gmailBtn").textContent = "Buat ulang skrip"; }
      catch (e) { toast("❌ " + esc(e.message), "err"); }
    });
    $("#gmailCopy").addEventListener("click", async () => {
      try { await navigator.clipboard.writeText($("#gmailScript").value); toast("📋 Skrip disalin", "ok"); }
      catch { $("#gmailScript").select(); document.execCommand("copy"); toast("📋 Skrip disalin", "ok"); }
    });
  },
};

// ================================================================ login
function initLogin() {
  const msg = t => $("#loginMsg").textContent = t;
  const send = async () => {
    const b = $("#sendCode"); b.disabled = true; $("#resend").disabled = true; msg("Mengirim kode…");
    try { const r = await api("/api/login/request", { method: "POST", body: {} });
      msg(r.message); $("#loginTitle").textContent = "Masukkan kode"; $("#loginStep1").hidden = true; $("#loginStep2").hidden = false; $("#code").value = ""; $("#code").focus(); }
    catch (e) { msg(e.message); }
    finally { b.disabled = false; setTimeout(() => $("#resend").disabled = false, 30000); }
  };
  $("#sendCode").addEventListener("click", send);
  $("#resend").addEventListener("click", send);
  $("#loginPass").addEventListener("submit", async e => {
    e.preventDefault(); const b = $("#passBtn"); b.disabled = true; msg("Memeriksa…");
    try { await api("/api/login/passcode", { method: "POST", body: { passcode: $("#passcode").value } }); msg("");
      App.dirty = { home: true, tx: true, more: true }; App.start(); }
    catch (ex) { msg(ex.message); $("#passcode").select(); }
    finally { b.disabled = false; }
  });
  $("#code").addEventListener("input", e => { const v = e.target.value.replace(/\D/g, ""); if (v.length === 6) $("#loginStep2").requestSubmit(); });
  $("#loginStep2").addEventListener("submit", async e => {
    e.preventDefault(); const b = $("#verifyBtn"); b.disabled = true; msg("Memeriksa…");
    try { await api("/api/login/verify", { method: "POST", body: { code: $("#code").value } }); msg(""); App.dirty = { home: true, tx: true, more: true }; App.start(); }
    catch (ex) { msg(ex.message); $("#code").select(); }
    finally { b.disabled = false; }
  });
}

// ================================================================ tema terang/gelap
function applyTheme(t) {
  const root = document.documentElement;
  if (t === "light" || t === "dark") root.dataset.theme = t; else delete root.dataset.theme;
  try { localStorage.setItem("fb_theme", t); } catch (e) { /* abaikan */ }
  $$("#themeSeg button").forEach(b => b.setAttribute("aria-pressed", b.dataset.t === t));
  const dark = t === "dark" || (t !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  const meta = document.querySelector('meta[name="theme-color"]'); meta.content = dark ? "#0D1714" : (meta.dataset.light || "#12302A");
  if (window.Dash) Dash.rerender();
}
$$("#themeSeg button").forEach(b => b.addEventListener("click", () => applyTheme(b.dataset.t)));
(() => { let t = "auto"; try { t = localStorage.getItem("fb_theme") || "auto"; } catch (e) { /* */ }
  $$("#themeSeg button").forEach(b => b.setAttribute("aria-pressed", b.dataset.t === t)); })();

// ================================================================ tarik ke bawah untuk memuat ulang (HP)
(() => {
  const ptr = $("#ptr"); let y0 = null, pull = 0, busy = false;
  const can = () => !busy && window.scrollY <= 0 && (App.view === "home" || App.view === "tx") && !$$("dialog").some(d => d.open);
  window.addEventListener("touchstart", e => { y0 = can() && e.touches.length === 1 ? e.touches[0].clientY : null; pull = 0; }, { passive: true });
  window.addEventListener("touchmove", e => {
    if (y0 === null) return;
    pull = Math.max(0, e.touches[0].clientY - y0);
    if (pull > 5) { ptr.style.opacity = Math.min(1, pull / 80); ptr.style.transform = `translateY(${Math.min(pull, 110) - 60}px) rotate(${pull * 2}deg)`; }
  }, { passive: true });
  window.addEventListener("touchend", async () => {
    if (y0 === null) return;
    y0 = null;
    if (pull < 80) { ptr.style.opacity = 0; ptr.style.transform = ""; return; }
    busy = true; ptr.classList.add("spin"); ptr.style.transform = "translateY(20px)";
    try { App.view === "home" ? await Dash.load() : await Tx.load(true); App.reloadMeta().catch(() => {}); }
    finally { busy = false; ptr.classList.remove("spin"); ptr.style.opacity = 0; ptr.style.transform = ""; }
  });
})();

// ================================================================ pemasangan (PWA)
let installEvt = null;
window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); installEvt = e; $("#installRow").hidden = false; });
const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
if (!standalone && /iphone|ipad|ipod/i.test(navigator.userAgent)) $("#iosHint").hidden = false;
$("#installBtn").addEventListener("click", async () => { if (!installEvt) return; installEvt.prompt(); await installEvt.userChoice; installEvt = null; $("#installRow").hidden = true; });
if ("serviceWorker" in navigator) window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));

// ================================================================ event global
$("#nav").addEventListener("click", e => { const b = e.target.closest("[data-view]"); if (b) location.hash = b.dataset.view; });
document.addEventListener("click", e => {
  const g = e.target.closest("[data-go]"); if (g) location.hash = g.dataset.go;
  const c = e.target.closest("[data-close]"); if (c) c.closest("dialog").close();
});
$$("dialog").forEach(d => d.addEventListener("click", e => { if (e.target === d) d.close(); }));
window.addEventListener("hashchange", () => App.route());
setInterval(() => { if (!document.hidden && App.view === "home" && !$$("dialog").some(d => d.open)) Dash.load(); }, 60000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && App.meta && App.view === "home") Dash.load(); });

initLogin(); Scan.init(); Tx.init(); More.init();
App.start();

// Tombol mata: gambar ulang semua angka saat nominal ditampilkan/disembunyikan
syncEye();
document.addEventListener("amtchange", () => {
  Dash.rerender();
  if (Recent.loaded) Recent.render();
  if (Tx.sums) Tx.render();
  if (App.meta) { More.render(); if (More.budgets) More.renderBud(); }
});
