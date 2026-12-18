"use strict";
// Beranda: ringkasan & grafik (memakai helper dari core.js)
const state = { mode: "bulan", anchor: null, start: "", end: "", summary: null, loading: false };
const charts = {};
const FONT = '"Plus Jakarta Sans", system-ui, sans-serif';
if (window.Chart) { Chart.defaults.font.family = FONT; Chart.defaults.font.size = 12; }

// ------------------------------------------------------------------ periode (minggu/bulan/tahun/rentang)
const BLN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"];
const isoD = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const day0 = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
function startOf(mode, d) {
  d = day0(d);
  if (mode === "minggu") { d.setDate(d.getDate() - (d.getDay() + 6) % 7); return d; }
  if (mode === "tahun") return new Date(d.getFullYear(), 0, 1);
  return new Date(d.getFullYear(), d.getMonth(), 1);
}
function endOf(mode, s) {
  if (mode === "minggu") { const e = new Date(s); e.setDate(e.getDate() + 6); return e; }
  if (mode === "tahun") return new Date(s.getFullYear(), 11, 31);
  return new Date(s.getFullYear(), s.getMonth() + 1, 0);
}
function range() {
  if (state.mode === "custom") return [new Date(state.start + "T00:00:00"), new Date(state.end + "T00:00:00")];
  const s = state.anchor || startOf(state.mode, new Date());
  return [s, endOf(state.mode, s)];
}
function navLabel() {
  const [s, e] = range(), sh = d => `${d.getDate()} ${BLN[d.getMonth()].slice(0, 3)}`;
  if (state.mode === "bulan") return `${BLN[s.getMonth()]} ${s.getFullYear()}`;
  if (state.mode === "tahun") return `Tahun ${s.getFullYear()}`;
  const yr = e.getFullYear() !== new Date().getFullYear() || s.getFullYear() !== e.getFullYear() ? ` ${e.getFullYear()}` : "";
  return s.getMonth() === e.getMonth() && s.getFullYear() === e.getFullYear()
    ? `${s.getDate()}–${e.getDate()} ${BLN[s.getMonth()].slice(0, 3)}${yr}` : `${sh(s)} – ${sh(e)}${yr}`;
}
function qs(extra = {}) {
  const [s, e] = range();
  return new URLSearchParams({ period: "custom", start: isoD(s), end: isoD(e), mode: state.mode, ...extra }).toString();
}
function updateNav() {
  const [, e] = range(), today = day0(new Date());
  $("#pLabel").textContent = navLabel();
  const custom = state.mode === "custom";
  $("#pPrev").disabled = custom; $("#pNext").disabled = custom || e >= today;
  $$("#periodSeg button").forEach(b => b.setAttribute("aria-pressed", b.dataset.m === state.mode));
  $("#customBox").classList.toggle("show", custom);
}
function shiftPeriod(n) {
  if (state.mode === "custom" || state.loading) return;
  const s = new Date(range()[0]);
  if (state.mode === "minggu") s.setDate(s.getDate() + 7 * n);
  else if (state.mode === "tahun") s.setFullYear(s.getFullYear() + n);
  else s.setMonth(s.getMonth() + n);
  if (n > 0 && s > day0(new Date())) return;            // tidak ke masa depan
  state.anchor = s; updateNav(); loadAll(n > 0 ? "anim-l" : "anim-r");
}
function setMode(m) {
  state.mode = m;
  try { localStorage.setItem("fb_mode", m); } catch (e) { /* abaikan */ }
  if (m === "custom") {
    if (!$("#dStart").value) { const t = new Date(); $("#dEnd").value = isoD(t); t.setDate(t.getDate() - 29); $("#dStart").value = isoD(t); }
    updateNav(); return;
  }
  state.anchor = startOf(m, new Date()); updateNav(); loadAll();
}
function banner(msg) { const b = $("#banner"); b.innerHTML = msg || ""; b.classList.toggle("show", !!msg); }

// ------------------------------------------------------------------ load
let loadSeq = 0;
async function loadAll(anim = "anim") {
  const my = ++loadSeq, home = $("#v-home");
  state.loading = true;
  const skel = setTimeout(() => home.classList.add("is-loading"), state.summary ? 220 : 0);
  try {
    const s = await api("/api/summary?" + qs());
    if (my !== loadSeq) return;
    state.summary = s;
    banner(window.Chart ? "" : "Grafik tidak bisa dimuat (file chart.umd.min.js tidak ditemukan). Angka dan tabel tetap tampil.");
    render(s);
    Recent.load();
    home.classList.remove("anim", "anim-l", "anim-r"); void home.offsetWidth; home.classList.add(anim);
  } catch (e) {
    if (e.status !== 401 && my === loadSeq) banner("Gagal memuat data: " + esc(e.message) + ". Periksa koneksi internet Anda.");
  } finally {
    clearTimeout(skel);
    if (my === loadSeq) { state.loading = false; home.classList.remove("is-loading"); }
  }
}

// ------------------------------------------------------------------ render
function delta(pct, goodWhenUp) {
  if (pct === null || pct === undefined) return "Belum ada data pembanding";
  if (Math.abs(pct) < 0.5) return "≈ sama dengan periode lalu";
  const up = pct > 0, good = up === goodWhenUp;
  return `<span class="${good ? "up-good" : "up-bad"}">${up ? "▲" : "▼"} ${Math.abs(pct).toLocaleString("id-ID")}%</span> vs periode setara sebelumnya`;
}

