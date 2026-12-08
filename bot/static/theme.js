"use strict";
// Tema terang/gelap manual (disimpan di perangkat). "auto" = ikuti pengaturan HP/komputer.
(function () {
  let t = "auto";
  try { t = localStorage.getItem("fb_theme") || "auto"; } catch (e) { /* penyimpanan tidak tersedia */ }
  if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
})();
