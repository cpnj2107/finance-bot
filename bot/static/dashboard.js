"use strict";
// Beranda: ringkasan & grafik (memakai helper dari core.js)
const state = { mode: "bulan", anchor: null, start: "", end: "", summary: null, loading: false };
const charts = {};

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
  return new URLSearchParams({ period: "custom", start: isoD(s), end: isoD(e), ...extra }).toString();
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
  const t = s.totals, b = s.balance;
  $("#periodLabel").textContent = `${t.count} transaksi` + (s.period.is_current ? " · berjalan" : "");
  updateNav();
  $("#updated").textContent = "Diperbarui " + s.generated_at;
  $("#exportBtn").href = "/export.xlsx?" + qs();

  $("#kBal").textContent = fmtRp(b.total); $("#kBal").classList.toggle("neg", b.total < 0);
  $("#kBalF").innerHTML = (b.hutang || b.piutang) ? `Kekayaan bersih <b class="num">${fmtRp(b.net_worth)}</b>` : `${s.accounts.length} dompet`;
  $("#kInc").textContent = fmtRp(t.income); $("#kIncF").innerHTML = delta(s.compare.income, true);
  $("#kExp").textContent = fmtRp(t.expense); $("#kExpF").innerHTML = delta(s.compare.expense, false);
  $("#kNet").textContent = (t.net > 0 ? "+" : "") + fmtRp(t.net); $("#kNet").classList.toggle("neg", t.net < 0);
  $("#kNetF").innerHTML = t.savings_rate === null ? "Belum ada pemasukan" :
    `Rasio tabungan <b class="${t.savings_rate >= 20 ? "up-good" : t.savings_rate < 0 ? "up-bad" : ""}">${Math.round(t.savings_rate)}%</b> (ideal ≥ 20%)`;
  $("#kAvg").textContent = fmtRp(t.avg_per_day);
  $("#kAvgF").innerHTML = t.projection ? `Proyeksi akhir periode <b class="num">${fmtRp(t.projection)}</b> <span title="Transaksi besar (≥ Rp500.000) seperti sewa/cicilan dihitung sekali, tidak dikalikan jumlah hari">ⓘ</span>` : `${s.period.days_elapsed} hari dihitung`;

  renderCategories(s); renderCompare(s); renderCatTrend(s); renderBudgets(s); renderSeries(s); renderCumulative(s); renderTrend(s);
  renderAccounts(s); renderSide(s);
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
  $("#catHint").textContent = total ? `Total ${fmtRp(total)} · ${cats.length} kategori` : "Belum ada pengeluaran di periode ini";
  if (cats.length > 9) { const rest = cats.slice(8); cats = cats.slice(0, 8);
    cats.push({ icon: "📦", name: `Lainnya (${rest.length} kategori)`, total: rest.reduce((a, c) => a + c.total, 0), n: rest.reduce((a, c) => a + c.n, 0) }); }
  $("#catTable").innerHTML = `<table><thead><tr><th>Kategori</th><th class="r">Transaksi</th><th class="r">Total</th><th class="r">%</th></tr></thead><tbody>` +
    s.categories.map(c => `<tr><td>${esc(c.icon)} ${esc(c.name)}</td><td class="r">${c.n}</td><td class="r num">${fmtRp(c.total)}</td><td class="r">${(c.total / total * 100).toFixed(1)}%</td></tr>`).join("") + "</tbody></table>";
  const o = baseOpts();
  o.indexAxis = "y"; o.interaction = { mode: "nearest", axis: "y", intersect: false };
  o.scales = { x: { beginAtZero: true, grid: { color: css("--grid") }, border: { display: false }, ticks: { color: css("--ink-2"), callback: v => short(v), maxTicksLimit: 5 } },
               y: { grid: { display: false }, border: { color: css("--axis") }, ticks: { color: css("--ink"), font: { size: 12.5 } } } };
  o.plugins.tooltip.callbacks = { label: c => ` ${fmtRp(c.parsed.x)} · ${(c.parsed.x / total * 100).toFixed(1)}% · ${cats[c.dataIndex].n} transaksi` };
  draw("catChart", { type: "bar", options: o, plugins: [endLabels],
    data: { labels: cats.map(c => `${c.icon} ${c.name}`),
      datasets: [{ label: "Pengeluaran", data: cats.map(c => c.total), backgroundColor: css("--series-1"),
        borderRadius: 4, borderSkipped: "start", barThickness: 18, maxBarThickness: 22 }] } });
}
// label nilai di ujung batang kategori (selektif, bukan di setiap titik grafik garis)
const endLabels = { id: "endLabels", afterDatasetsDraw(chart) {
  const { ctx } = chart, meta = chart.getDatasetMeta(0), data = chart.data.datasets[0].data;
  ctx.save(); ctx.fillStyle = css("--ink-2"); ctx.font = "12px system-ui, sans-serif"; ctx.textBaseline = "middle";
  meta.data.forEach((bar, i) => { const txt = short(data[i]); const w = ctx.measureText(txt).width;
    const x = bar.x + 6 + w > chart.chartArea.right ? bar.x - w - 6 : bar.x + 6;
    ctx.fillStyle = bar.x + 6 + w > chart.chartArea.right ? "#fff" : css("--ink-2"); ctx.fillText(txt, x, bar.y); });
  ctx.restore(); } };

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
    s.category_compare.map(r => `<tr><td>${esc(r.icon)} ${esc(r.name)}</td><td class="r num">${fmtRp(r.current)}</td><td class="r num">${fmtRp(r.previous)}</td>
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
    data: { labels: rows.map(r => `${r.icon} ${r.name}`), datasets: [
      { label: "Periode ini", data: rows.map(r => r.current), backgroundColor: css("--series-1"), borderRadius: 4, borderSkipped: "start", barPercentage: .9, categoryPercentage: .72 },
      { label: "Periode pembanding", data: rows.map(r => r.previous), backgroundColor: css("--compare"), borderRadius: 4, borderSkipped: "start", barPercentage: .9, categoryPercentage: .72 } ] } });
}
// label perubahan (▲/▼ %) di kanan pasangan batang; panah + teks, bukan warna saja
function deltaLabels(rows) { return { id: "deltaLabels", afterDatasetsDraw(chart) {
  const { ctx } = chart, m0 = chart.getDatasetMeta(0), m1 = chart.getDatasetMeta(1);
  ctx.save(); ctx.font = "600 11.5px system-ui, sans-serif"; ctx.textBaseline = "middle";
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
      <span class="dot"></span>${esc(c.icon)} ${esc(c.name)}</button>`; }).join("") : '<div class="empty">Belum ada data bulanan</div>';
  const sel = ctState.sel.map(id => cats.find(c => c.id === id)).filter(Boolean);
  $("#ctTable").innerHTML = sel.length ? `<table><thead><tr><th>Bulan</th>${sel.map(c => `<th class="r">${esc(c.icon)} ${esc(c.name)}</th>`).join("")}</tr></thead><tbody>` +
    ct.labels.map((l, i) => `<tr><td>${esc(l)}</td>${sel.map(c => `<td class="r num">${fmtRp(c.values[i])}</td>`).join("")}</tr>`).join("") +
    `<tr><td><b>Rata-rata/bln</b></td>${sel.map(c => `<td class="r num"><b>${fmtRp(c.avg)}</b></td>`).join("")}</tr></tbody></table>` : "";
  const o = baseOpts();
  o.layout = { padding: { right: 150 } };
  o.plugins.tooltip.callbacks = { label: c2 => ` ${c2.dataset.label}: ${fmtRp(c2.parsed.y)}` };
  const n = ct.labels.length, partial = ct.partial_last;
  $("#ctNote").textContent = partial ? "* Bulan berjalan, belum penuh (garis putus-putus), jadi angkanya masih akan bertambah." : "";
  draw("ctChart", { type: "line", options: o, plugins: [lineEndLabels],
    data: { labels: ct.labels, datasets: sel.map(c => { const col = css(SLOT_VARS[ctState.slot[c.id]]);
      return { label: `${c.icon} ${c.name}`, data: c.values, borderColor: col, backgroundColor: col, borderWidth: 2,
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
  ctx.save(); ctx.font = "12px system-ui, sans-serif"; ctx.textBaseline = "middle";
  items.forEach(it => { ctx.fillStyle = it.col; ctx.beginPath(); ctx.arc(it.x + 10, it.y, 3.5, 0, 7); ctx.fill();
    ctx.fillStyle = css("--ink"); ctx.fillText(it.text, it.x + 18, it.y); });
  ctx.restore(); } };

function statusOf(r) {
  if (r >= 1) return ["var(--critical)", "st-bad", "✖ Terlampaui"];
  if (r >= .8) return ["var(--warning)", "st-warn", "⚠ Hampir habis"];
  return ["var(--good)", "st-good", "✔ Aman"];
}
function renderBudgets(s) {
  $("#budHint").textContent = `Bulan ${s.budget_month}`;
  if (!s.budgets.length) { $("#budgets").innerHTML = `<div class="empty">Belum ada budget.<br><button class="btn" data-go="more">Atur budget</button></div>`; return; }
  $("#budgets").innerHTML = s.budgets.map(b => {
    const [col, cls, label] = statusOf(b.ratio);
    const extra = b.remaining >= 0
      ? (b.safe_per_day !== null ? `Sisa ${fmtRp(b.remaining)} · aman ${fmtRp(b.safe_per_day)}/hari` : `Sisa ${fmtRp(b.remaining)}`)
      : `Lewat ${fmtRp(-b.remaining)}`;
    const proj = b.projection && b.projection > b.amount && b.ratio < 1 ? ` · proyeksi ${short(b.projection)}` : "";
    return `<div class="bud"><div class="top"><span class="name">${esc(b.icon)} ${esc(b.name)}</span><span class="status ${cls}">${label}</span></div>
      <div class="bar" role="progressbar" aria-valuenow="${Math.round(b.ratio * 100)}" aria-valuemin="0" aria-valuemax="100"><span style="width:${Math.min(100, b.ratio * 100)}%;background:${col}"></span></div>
      <div class="meta"><span class="num">${fmtRp(b.spent)} / ${fmtRp(b.amount)} (${Math.round(b.ratio * 100)}%)</span><span>${extra}${proj}</span></div></div>`;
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
      backgroundColor: css("--series-1"), borderRadius: 4, borderSkipped: "start", maxBarThickness: 28 }] } });
}

function renderCumulative(s) {
  const c = s.cumulative, card = $("#cumCard"), row = $("#timeRow");
  card.hidden = !c; row.classList.toggle("g-2e", !!c);
  if (!c) return;
  const n = c.days_in_month, labels = c.labels.slice();
  for (let i = labels.length; i < n; i++) labels.push("");   // sumbu x sampai akhir bulan
  const ds = [{ label: "Akumulasi pengeluaran", data: c.values, borderColor: css("--series-1"), backgroundColor: css("--series-1"),
    borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, tension: .2 }];
  let leg = `<span><i style="background:var(--series-1)"></i>Akumulasi pengeluaran</span>`;
  if (c.budget) {
    ds.push({ label: "Budget total", data: labels.map(() => c.budget), borderColor: css("--ink-2"), borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, pointHoverRadius: 0 });
    ds.push({ label: "Laju ideal", data: labels.map((_, i) => c.budget / n * (i + 1)), borderColor: css("--axis"), borderDash: [2, 3], borderWidth: 1.5, pointRadius: 0, pointHoverRadius: 0 });
    leg += `<span><i class="dash"></i>Budget total ${short(c.budget)}</span><span><i class="dash" style="border-top-style:dotted;border-color:var(--axis)"></i>Laju ideal</span>`;
  }
  $("#cumLegend").innerHTML = leg;
  const o = baseOpts();
  o.plugins.tooltip.filter = it => it.raw !== undefined && it.raw !== null;
  o.plugins.tooltip.callbacks = { title: it => it[0].label ? `Tgl ${it[0].label}` : "", label: c2 => ` ${c2.dataset.label}: ${fmtRp(c2.parsed.y)}` };
  draw("cumChart", { type: "line", options: o, data: { labels, datasets: ds } });
}

function renderTrend(s) {
  const tr = s.trend;
  $("#trendNote").textContent = tr.some(m => m.partial) ? "* Bulan berjalan, belum penuh." : "";
  $("#trendTable").innerHTML = `<table><thead><tr><th>Bulan</th><th class="r">Pemasukan</th><th class="r">Pengeluaran</th><th class="r">Selisih</th></tr></thead><tbody>` +
    tr.map(m => `<tr><td>${esc(m.label)}</td><td class="r num">${fmtRp(m.income)}</td><td class="r num">${fmtRp(m.expense)}</td><td class="r num ${m.income - m.expense < 0 ? "neg" : ""}">${fmtRp(m.income - m.expense)}</td></tr>`).join("") + "</tbody></table>";
  const o = baseOpts();
  o.plugins.tooltip.callbacks.footer = it => { const m = tr[it[0].dataIndex]; return `Selisih: ${fmtRp(m.income - m.expense)}`; };
  draw("trendChart", { type: "bar", options: o, data: { labels: tr.map(m => m.label), datasets: [
    { label: "Pemasukan", data: tr.map(m => m.income), backgroundColor: css("--series-1"), borderRadius: 4, borderSkipped: "start", maxBarThickness: 26 },
    { label: "Pengeluaran", data: tr.map(m => m.expense), backgroundColor: css("--series-2"), borderRadius: 4, borderSkipped: "start", maxBarThickness: 26 } ] } });
}

function renderAccounts(s) {
  const kinds = { cash: "Tunai", bank: "Rekening bank", ewallet: "E-wallet", credit: "Kartu kredit" };
  $("#accounts").innerHTML = s.accounts.map(a => `<div class="acc"><div class="n"><span class="ic">${esc(a.icon)}</span>
      <div><div>${esc(a.name)}${a.default ? '<span class="tag">default</span>' : ""}</div><div class="k">${kinds[a.kind] || a.kind}</div></div></div>
      <div class="num ${a.balance < 0 ? "neg" : ""}">${fmtRp(a.balance)}</div></div>`).join("") +
    `<div class="acc"><strong>Total</strong><strong class="num ${s.balance.total < 0 ? "neg" : ""}">${fmtRp(s.balance.total)}</strong></div>` +
    (s.balance.hutang || s.balance.piutang ? `<div class="acc"><span class="k">+ piutang ${fmtRp(s.balance.piutang)} − hutang ${fmtRp(s.balance.hutang)}</span><span class="num">${fmtRp(s.balance.net_worth)}</span></div>` : "") +
    (s.accounts.some(a => a.balance < 0) ? `<p class="hint" style="margin-top:10px">Saldo minus biasanya berarti saldo awal belum diisi. Samakan lewat menu <b>Lainnya → Dompet → Koreksi saldo</b>.</p>` : "");
}

function renderSide(s) {
  $("#insight").innerHTML = s.insight_html.replace(/^.*?<br><br>/, "") || '<div class="empty">Data belum cukup</div>';
  $("#top").innerHTML = s.top.length ? s.top.map((m, i) => `<div class="acc"><span>${i + 1}. ${esc(m.name.slice(0, 36))} <span class="k">(${m.n}×)</span></span><span class="num">${fmtRp(m.total)}</span></div>`).join("") : '<div class="empty">—</div>';
  $("#incomeCats").innerHTML = s.income_categories.length ? s.income_categories.map(c => `<div class="acc"><span>${esc(c.icon)} ${esc(c.name)}</span><span class="num inc">${fmtRp(c.total)}</span></div>`).join("") : '<div class="empty">Belum ada pemasukan</div>';
  $("#goals").innerHTML = s.goals.length ? s.goals.map(g => { const r = g.target ? g.saved / g.target : 0;
    return `<div class="bud"><div class="top"><span class="name">🏁 ${esc(g.name)}</span><span class="num">${Math.round(r * 100)}%</span></div>
      <div class="bar"><span style="width:${Math.min(100, r * 100)}%;background:var(--series-1)"></span></div>
      <div class="meta"><span class="num">${fmtRp(g.saved)} / ${fmtRp(g.target)}</span><span>${g.deadline ? "s.d. " + fmtDate(g.deadline) : ""}${g.need_per_month ? " · ±" + short(g.need_per_month) + "/bln" : ""}</span></div></div>`; }).join("")
    : '<div class="empty">Belum ada target. Di bot: <code>/target tambah Dana Darurat 20jt 31/12/2027</code></div>';
  const today = new Date().toISOString().slice(0, 10);
  $("#debts").innerHTML = s.debts.length ? s.debts.map(d => { const late = d.due && d.due < today;
    return `<div class="acc"><span>${d.kind === "hutang" ? "🔻 Ke" : "🔺 Dari"} ${esc(d.person)}<div class="k">${d.kind === "hutang" ? "Saya berhutang" : "Piutang"}${d.due ? " · tempo " + fmtDate(d.due) : ""}${late ? ' <span class="st-bad">⚠ lewat tempo</span>' : ""}</div></span><span class="num">${fmtRp(d.remaining)}</span></div>`; }).join("")
    : '<div class="empty">Tidak ada hutang/piutang aktif 🎉</div>';
  $("#recurring").innerHTML = s.recurring.length ? s.recurring.map(r => `<div class="acc"><span>${esc(r.icon)} ${esc(r.note)}<div class="k">${esc(r.freq)} · ${fmtDate(r.next)}</div></span><span class="num ${r.type === "income" ? "inc" : ""}">${r.type === "income" ? "+" : ""}${fmtRp(r.amount)}</span></div>`).join("")
    : '<div class="empty">Belum ada. Di bot: <code>/rutin tambah bulanan 25 1,5jt sewa @bca</code></div>';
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
    x0 = (t.closest("canvas, input, select, .seg, .table-wrap, .tbl, table, dialog, .chips") || e.touches.length > 1) ? null : e.touches[0].clientX;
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
window.addEventListener("beforeprint", () => Object.values(charts).forEach(c => c.resize()));
window.addEventListener("afterprint", () => Object.values(charts).forEach(c => c.resize()));
document.querySelectorAll("[data-toggle]").forEach(b => b.addEventListener("click", () => {
  const el = document.getElementById(b.dataset.toggle), on = el.classList.toggle("show");
  b.textContent = on ? "Sembunyikan tabel" : "Lihat tabel"; }));
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => state.summary && render(state.summary));
window.Dash = { load: () => loadAll(), state, qs, showReceipt, rerender: () => state.summary && render(state.summary) };