function render(s) {
  const t = s.totals;
  $("#periodLabel").textContent = `${t.count} transaksi` + (s.period.is_current ? ", sedang berjalan" : "");
  updateNav();
  $("#updated").textContent = "Diperbarui " + s.generated_at.slice(0, 5) + ". Data dari Telegram, web dan Gmail.";
  $("#exportBtn").href = "/export.xlsx?" + qs();

  renderHero(s.pace);
  renderHighlight(s);
  $("#kInc").textContent = fmtRp(t.income); $("#kIncF").innerHTML = delta(s.compare.income, true);
  $("#kExp").textContent = fmtRp(t.expense);
  $("#kExpF").innerHTML = t.expense ? `Rata-rata <span class="num">${fmtRp(t.avg_per_day)}</span> per hari` : delta(s.compare.expense, false);
  $("#kNet").textContent = (t.net > 0 ? "+" : "") + fmtRp(t.net); $("#kNet").classList.toggle("neg", t.net < 0);
  $("#kNetF").innerHTML = t.savings_rate === null ? "Pindah dana tidak dihitung" :
    t.savings_rate >= 0 ? `Tersisa ${Math.round(t.savings_rate)}% dari uang masuk` : `<span class="up-bad">Keluar lebih besar dari masuk</span>`;

  renderCategories(s); renderBudgets(s); renderTrend(s); renderSide(s);
  renderCompare(s); renderCatTrend(s); renderSeries(s);
}

// ---------- bagian utama: laju budget bulan berjalan
const BLN3 = m => m.slice(0, 3);
function heroItem(k, v, f, cls = "") {
  return `<div><div class="k">${k}</div><div class="v num ${cls}">${v}</div>${f ? `<div class="k">${f}</div>` : ""}</div>`;
}
function renderHero(p) {
  if (!p) return;
  const cur = p.is_current, mon = BLN3(p.month);
  $("#hBig").textContent = fmtRp(p.spent);
  let side = "";
  if (p.budget) {
    const src = p.source === "kategori" ? " (jumlah budget kategori)" : "";
    $("#hLbl").textContent = (cur ? "Sudah terpakai dari budget " : "Terpakai dari budget ") + p.month + src;
    $("#hSub").innerHTML = p.remaining >= 0
      ? `dari ${fmtRp(p.budget)}, sisa <b class="num">${fmtRp(p.remaining)}</b>`
      : `dari ${fmtRp(p.budget)}, <b class="num">lewat ${fmtRp(-p.remaining)}</b>`;
    if (cur) {
      side += p.remaining > 0
        ? heroItem("Jatah per hari agar pas", fmtRp(p.per_day_left), `untuk ${p.left_days} hari tersisa`)
        : heroItem("Jatah per hari", "Rp0", "budget bulan ini sudah habis", "warn");
      const d = p.vs_ideal;
      side += d > 0
        ? heroItem("Dibanding laju ideal", `${fmtRp(d)} lebih`, d > p.budget * 0.1 ? "jauh di atas, perlu direm" : "sedikit di atas, rem sedikit", "warn")
        : heroItem("Dibanding laju ideal", `${fmtRp(-d)} lebih hemat`, "masih aman", "ok");
    } else {
      side += p.remaining >= 0 ? heroItem("Hasil akhir", `Hemat ${fmtRp(p.remaining)}`, "", "ok")
                               : heroItem("Hasil akhir", `Lewat ${fmtRp(-p.remaining)}`, "", "warn");
    }
    const r = p.spent / p.budget;
    $("#hFill").style.width = Math.min(100, r * 100) + "%";
    $("#hFill").classList.toggle("over", r > 1);
    const m = p.day / p.days * 100;
    $("#hMark").hidden = !cur; $("#hTodayLbl").hidden = !cur;
    $("#hMark").style.left = m + "%"; $("#hTodayLbl").style.left = Math.min(92, Math.max(8, m)) + "%";
    $("#hTodayLbl").textContent = `Hari ini, ${p.day} ${mon}`;
    $("#hStart").textContent = `1 ${mon}`; $("#hEnd").textContent = `${p.days} ${mon}`;
    $("#hLegend").textContent = cur ? "Garis putih = laju ideal sampai hari ini" : "Bilah = bagian budget yang terpakai";
    $("#hPace").hidden = false;
  } else {
    $("#hLbl").textContent = `Pengeluaran ${p.month}`;
    $("#hSub").innerHTML = `Belum ada budget bulanan, jadi jatah per hari belum bisa dihitung.<br><button class="btn" data-go="more">Atur budget</button>`;
    if (p.prev_pct !== null && p.prev_pct !== undefined) {
      const up = p.prev_pct > 0;
      side += heroItem(cur ? `Dibanding ${p.day} hari pertama bulan lalu` : "Dibanding bulan lalu",
        `${up ? "naik" : "turun"} ${Math.abs(Math.round(p.prev_pct))}%`, `bulan lalu ${fmtRp(p.prev_same)}`, up ? "warn" : "ok");
    }
    const avg = p.day ? p.spent / p.day : 0;
    side += heroItem("Rata-rata per hari", fmtRp(avg), cur ? `dari ${p.day} hari pertama` : `selama ${p.days} hari`);
    if (cur && p.day < p.days) side += heroItem("Perkiraan akhir bulan", fmtRp(avg * p.days), "kalau lajunya tetap seperti ini");
    $("#hPace").hidden = true;
  }
  $("#hSide").innerHTML = side;
}

