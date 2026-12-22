// Bar chart of parks per state, in plain HTML. Each bar links to its state page.
// A park spanning several states (e.g. "CA,NV") counts once for each state.
window.addEventListener("parks-changed", event => {
  const { parks, label } = event.detail;
  const counts = {};
  parks.forEach(park => {
    (park.states || "").split(",").map(s => s.trim()).filter(Boolean)
      .forEach(state => { counts[state] = (counts[state] || 0) + 1; });
  });
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const max = rows.length ? rows[0][1] : 1;

  document.getElementById("bar-title").textContent = `${label} per state`;
  document.getElementById("bar").replaceChildren(...rows.map(([state, count]) => {
    const row = document.createElement("a");
    row.className = "bar-row";
    row.href = `/states/${encodeURIComponent(state.toLowerCase())}`;
    const name = document.createElement("span");
    name.textContent = state;
    const track = document.createElement("span");
    const fill = document.createElement("span");
    fill.className = "bar-fill";
    fill.style.width = `${(count / max) * 100}%`;
    track.append(fill);
    const value = document.createElement("span");
    value.textContent = count;
    row.append(name, track, value);
    return row;
  }));
});
