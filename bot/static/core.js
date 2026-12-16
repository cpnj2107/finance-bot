"use strict";
// Helper bersama untuk aplikasi web Keuangan
const $ = s => document.querySelector(s);
const $$ = s => Array.from(document.querySelectorAll(s));
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
// ---- Sembunyikan nominal (tombol mata). Default TERSEMBUNYI setiap kali aplikasi dibuka; tetap terlihat selama
// sesi tab ini, dan tersembunyi lagi bila aplikasi ditinggal (di latar belakang) lebih dari AMT_IDLE_MS.
const AMT_KEY = "fb_show_amt", AMT_MASK = "•••••", AMT_IDLE_MS = 2 * 60 * 1000;
let amtShown = false;
try { amtShown = sessionStorage.getItem(AMT_KEY) === "1"; } catch (e) { /* abaikan */ }
/** Nominal apa adanya, untuk yang sedang diketik/diperiksa pengguna (form, hasil scan, pratinjau, notifikasi simpan). */
const fmtRpRaw = v => (v < 0 ? "-" : "") + "Rp" + Math.round(Math.abs(v)).toLocaleString("id-ID");
const fmtRp = v => amtShown ? fmtRpRaw(v) : "Rp" + AMT_MASK;
const short = v => amtShown ? shortRaw(v) : "•••";
/** Teks dari server yang berisi nominal ("Rp300.000, bulan lalu belum ada", "naik Rp1,2jt"): disamarkan bila tersembunyi. */
const maskTxt = s => amtShown ? String(s ?? "") :
  String(s ?? "").replace(/Rp\s?\d[\d.,]*(?:\s?(?:rb|ribu|jt|juta|M|miliar)\b)?/gi, "Rp" + AMT_MASK);
const shortRaw = v => { const a = Math.abs(v), s = v < 0 ? "-" : "";
  if (a >= 1e9) return s + (a/1e9).toFixed(1).replace(".0","").replace(".",",") + "M";
  if (a >= 1e6) return s + (a/1e6).toFixed(1).replace(".0","").replace(".",",") + "jt";
  if (a >= 1e3) return s + Math.round(a/1e3) + "rb"; return s + Math.round(a); };
function syncEye() {
  document.documentElement.classList.toggle("amt-hidden", !amtShown);
  $$("[data-eye]").forEach(b => {
    b.setAttribute("aria-pressed", String(amtShown));
    b.title = b.ariaLabel = amtShown ? "Sembunyikan nominal" : "Tampilkan nominal";
    b.querySelector("use").setAttribute("href", amtShown ? "#i-eye" : "#i-eye-off");
  });
}
function setAmtShown(on) {
  if (on === amtShown) return;
  amtShown = on;
  try { sessionStorage.setItem(AMT_KEY, on ? "1" : "0"); } catch (e) { /* abaikan */ }
  syncEye();
  document.dispatchEvent(new CustomEvent("amtchange"));
}
document.addEventListener("click", e => { if (e.target.closest("[data-eye]")) setAmtShown(!amtShown); });
let amtHiddenAt = 0;
document.addEventListener("visibilitychange", () => {
  if (document.hidden) amtHiddenAt = Date.now();
  else if (amtShown && amtHiddenAt && Date.now() - amtHiddenAt > AMT_IDLE_MS) setAmtShown(false);
});
const fmtDate = iso => { const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("id-ID", {day:"numeric", month:"short", year:"numeric"}); };
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const todayISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };

/** "25rb", "1,5jt", "25.000", "Rp 1.250.000", "2m" -> angka. null bila tidak valid. */
function parseAmt(s) {
  s = String(s || "").toLowerCase().replace(/rp\.?|\s/g, "");
  const m = s.match(/^([\d.,]+)(rb|ribu|k|jt|juta|m|miliar)?$/);
  if (!m) return null;
  let n = m[1], mult = { rb: 1e3, ribu: 1e3, k: 1e3, jt: 1e6, juta: 1e6, m: 1e9, miliar: 1e9 }[m[2]] || 1;
  if (mult > 1) n = n.replace(",", ".");                       // 1,5jt
  else if (/^\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(n)) n = n.replace(/\./g, "").replace(",", ".");   // 1.250.000,50
  else if (/^\d{1,3}(,\d{3})+$/.test(n)) n = n.replace(/,/g, "");  // 1,250,000
  else n = n.replace(",", ".");
  const v = parseFloat(n) * mult;
  return isFinite(v) && v > 0 ? Math.round(v * 100) / 100 : null;
}
const fmtInput = v => v ? Math.round(v).toLocaleString("id-ID") : "";

class ApiErr extends Error { constructor(msg, status) { super(msg); this.status = status; } }

/** Panggil API. Semua permintaan tulis membawa header X-Requested-With (perlindungan CSRF). */
async function api(path, { method = "GET", body, raw, type } = {}) {
  const headers = { "X-Requested-With": "fetch" };
  let payload;
  if (raw) { payload = raw; headers["Content-Type"] = type || "application/octet-stream"; }
  else if (body !== undefined) { payload = JSON.stringify(body); headers["Content-Type"] = "application/json"; }
  let r;
  try { r = await fetch(path, { method, headers, body: payload, cache: "no-store", credentials: "same-origin" }); }
  catch { throw new ApiErr("Tidak ada koneksi ke server", 0); }
  let j = {};
  try { j = await r.json(); } catch { /* bukan JSON */ }
  if (r.status === 401 && !path.startsWith("/api/login/")) { if (typeof App !== "undefined") App.showLogin(); throw new ApiErr("Sesi berakhir, silakan masuk lagi", 401); }
  if (!r.ok) throw new ApiErr(j.error || j.message || `Error ${r.status}`, r.status);
  return j;
}

function banner(msg) { const b = $("#banner"); if (!b) return; b.innerHTML = msg || ""; b.classList.toggle("show", !!msg); }

let toastTimer;
function toast(msg, kind = "") {
  const t = $("#toast");
  t.innerHTML = msg; t.className = "toast show " + kind;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = "toast", kind === "err" ? 5000 : 3200);
}