// ---------- kotak perubahan (harga barang / kategori yang naik tajam)
function renderHighlight(s) {
  const h = s.insights && s.insights.highlight, t = s.totals;
  if (h) {
    $("#kHiL").textContent = maskTxt(h.label); $("#kHi").textContent = maskTxt(h.title); $("#kHi").title = maskTxt(h.title); $("#kHiF").textContent = maskTxt(h.sub);
  } else {
    $("#kHiL").textContent = "Rata-rata pengeluaran per hari"; $("#kHi").textContent = fmtRp(t.avg_per_day); $("#kHi").title = "";
    $("#kHiF").innerHTML = t.projection ? `Perkiraan akhir periode <span class="num">${fmtRp(t.projection)}</span>` : "Belum ada perubahan berarti";
  }
}

function baseOpts() {
  const ink2 = css("--ink-2"), grid = css("--grid");
  return {
    responsive: true, maintainAspectRatio: false, animation: { duration: 250 },
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { display: false },
      tooltip: { backgroundColor: css("--surface"), titleColor: css("--ink"), bodyColor: css("--ink"), footerColor: css("--ink-2"),
        borderColor: css("--axis"), borderWidth: 1, padding: 10, boxPadding: 4, usePointStyle: true,
        callbacks: { label: c => ` ${c.dataset.label}: ${fmtRp(c.parsed.y ?? c.parsed.x)}` } } },
    scales: {
      x: { grid: { display: false }, border: { color: css("--axis") }, ticks: { color: ink2, maxRotation: 0, autoSkipPadding: 8 } },
      y: { beginAtZero: true, grid: { color: grid }, border: { display: false }, ticks: { color: ink2, callback: v => short(v), maxTicksLimit: 6 } } }
  };
}
function draw(id, cfg) {
  if (!window.Chart) return;
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart(document.getElementById(id), cfg);
}

function renderCategories(s) {
  let cats = s.categories.slice();
  const total = cats.reduce((a, c) => a + c.total, 0);
  $("#catHint").textContent = total ? `Total ${fmtRp(total)} dari ${cats.length} kategori` : "";
  if (cats.length > 8) { const rest = cats.slice(7); cats = cats.slice(0, 7);
    cats.push({ name: `Lainnya (${rest.length} kategori)`, total: rest.reduce((a, c) => a + c.total, 0), n: rest.reduce((a, c) => a + c.n, 0) }); }
  const max = Math.max(1, ...cats.map(c => c.total));
  $("#catBars").innerHTML = total ? cats.map(c => `<div class="cb"><span class="n" title="${esc(c.name)}">${esc(c.name)}</span>
      <span class="t"><span style="width:${(c.total / max * 100).toFixed(1)}%"></span></span>
      <span class="a num">${fmtRp(c.total)}</span><span class="p">${Math.round(c.total / total * 100)}%</span></div>`).join("")
    : '<div class="empty">Belum ada pengeluaran di periode ini</div>';
  $("#catTable").innerHTML = `<table><thead><tr><th>Kategori</th><th class="r">Transaksi</th><th class="r">Total</th><th class="r">%</th></tr></thead><tbody>` +
    s.categories.map(c => `<tr><td>${esc(c.name)}</td><td class="r">${c.n}</td><td class="r num">${fmtRp(c.total)}</td><td class="r">${(c.total / total * 100).toFixed(1)}%</td></tr>`).join("") + "</tbody></table>";
}

// ---------- perbandingan kategori: periode ini vs pembanding
const pctTxt = p => p === null ? "baru" : (p > 0 ? "▲ " : p < 0 ? "▼ " : "") + Math.abs(p).toLocaleString("id-ID", {maximumFractionDigits: 0}) + "%";
function renderCompare(s) {
  const rows = s.category_compare.slice(0, 10), c = s.compare;
  const f = iso => new Date(iso + "T00:00:00").toLocaleDateString("id-ID", {day: "numeric", month: "short"});
  $("#cmpHint").textContent = rows.length
    ? `${f(s.period.start)}–${f(c.cur_end)} vs ${f(c.prev_start)}–${f(c.prev_end)}` + (s.period.is_current ? " (jumlah hari setara)" : "")
    : "Belum ada data pengeluaran";
  $("#cmpBox").style.height = Math.max(220, rows.length * 44 + 50) + "px";
  $("#cmpTable").innerHTML = `<table><thead><tr><th>Kategori</th><th class="r">Periode ini</th><th class="r">Pembanding</th><th class="r">Selisih</th><th class="r">Perubahan</th></tr></thead><tbody>` +
    s.category_compare.map(r => `<tr><td>${esc(r.name)}</td><td class="r num">${fmtRp(r.current)}</td><td class="r num">${fmtRp(r.previous)}</td>
      <td class="r num ${r.diff > 0 ? "delta-up" : r.diff < 0 ? "delta-down" : ""}">${r.diff > 0 ? "+" : ""}${fmtRp(r.diff)}</td>
      <td class="r ${r.diff > 0 ? "delta-up" : r.diff < 0 ? "delta-down" : ""}">${pctTxt(r.pct)}</td></tr>`).join("") + "</tbody></table>";
  const o = baseOpts();
  o.indexAxis = "y"; o.interaction = { mode: "index", axis: "y", intersect: false };
  o.layout = { padding: { right: 64 } };
  o.scales = { x: { beginAtZero: true, grid: { color: css("--grid") }, border: { display: false }, ticks: { color: css("--ink-2"), callback: v => short(v), maxTicksLimit: 5 } },
               y: { grid: { display: false }, border: { color: css("--axis") }, ticks: { color: css("--ink"), font: { size: 12.5 } } } };
  o.plugins.tooltip.callbacks = {
    label: c2 => ` ${c2.dataset.label}: ${fmtRp(c2.parsed.x)}`,
    footer: it => { const r = rows[it[0].dataIndex]; return `Selisih ${r.diff > 0 ? "+" : ""}${fmtRp(r.diff)} (${pctTxt(r.pct)})`; } };
  draw("cmpChart", { type: "bar", options: o, plugins: [deltaLabels(rows)],
    data: { labels: rows.map(r => r.name), datasets: [
      { label: "Periode ini", data: rows.map(r => r.current), backgroundColor: css("--series-2"), borderRadius: 4, borderSkipped: "start", barPercentage: .9, categoryPercentage: .72 },
      { label: "Periode pembanding", data: rows.map(r => r.previous), backgroundColor: css("--compare"), borderRadius: 4, borderSkipped: "start", barPercentage: .9, categoryPercentage: .72 } ] } });
}
// label perubahan (▲/▼ %) di kanan pasangan batang; panah + teks, bukan warna saja
function deltaLabels(rows) { return { id: "deltaLabels", afterDatasetsDraw(chart) {
  const { ctx } = chart, m0 = chart.getDatasetMeta(0), m1 = chart.getDatasetMeta(1);
  ctx.save(); ctx.font = "600 11.5px " + FONT; ctx.textBaseline = "middle";
  rows.forEach((r, i) => { if (!m0.data[i] || !m1.data[i]) return;
    const x = Math.max(m0.data[i].x, m1.data[i].x) + 6, y = (m0.data[i].y + m1.data[i].y) / 2;
    ctx.fillStyle = r.diff > 0 ? css("--bad-text") : r.diff < 0 ? css("--good-text") : css("--ink-2");
    ctx.fillText(r.pct === null ? "baru" : Math.abs(r.pct) < 0.5 ? "= sama" : pctTxt(r.pct), x, y); });
  ctx.restore(); } }; }

