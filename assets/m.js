// Mandi bhav: filter tables by mandi tab and search text; WhatsApp share of what is visible.
(function () {
  document.querySelectorAll(".ft").forEach(function (box) {
    var rows = [].slice.call(box.querySelectorAll("tbody tr"));
    var q = box.querySelector(".search"), empty = box.querySelector(".empty"), cur = "";
    function apply() {
      var t = q ? q.value.trim().toLowerCase() : "", n = 0;
      rows.forEach(function (r) {
        var ok = (!cur || r.dataset.f === cur) && (!t || r.dataset.s.indexOf(t) > -1);
        r.hidden = !ok; if (ok) n++;
      });
      if (empty) empty.hidden = n > 0;
    }
    box.querySelectorAll(".tabs button").forEach(function (b) {
      b.addEventListener("click", function () {
        cur = b.dataset.k;
        box.querySelectorAll(".tabs button").forEach(function (x) { x.setAttribute("aria-pressed", x === b); });
        apply();
      });
    });
    if (q) q.addEventListener("input", apply);
    var sh = box.querySelector("[data-share]");
    if (sh) sh.addEventListener("click", function () {
      var vis = rows.filter(function (r) { return !r.hidden; }).slice(0, 12).map(function (r) { return r.dataset.w; });
      var txt = (box.dataset.title || "आज का मंडी भाव") + "\n" + vis.join("\n") + "\n" + location.origin + location.pathname;
      sh.href = "https://wa.me/?text=" + encodeURIComponent(txt);
      sh.target = "_blank"; sh.rel = "noopener";
      try { window.goatcounter && goatcounter.count && goatcounter.count({ path: "share-wa", event: true }); } catch (e) {}
    });
  });
})();

/* AnoMai Games cross-promo card (content lives at anomaigames.com/promo.js) */
(function () { var s = document.createElement("script"); s.async = true; s.src = "https://anomaigames.com/promo.js?s=kisanrates"; (document.head || document.documentElement).appendChild(s); })();
