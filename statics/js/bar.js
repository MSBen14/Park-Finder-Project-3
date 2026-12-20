// Horizontal bar chart: number of NPS sites per state.
// A park spanning several states (e.g. "CA,NV") counts once for each state.
window.addEventListener("parks-changed", event => {
  const { parks, label } = event.detail;
  const counts = {};
  parks.forEach(park => {
    (park.states || "").split(",").map(s => s.trim()).filter(Boolean)
      .forEach(state => { counts[state] = (counts[state] || 0) + 1; });
  });

  const rows = Object.entries(counts).sort((a, b) => a[1] - b[1]);
  const trace = {
    x: rows.map(r => r[1]),
    y: rows.map(r => r[0]),
    type: "bar",
    orientation: "h",
    marker: { color: "#2f6b3f" },
    hovertemplate: "%{y}: %{x}<extra></extra>",
  };
  const layout = {
    title: `${label} per state`,
    height: Math.max(400, rows.length * 16),
    margin: { l: 60, r: 20, t: 50, b: 40 },
    xaxis: { title: "Count", dtick: rows.length && rows[rows.length - 1][1] < 10 ? 1 : undefined },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
  };
  Plotly.react("bar", [trace], layout, { responsive: true, displayModeBar: false });
});