// ---------- tren per kategori, maks 3; warna mengikuti kategori selama terpilih
const ctState = { sel: [], slot: {}, touched: false };
const SLOT_VARS = ["--series-1", "--series-2", "--series-3"];
function renderCatTrend(s) {
  const ct = s.category_trend, cats = ct.categories;
  const ids = cats.map(c => c.id);
  ctState.sel = ctState.sel.filter(id => ids.includes(id));
  Object.keys(ctState.slot).forEach(id => { if (!ctState.sel.includes(+id)) delete ctState.slot[id]; });
  if (!ctState.sel.length && !ctState.touched) cats.slice(0, 3).forEach(c => pickCat(c.id));
  const full = ctState.sel.length >= 3;
  $("#ctChips").innerHTML = cats.length ? cats.map(c => { const on = ctState.sel.includes(c.id);
    const col = on ? `var(${SLOT_VARS[ctState.slot[c.id]]})` : "transparent";
    return `<button class="chip" style="--chip-c:${col}" aria-pressed="${on}" data-cat="${c.id}" ${!on && full ? "disabled" : ""}>
      <span class="dot"></span>${esc(c.name)}</button>`; }).join("") : '<div class="empty">Belum ada data bulanan</div>';
  const sel = ctState.sel.map(id => cats.find(c => c.id === id)).filter(Boolean);
  $("#ctTable").innerHTML = sel.length ? `<table><thead><tr><th>Bulan</th>${sel.map(c => `<th class="r">${esc(c.name)}</th>`).join("")}</tr></thead><tbody>` +
    ct.labels.map((l, i) => `<tr><td>${esc(l)}</td>${sel.map(c => `<td class="r num">${fmtRp(c.values[i])}</td>`).join("")}</tr>`).join("") +
    `<tr><td><b>Rata-rata/bln</b></td>${sel.map(c => `<td class="r num"><b>${fmtRp(c.avg)}</b></td>`).join("")}</tr></tbody></table>` : "";
  const o = baseOpts();
  o.layout = { padding: { right: 150 } };
  o.plugins.tooltip.callbacks = { label: c2 => ` ${c2.dataset.label}: ${fmtRp(c2.parsed.y)}` };
  const n = ct.labels.length, partial = ct.partial_last;
  $("#ctNote").textContent = partial ? "* Bulan berjalan, belum penuh (garis putus-putus), jadi angkanya masih akan bertambah." : "";
  draw("ctChart", { type: "line", options: o, plugins: [lineEndLabels],
    data: { labels: ct.labels, datasets: sel.map(c => { const col = css(SLOT_VARS[ctState.slot[c.id]]);
      return { label: c.name, data: c.values, borderColor: col, backgroundColor: col, borderWidth: 2,
        pointRadius: 4, pointHoverRadius: 6, pointBorderColor: css("--surface"), pointBorderWidth: 2, tension: .2,
        segment: { borderDash: seg => partial && seg.p1DataIndex === n - 1 ? [5, 4] : undefined } }; }) } });
}
function pickCat(id) {
  const used = new Set(Object.values(ctState.slot));
  const free = [0, 1, 2].find(i => !used.has(i));
  if (free === undefined) return;
  ctState.sel.push(id); ctState.slot[id] = free;
}
// nama kategori langsung di ujung garis (≤3 seri), dengan jarak minimum agar tidak bertumpuk
const lineEndLabels = { id: "lineEndLabels", afterDatasetsDraw(chart) {
  const { ctx } = chart, items = [];
  chart.data.datasets.forEach((d, i) => { const pts = chart.getDatasetMeta(i).data; const p = pts[pts.length - 1];
    if (p) items.push({ y: p.y, x: p.x, text: d.label.length > 22 ? d.label.slice(0, 21) + "…" : d.label, col: d.borderColor }); });
  items.sort((a, b) => a.y - b.y);
  for (let i = 1; i < items.length; i++) if (items[i].y - items[i - 1].y < 15) items[i].y = items[i - 1].y + 15;
  ctx.save(); ctx.font = "12px " + FONT; ctx.textBaseline = "middle";
  items.forEach(it => { ctx.fillStyle = it.col; ctx.beginPath(); ctx.arc(it.x + 10, it.y, 3.5, 0, 7); ctx.fill();
    ctx.fillStyle = css("--ink"); ctx.fillText(it.text, it.x + 18, it.y); });
  ctx.restore(); } };

