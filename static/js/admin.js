/* Admin charts (Chart.js). Data comes from data-chart attributes: no inline scripts (CSP). */
(function () {
  "use strict";
  if (!window.Chart) return;
  const palette = ["#2ee6d6", "#ffc23d", "#8b7bff", "#ff5d7d", "#3ee08f", "#42a5ff", "#f5b301", "#a3acd9"];
  Chart.defaults.color = "#a3acd9";
  Chart.defaults.borderColor = "rgba(148,163,255,.16)";
  Chart.defaults.font.family = "Nunito, system-ui, sans-serif";
  document.querySelectorAll("canvas[data-chart]").forEach((canvas) => {
    let cfg;
    try { cfg = JSON.parse(canvas.dataset.chart); } catch (e) { return; }
    if (!cfg.labels.length) {
      canvas.replaceWith(Object.assign(document.createElement("p"), { textContent: cfg.label + ": нет данных" }));
      return;
    }
    const round = cfg.type === "doughnut";
    new Chart(canvas, {
      type: cfg.type,
      data: { labels: cfg.labels, datasets: [{ label: cfg.label, data: cfg.values,
        backgroundColor: round ? palette : "#2ee6d6", borderRadius: round ? 0 : 6 }] },
      options: { plugins: { title: { display: true, text: cfg.label, color: "#eef2ff" }, legend: { display: round } },
        scales: round ? {} : { y: { beginAtZero: true } } }
    });
  });
})();
