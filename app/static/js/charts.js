/* Report charts (Chart.js), themed from the CSS tokens. */
(function () {
  function v(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  CC.charts = function (url) {
    if (!window.Chart) return;
    var ink = v("--muted"), grid = v("--line-soft") || "rgba(255,255,255,.06)";
    Chart.defaults.color = ink; Chart.defaults.font.family = v("--sans") || "Inter, sans-serif"; Chart.defaults.borderColor = grid;
    var colors = { SEIZURE: v("--amber"), STORAGE: v("--teal"), TRANSPORT: "#8FA7E8", ANALYSIS: "#C99BE0", COURT: "#E8C07A" };
    var base = { responsive: true, maintainAspectRatio: false, animation: { duration: 700 }, plugins: { legend: { labels: { boxWidth: 10, boxHeight: 10 } } },
      scales: { x: { grid: { display: false } }, y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: grid } } } };
    fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
      var labels = d.days.map(function (s) { return s.slice(5); });
      var el = document.getElementById("chart-events");
      if (el) new Chart(el, { type: "bar", data: { labels: labels, datasets: Object.keys(d.events).map(function (k) { return { label: k.toLowerCase(), data: d.events[k], backgroundColor: colors[k], borderRadius: 3, stack: "s" }; }) },
        options: Object.assign({}, base, { scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 }, grid: { color: grid } } } }) });
      el = document.getElementById("chart-denied");
      if (el) new Chart(el, { type: "line", data: { labels: labels, datasets: [{ label: "refused", data: d.denied, borderColor: v("--red"), backgroundColor: "rgba(224,98,79,.15)", fill: true, tension: .3, pointRadius: 2 }] }, options: base });
      el = document.getElementById("chart-lab");
      if (el) new Chart(el, { type: "bar", data: { labels: d.lab.map(function (l) { return l.lab; }), datasets: [{ label: "avg hours", data: d.lab.map(function (l) { return l.avg_h; }), backgroundColor: v("--teal"), borderRadius: 4 }] },
        options: Object.assign({}, base, { indexAxis: "y", plugins: { legend: { display: false } } }) });
    });
  };
})();