function renderBudgets(s) {
  const list = s.budgets.filter(b => !b.is_total), p = s.pace;
  const mark = p && p.is_current ? p.day / p.days : null;
  $("#budHint").textContent = mark !== null ? `${s.budget_month}. Garis tipis = laju ideal hari ini (${Math.round(mark * 100)}%)` : s.budget_month;
  $("#v-home").classList.toggle("no-budget", !list.length);
  if (!list.length) {
    $("#budgets").innerHTML = `<div class="empty">Belum ada budget per kategori.<br><br><button class="btn" data-go="more">Atur budget</button></div>`; return; }
  $("#budgets").innerHTML = list.map(b => {
    const r = b.ratio, pct = Math.round(r * 100);
    const col = r >= 1 ? "var(--critical)" : (r >= .8 || (mark !== null && r > mark + .1)) ? "var(--out)" : "var(--muted-bar)";
    const cls = r >= 1 ? "st-bad" : r >= .8 ? "st-warn" : "";
    const left = b.remaining >= 0 ? `Sisa ${fmtRp(b.remaining)} dari ${fmtRp(b.amount)}` : `Lewat ${fmtRp(-b.remaining)} dari ${fmtRp(b.amount)}`;
    const safe = b.safe_per_day && b.remaining > 0 ? `aman ${short(b.safe_per_day)} per hari` : "";
    return `<div class="bud"><div class="top"><span class="name">${esc(b.name)}</span><span class="pct ${cls}">${pct}%</span></div>
      <div class="bar" role="progressbar" aria-label="${esc(b.name)}" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><span style="width:${Math.min(100, r * 100)}%;background:${col}"></span>${mark !== null ? `<i style="left:${(mark * 100).toFixed(1)}%"></i>` : ""}</div>
      <div class="meta"><span class="num">${left}</span><span>${safe}</span></div></div>`;
  }).join("");
}

function renderSeries(s) {
  const pts = s.series.points, monthly = s.series.unit === "month";
  $("#dailyTitle").textContent = monthly ? "Pengeluaran per bulan" : "Pengeluaran harian";
  const tot = pts.reduce((a, p) => a + p.expense, 0), max = pts.reduce((m, p) => p.expense > m.expense ? p : m, { expense: 0 });
  $("#dailyHint").textContent = tot ? `Tertinggi: ${max.label}${max.weekday ? " (" + max.weekday + ")" : ""} · ${fmtRp(max.expense)}` : "Belum ada pengeluaran";
  const o = baseOpts();
  o.plugins.tooltip.callbacks = {
    title: items => { const p = pts[items[0].dataIndex]; return p.weekday ? `${p.weekday}, ${p.label}` : p.label; },
    label: c => ` Pengeluaran: ${fmtRp(c.parsed.y)}`,
    footer: items => { const p = pts[items[0].dataIndex]; return p.income ? `Pemasukan: ${fmtRp(p.income)}` : ""; } };
  draw("dailyChart", { type: "bar", options: o,
    data: { labels: pts.map(p => p.label), datasets: [{ label: "Pengeluaran", data: pts.map(p => p.expense),
      backgroundColor: css("--out"), borderRadius: 4, borderSkipped: "start", maxBarThickness: 28 }] } });
}

// ------------------------------------------------------------------ dibanding periode lalu (ikut tombol periode di atas)
const Cmp = { flow: "expense" };
$$("#cmpFlow button").forEach(b => b.addEventListener("click", () => {
  Cmp.flow = b.dataset.f;
  $$("#cmpFlow button").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  if (state.summary) renderTrend(state.summary);
}));
const lower1 = t => t === "Minggu ini" || t === "Minggu lalu" ? t.toLowerCase() : t;
const cumul = a => { let s = 0; return a.map(v => v == null ? null : (s += v)); };
function renderTrend(s) {
  const c = s.period_compare;
  if (!c) return;
  const f = Cmp.flow, out = f === "expense", col = css(out ? "--series-2" : "--series-1");
  const cv = c.to_date.cur[f], pv = c.to_date.prev[f], diff = cv - pv;
  const curS = lower1(c.cur_label), prevS = lower1(c.prev_label), what = out ? "pengeluaran" : "pemasukan";
  const ranged = c.cur_label === c.cur_range;
  $("#cmpTitle").textContent = `${c.cur_label} dibanding ${prevS}`;
  $("#cmpSub").textContent = ranged ? "Dibanding rentang dengan jumlah hari yang sama, tepat sebelumnya"
    : `${c.cur_label} (${c.cur_range}) · ${c.prev_label} (${c.prev_range})`;
  // ringkasan: sampai titik yang sama bila periode masih berjalan
  const pct = pv ? Math.round(diff / pv * 100) : null;
  const flat = (!cv && !pv) || (pct !== null && Math.abs(pct) < 1);
  const good = out ? diff <= 0 : diff >= 0;
  const chip = pct === null ? (cv ? "Baru" : "0%") : `${diff > 0 ? "+" : diff < 0 ? "−" : ""}${Math.abs(pct)}%`;
  const same = c.upto ? { minggu: " di hari yang sama", bulan: " di tanggal yang sama" }[c.mode] || " di titik yang sama" : "";
  let say = diff === 0 ? `${what} ${curS} sama dengan ${prevS}${same}.`
    : `${what} ${curS} ${fmtRp(Math.abs(diff))} ${diff > 0 ? "lebih banyak" : "lebih sedikit"} dari ${prevS}${same}.`;
  say = c.upto ? `${c.upto}, ${say}` : say[0].toUpperCase() + say.slice(1);
  $("#cmpSum").innerHTML = `
    <div><span class="k">${esc(c.cur_label)}${c.upto ? ", s.d. " + esc(c.cut_label[0]) : ""}</span><span class="v num">${fmtRp(cv)}</span></div>
    <div><span class="k">${esc(c.prev_label)}${c.upto ? ", s.d. " + esc(c.cut_label[1]) : ""}</span><span class="v prev num">${fmtRp(pv)}</span></div>
    <p class="cmp-say"><span class="chip ${flat ? "" : good ? "good" : "bad"}">${chip}</span><span>${esc(say)}${c.upto
      ? ` <span class="muted">${esc(c.prev_label)} penuh: ${fmtRp(c.prev_full[f])}.</span>` : ""}</span></p>`;
  const line = c.kind === "line";
  $("#cmpLegend").innerHTML = `<span><i style="background:${col}"></i>${esc(c.cur_label)}${line ? ", dijumlah per hari" : ""}</span>` +
    `<span><i class="${line ? "dash" : "prev"}"></i>${esc(c.prev_label)}${line ? ", dijumlah per hari" : ""}</span>`;
  $("#cmpNote").textContent = c.upto ? "Periode yang masih berjalan dibandingkan sampai titik yang sama di periode lalu, supaya tidak terlihat lebih hemat hanya karena belum selesai." : "";
  // tabel
  const cur = c.cur[f], prev = c.prev[f], n = c.labels.length;
  $("#trendTable").innerHTML = `<table><thead><tr><th>${esc(c.unit)}</th><th class="r">${esc(c.cur_label)}</th><th class="r">${esc(c.prev_label)}</th><th class="r">Selisih</th></tr></thead><tbody>` +
    c.labels.map((l, i) => { const a = cur[i], b = prev[i];
      return `<tr><td>${esc(l)}</td><td class="r num">${a == null ? "—" : fmtRp(a)}</td><td class="r num">${b == null ? "—" : fmtRp(b)}</td>` +
        `<td class="r num">${a == null || b == null ? "—" : (a - b > 0 ? "+" : "") + fmtRp(a - b)}</td></tr>`; }).join("") + "</tbody></table>";
  // grafik
  const o = baseOpts(), ti = c.today_index;
  o.scales.x.ticks.font = ctx => (ctx.index === ti ? { weight: "700" } : {});
  if (line) o.scales.x.ticks.maxTicksLimit = 8;
  const pad = a => a.concat(Array(Math.max(0, n - a.length)).fill(null));
  const todayLine = { id: "todayLine", afterDatasetsDraw(ch) {
    if (!line || ti == null) return;
    const x = ch.scales.x.getPixelForValue(ti), { top, bottom } = ch.chartArea, g = ch.ctx;
    g.save(); g.strokeStyle = css("--ink-2"); g.setLineDash([3, 3]); g.lineWidth = 1;
    g.beginPath(); g.moveTo(x, top); g.lineTo(x, bottom); g.stroke(); g.restore(); } };
  const prevDs = line
    ? { label: c.prev_label, data: pad(cumul(prev)), borderColor: css("--muted-bar"), borderDash: [6, 5], borderWidth: 2, pointRadius: 0, pointHoverRadius: 4 }
    : { label: c.prev_label, data: pad(prev), backgroundColor: css("--compare"), borderColor: css("--muted-bar"), borderWidth: 1,
        borderRadius: 4, borderSkipped: "start", maxBarThickness: 22 };
  const curDs = line
    ? { label: c.cur_label, data: pad(cumul(cur)), borderColor: col, backgroundColor: col, borderWidth: 2.5, spanGaps: false,
        pointRadius: ctx => (ctx.dataIndex === ti ? 4 : 0), pointHoverRadius: 4 }
    : { label: c.cur_label, data: pad(cur), backgroundColor: col, borderRadius: 4, borderSkipped: "start", maxBarThickness: 22 };
  draw("trendChart", { type: line ? "line" : "bar", options: o, plugins: [todayLine],
    data: { labels: c.labels, datasets: [prevDs, curDs] } });
}

function renderSide(s) {
  const notes = (s.insights && s.insights.notes) || [];
  $("#insight").innerHTML = notes.length ? notes.map(n => `<p class="${esc(n.kind)}">${esc(maskTxt(n.text))}</p>`).join("")
    : '<p>Belum ada perubahan yang berarti dibanding bulan lalu. Harga barang dibandingkan dari struk yang di-scan.</p>';
  $("#top").innerHTML = s.top.length ? s.top.map(m => `<div class="acc"><span>${esc(m.name.slice(0, 40))}<span class="k">${m.n} transaksi</span></span><span class="num">${fmtRp(m.total)}</span></div>`).join("")
    : '<div class="empty">Belum ada pengeluaran</div>';
  $("#incomeCats").innerHTML = s.income_categories.length ? s.income_categories.map(c => `<div class="acc"><span>${esc(c.name)}<span class="k">${c.n} transaksi</span></span><span class="num inc">${fmtRp(c.total)}</span></div>`).join("") : '<div class="empty">Belum ada pemasukan</div>';
  $("#recurring").innerHTML = s.recurring.length ? s.recurring.map(r => { const d = new Date(r.next + "T00:00:00");
    return `<div class="due"><div class="d"><b>${d.getDate()}</b><small>${BLN[d.getMonth()].slice(0, 3)}</small></div>
      <div class="w">${esc(r.note)}<small>${esc(r.freq)}</small></div><span class="num ${r.type === "income" ? "inc" : ""}">${r.type === "income" ? "+" : ""}${fmtRp(r.amount)}</span></div>`; }).join("")
    : '<div class="empty">Belum ada transaksi rutin. Di bot: <code>/rutin tambah bulanan 25 1,5jt sewa @bca</code></div>';
  $("#goalsBox").hidden = !s.goals.length;
  $("#goals").innerHTML = s.goals.map(g => { const r = g.target ? g.saved / g.target : 0;
    return `<div class="bud"><div class="top"><span class="name">${esc(g.name)}</span><span class="pct">${Math.round(r * 100)}%</span></div>
      <div class="bar"><span style="width:${Math.min(100, r * 100)}%;background:var(--in)"></span></div>
      <div class="meta"><span class="num">${fmtRp(g.saved)} dari ${fmtRp(g.target)}</span><span>${g.deadline ? "sampai " + fmtDate(g.deadline) : ""}${g.need_per_month ? ", sekitar " + short(g.need_per_month) + " per bulan" : ""}</span></div></div>`; }).join("");
  const today = new Date().toISOString().slice(0, 10);
  $("#debtsBox").hidden = !s.debts.length;
  $("#debts").innerHTML = s.debts.map(d => { const late = d.due && d.due < today;
    return `<div class="acc"><span>${d.kind === "hutang" ? "Ke" : "Dari"} ${esc(d.person)}<span class="k">${d.kind === "hutang" ? "Hutang saya" : "Piutang"}${d.due ? ", tempo " + fmtDate(d.due) : ""}${late ? ' <span class="st-bad">lewat tempo</span>' : ""}</span></span><span class="num">${fmtRp(d.remaining)}</span></div>`; }).join("");
}

function showReceipt(id) {
  const url = `/receipt?id=${id}`;
  $("#dlgTitle").textContent = `Bukti transaksi #${id}`;
  const body = $("#dlgBody");
  body.innerHTML = `<img alt="Bukti transaksi #${id}" src="${url}">`;
  body.querySelector("img").onerror = () => { body.innerHTML = `<iframe src="${url}" title="Bukti"></iframe><p><a href="${url}" target="_blank" rel="noopener">Buka di tab baru</a></p>`; };
  $("#dlg").showModal();
}

// ------------------------------------------------------------------ events
$$("#periodSeg button").forEach(b => b.addEventListener("click", () => setMode(b.dataset.m)));
$("#applyCustom").addEventListener("click", () => {
  if (!$("#dStart").value || !$("#dEnd").value) return;
  state.mode = "custom"; state.start = $("#dStart").value; state.end = $("#dEnd").value;
  if (state.start > state.end) [state.start, state.end] = [state.end, state.start];
  updateNav(); loadAll();
});
$("#pPrev").addEventListener("click", () => shiftPeriod(-1));
$("#pNext").addEventListener("click", () => shiftPeriod(1));
// geser kiri/kanan di Beranda untuk pindah periode (bukan di atas grafik/tabel/input)
(() => {
  let x0 = null, y0 = 0;
  const home = $("#v-home");
  home.addEventListener("touchstart", e => {
    const t = e.target;
    x0 = (t.closest("canvas, input, select, .seg, .mini-table, table, dialog, .chips, summary") || e.touches.length > 1) ? null : e.touches[0].clientX;
    y0 = e.touches[0].clientY;
  }, { passive: true });
  home.addEventListener("touchend", e => {
    if (x0 === null) return;
    const dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
    x0 = null;
    if (Math.abs(dx) > 70 && Math.abs(dy) < 45) shiftPeriod(dx < 0 ? 1 : -1);
  }, { passive: true });
})();
document.addEventListener("keydown", e => {
  if ($("#v-home").hidden || e.target.closest("input, textarea, select, dialog") || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === "ArrowLeft") shiftPeriod(-1);
  if (e.key === "ArrowRight") shiftPeriod(1);
});
(() => {   // jenis periode terakhir yang dipilih di perangkat ini
  let m = "bulan";
  try { m = localStorage.getItem("fb_mode") || "bulan"; } catch (e) { /* abaikan */ }
  state.mode = m === "custom" ? "bulan" : m; state.anchor = startOf(state.mode, new Date()); updateNav();
})();
$("#refreshBtn").addEventListener("click", () => loadAll());
$("#ctChips").addEventListener("click", e => {
  const b = e.target.closest("[data-cat]"); if (!b || b.disabled) return;
  const id = +b.dataset.cat; ctState.touched = true;
  if (ctState.sel.includes(id)) { ctState.sel = ctState.sel.filter(x => x !== id); delete ctState.slot[id]; }
  else pickCat(id);
  renderCatTrend(state.summary);
});
$("#pdfBtn").addEventListener("click", () => {
  $("#printNote").textContent = `${$("#pLabel").textContent} · dicetak ${new Date().toLocaleString("id-ID")}`;
  setTimeout(() => window.print(), 50);
});
$("#analysis").addEventListener("toggle", e => { if (e.target.open) Object.values(charts).forEach(c => c.resize()); });
window.addEventListener("beforeprint", () => Object.values(charts).forEach(c => c.resize()));
window.addEventListener("afterprint", () => Object.values(charts).forEach(c => c.resize()));
document.querySelectorAll("[data-toggle]").forEach(b => b.addEventListener("click", () => {
  const el = document.getElementById(b.dataset.toggle), on = el.classList.toggle("show");
  b.textContent = on ? "Sembunyikan tabel" : "Lihat tabel"; }));
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => state.summary && render(state.summary));
window.Dash = { load: () => loadAll(), state, qs, showReceipt, rerender: () => state.summary && render(state.summary) };


// ------------------------------------------------------------------ transaksi terakhir (urut waktu dicatat)
const SRC_LBL = { manual: "Telegram", web: "Web", ocr: "Struk", email: "Gmail", import: "Impor", recurring: "Rutin", debt: "Hutang", goal: "Tabungan" };
const SEEN_KEY = "fb_last_seen_tx";
const Recent = {
  type: "", rows: [], more: false, seen: null, busy: false,
  init() {
    try { this.seen = parseInt(localStorage.getItem(SEEN_KEY) || "0", 10) || 0; } catch (e) { this.seen = 0; }
    $("#rcSeg").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return;
      $$("#rcSeg button").forEach(x => x.setAttribute("aria-pressed", String(x === b))); this.type = b.dataset.t; this.load(); });
    $("#rcMore").addEventListener("click", () => this.load(true));
    $("#rcBody").addEventListener("click", e => { const r = e.target.closest(".rc-row[data-id]"); if (r && typeof Tx !== "undefined") Tx.edit(r.dataset.id); });
  },
  async load(append = false) {
    if (this.busy && append) return;
    this.busy = true;
    try {
      const off = append ? this.rows.length : 0, lim = append ? 10 : 7;
      const r = await api(`/api/recent?limit=${lim}&offset=${off}&type=${this.type}`);
      this.rows = append ? this.rows.concat(r.rows) : r.rows; this.more = r.has_more; this.loaded = true; this.render();
      if (!append && !this.type && r.rows.length) {
        try { localStorage.setItem(SEEN_KEY, String(Math.max(...r.rows.map(t => t.id)))); } catch (e) { /* abaikan */ }
      }
    } catch (e) { if (e.status !== 401) $("#rcBody").innerHTML = `<div class="empty">Gagal memuat transaksi terakhir</div>`; }
    finally { this.busy = false; }
  },
  dayLabel(iso) {
    const d = new Date(iso + "T00:00:00"), t = new Date(); t.setHours(0, 0, 0, 0);
    const diff = Math.round((t - d) / 864e5);
    const base = d.toLocaleDateString("id-ID", { weekday: "long", day: "numeric", month: "short", ...(d.getFullYear() !== t.getFullYear() ? { year: "numeric" } : {}) });
    return diff === 0 ? "Hari ini, " + base : diff === 1 ? "Kemarin, " + base : base[0].toUpperCase() + base.slice(1);
  },
  render() {
    if (!this.rows.length) {
      $("#rcBody").innerHTML = `<div class="empty">${this.type ? "Belum ada transaksi jenis ini" : "Belum ada transaksi. Catat lewat Telegram atau tombol Catat."}</div>`;
      $("#rcMore").hidden = true; $("#rcNote").textContent = ""; return;
    }
    let html = "", lastDay = "", anyNew = false;
    for (const t of this.rows) {
      const ca = t.created_at || (t.date + "T00:00"), day = ca.slice(0, 10), time = t.created_at ? ca.slice(11, 16).replace(":", ".") : "";
      if (day !== lastDay) { html += `<div class="rc-day">${this.dayLabel(day)}</div>`; lastDay = day; }
      const isNew = this.seen > 0 && t.id > this.seen; anyNew = anyNew || isNew;
      const cat = t.type === "transfer" ? "Pindah dana" : (t.category || "-");
      const acc = t.type === "transfer" ? `${t.account || "-"} ke ${t.to_account || "-"}` : (t.account || "-");
      const src = SRC_LBL[t.source] || t.source || "";
      const who = t.by ? t.by.split(" ")[0] : "";
      const extra = [t.n_items ? `${t.n_items} barang` : "", t.date !== day ? "tgl " + fmtDate(t.date) : ""].filter(Boolean).join(", ");
      const sign = t.type === "income" ? "+" : t.type === "expense" ? "−" : "";
      html += `<button class="rc-row" data-id="${t.id}">
        <span class="rc-t">${time}</span>
        <span class="rc-n"><i class="dot${isNew ? "" : " off"}" ${isNew ? 'title="Baru"' : 'aria-hidden="true"'}></i><span><b>${esc(t.note || t.merchant || "-")}</b>${extra ? ` <small>${esc(extra)}</small>` : ""}
          <span class="rc-sub">${esc([time, cat, acc, src, who].filter(x => x && x !== "-").join(", "))}</span></span></span>
        <span class="rc-c">${esc(cat)}</span><span class="rc-a">${esc(acc)}</span>
        <span class="rc-s">${src ? `<span class="pill">${esc(src)}</span>` : ""}${who ? `<small>${esc(who)}</small>` : ""}</span>
        <span class="rc-m num amt-${t.type}">${sign}${fmtRp(t.amount)}</span></button>`;
    }
    $("#rcBody").innerHTML = html;
    $("#rcMore").hidden = !this.more;
    $("#rcNote").textContent = anyNew ? "Titik oranye = dicatat sejak kamu terakhir membuka dashboard" : "";
  },
};
Recent.init();
