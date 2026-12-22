// ParkFinder map + park panels. Data comes from the Flask API (/api/*).

const IMG = "/statics/img/";

// ---- Base layers (all usable with attribution; no unlicensed Google tiles) ----
const street = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
});
const satellite = L.tileLayer(
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 19,
    attribution: "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
  });
const topo = L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
  maxZoom: 17,
  attribution: 'Map data: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, SRTM | Style: &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)',
});

const map = L.map("map", { layers: [street] }).setView([39.5, -98.35], 4);

const parkIcon = L.icon({ iconUrl: IMG + "park.png", iconSize: [32, 32], iconAnchor: [16, 32], popupAnchor: [0, -30] });
const campIcon = L.icon({ iconUrl: IMG + "camping.png", iconSize: [18, 18], iconAnchor: [9, 9], popupAnchor: [0, -8] });

// Parks are clustered too (live data has ~470 NPS sites), in green so they're
// distinguishable from campground clusters. Individual pins from zoom 7 up.
const parkLayer = L.markerClusterGroup({
  disableClusteringAtZoom: 7,
  showCoverageOnHover: false,
  iconCreateFunction: cluster => L.divIcon({
    html: `<div>${cluster.getChildCount()}</div>`,
    className: "park-cluster",
    iconSize: [40, 40],
  }),
}).addTo(map);
const campLayer = L.markerClusterGroup().addTo(map);
L.control.layers(
  { "Street": street, "Satellite": satellite, "Topographic": topo },
  { "Parks": parkLayer, "Campgrounds": campLayer },
).addTo(map);

const legend = L.control({ position: "bottomright" });
legend.onAdd = () => {
  const div = L.DomUtil.create("div", "legend");
  div.innerHTML = "<h4>Legend</h4>" +
    `<img src="${IMG}park.png" alt="" width="20" height="20"> National Park Service site<br>` +
    `<img src="${IMG}camping.png" alt="" width="20" height="20"> Campground`;
  return div;
};
legend.addTo(map);

// ---- Helpers ----
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function safeUrl(url) {
  return /^https?:\/\//i.test(url || "") ? url : "";
}

async function fetchJson(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`${url} -> HTTP ${resp.status}`);
  return resp.json();
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function showSource(payload) {
  const badge = document.getElementById("data-source");
  badge.textContent = payload.source === "live"
    ? payload.label
    : `Offline data (${payload.label}) — alerts and hours may be out of date`;
  badge.className = "badge " + (payload.source === "live" ? "badge-live" : "badge-stale");
}

// ---- State ----
const parksByCode = new Map();
const parkMarkers = new Map();
let allParks = [];
let selectedCode = null;

const searchInput = document.getElementById("park-search");
const select = document.getElementById("park-select");
const showAllBox = document.getElementById("show-all-sites");

// "National Park" designations (incl. "National Park & Preserve", "National and
// State Parks"), but not "National Parkway". Falls back to the name when the
// data has no designation (the offline snapshot).
const NATIONAL_PARK = /\bNational Parks?\b|\bNational and State Parks\b/i;
function isNationalPark(park) {
  return NATIONAL_PARK.test(park.designation || park.name);
}

function visibleParks() {
  return showAllBox.checked ? allParks : allParks.filter(isNationalPark);
}

function matchesQuery(park, query) {
  if (!query) return true;
  const q = query.toLowerCase();
  return park.name.toLowerCase().includes(q) ||
    park.parkCode === q ||
    park.states.toLowerCase().split(",").includes(q);
}

// ---- Panels ----
function renderParkInfo(park) {
  const panel = document.getElementById("park-info");
  panel.replaceChildren();
  if (!park) return;

  panel.append(el("h3", park.name));
  if (park.designation || park.states) {
    panel.append(el("p", [park.designation, park.states].filter(Boolean).join(" · "), "muted"));
  }
  if (park.path) {
    const plan = el("a", "Plan your visit", "button");
    plan.href = park.path;
    panel.append(plan);
  }
  if (park.insight) {
    panel.append(el("h4", "Best for"), el("p", park.insight.bestFor));
    panel.append(el("h4", "When to go"), el("p", park.insight.when));
    panel.append(el("h4", "About"));
  }
  if (park.description) panel.append(el("p", park.description));

  if (park.fees.length) {
    panel.append(el("h4", "Entrance fees"));
    const ul = el("ul");
    park.fees.slice(0, 6).forEach(f => ul.append(el("li", `${f.title}: ${f.cost}`)));
    panel.append(ul);
  }
  if (park.hours.length) {
    panel.append(el("h4", "Hours"));
    park.hours.slice(0, 2).forEach(h => panel.append(el("p", h)));
  }
  if (park.address) {
    panel.append(el("h4", "Address"));
    panel.append(el("p", park.address));
  }
  const url = safeUrl(park.url);
  if (url) {
    const a = el("a", "Official park page ↗");
    a.href = url; a.target = "_blank"; a.rel = "noopener";
    panel.append(a);
  }
}

async function renderAlerts(parkCode) {
  const panel = document.getElementById("park-alerts");
  panel.replaceChildren(el("p", "Loading alerts…", "muted"));
  try {
    const payload = await fetchJson(`/api/alerts?parkCode=${encodeURIComponent(parkCode)}`);
    panel.replaceChildren();
    if (payload.source !== "live") {
      panel.append(el("p", `These alerts are from the ${payload.label} and are probably no longer current. Check the official park page.`, "warning"));
    }
    if (!payload.data.length) {
      panel.append(el("p", "No alerts for this park.", "muted"));
      return;
    }
    payload.data.forEach(alert => {
      const item = el("article", undefined, "alert-item");
      item.append(el("h4", alert.title));
      if (alert.category || alert.date) {
        item.append(el("p", [alert.category, (alert.date || "").slice(0, 10)].filter(Boolean).join(" · "), "muted"));
      }
      item.append(el("p", alert.description));
      panel.append(item);
    });
  } catch (err) {
    console.error(err);
    panel.replaceChildren(el("p", "Couldn't load alerts right now.", "warning"));
  }
}

function selectPark(parkCode, { zoom = true } = {}) {
  const park = parksByCode.get(parkCode);
  if (!park) return;
  selectedCode = parkCode;
  if ([...select.options].some(o => o.value === parkCode)) select.value = parkCode;
  renderParkInfo(park);
  renderAlerts(parkCode);
  const marker = parkMarkers.get(parkCode);
  if (zoom && marker) {
    map.flyTo(marker.getLatLng(), 9, { duration: 1.2 });
    map.once("moveend", () => parkLayer.zoomToShowLayer(marker, () => marker.openPopup()));
  }
}

function renderMarkers(parks) {
  parkLayer.clearLayers();
  parkMarkers.clear();
  const markers = [];
  parks.forEach(park => {
    if (park.latitude == null || park.longitude == null) return;
    const marker = L.marker([park.latitude, park.longitude], { icon: parkIcon, title: park.name })
      .bindPopup(`<b>${escapeHtml(park.name)}</b><br>${escapeHtml(park.states)}`)
      .on("click", () => selectPark(park.parkCode, { zoom: false }));
    parkMarkers.set(park.parkCode, marker);
    markers.push(marker);
  });
  parkLayer.addLayers(markers);
}

function renderOptions() {
  const visible = visibleParks();
  const matches = visible.filter(p => matchesQuery(p, searchInput.value.trim()));
  select.replaceChildren();
  if (!matches.length) {
    select.append(el("option", "No matching parks"));
    select.disabled = true;
  } else {
    select.disabled = false;
    if (!matches.some(p => p.parkCode === selectedCode)) {
      const placeholder = el("option", `Choose from ${matches.length} matches…`);
      placeholder.value = "";
      select.append(placeholder);
    }
    matches.forEach(park => {
      const option = el("option", `${park.name} (${park.states})`);
      option.value = park.parkCode;
      select.append(option);
    });
    select.value = matches.some(p => p.parkCode === selectedCode) ? selectedCode : "";
  }
  const kind = showAllBox.checked ? "NPS sites" : "national parks";
  document.getElementById("park-count").textContent = searchInput.value.trim()
    ? `${matches.length} of ${visible.length} ${kind} match`
    : `${visible.length} ${kind}`;
  return matches;
}

function applyFilter() {
  const visible = visibleParks();
  renderMarkers(visible);
  renderOptions();
  window.dispatchEvent(new CustomEvent("parks-changed", {
    detail: { parks: visible, label: showAllBox.checked ? "National Park Service sites" : "National parks" },
  }));
}

// ---- Load data ----
async function loadParks() {
  const payload = await fetchJson("/api/parks");
  showSource(payload);

  allParks = payload.data
    .filter(p => p.parkCode && p.name)
    .sort((a, b) => a.name.localeCompare(b.name));
  allParks.forEach(park => parksByCode.set(park.parkCode, park));

  // Only offer the toggle when it actually changes something.
  const nationalParks = allParks.filter(isNationalPark).length;
  if (nationalParks === 0 || nationalParks === allParks.length) showAllBox.checked = true;
  else document.getElementById("all-sites-toggle").hidden = false;

  searchInput.disabled = false;
  searchInput.addEventListener("input", renderOptions);
  searchInput.addEventListener("keydown", e => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const first = renderOptions()[0];
    if (first) { selectPark(first.parkCode); renderOptions(); }
  });
  select.addEventListener("change", e => {
    if (!e.target.value) return;
    selectPark(e.target.value);
    renderOptions();
  });
  showAllBox.addEventListener("change", applyFilter);

  // /#yose opens a specific park (park pages link here).
  const linked = parksByCode.get(location.hash.slice(1));
  if (linked && !isNationalPark(linked)) showAllBox.checked = true;
  applyFilter();
  const visible = visibleParks();
  if (linked) selectPark(linked.parkCode);
  else selectPark(visible.some(p => p.parkCode === "grca") ? "grca" : visible[0]?.parkCode, { zoom: false });
  renderOptions();
}

async function loadCampgrounds() {
  const payload = await fetchJson("/api/campgrounds");
  payload.data.forEach(camp => {
    if (camp.latitude == null || camp.longitude == null) return;
    const park = parksByCode.get(camp.parkCode);
    const reserve = safeUrl(camp.reservationUrl);
    const html = `<b>${escapeHtml(camp.name)}</b>` +
      (park ? `<br>${escapeHtml(park.name)}` : "") +
      (reserve ? `<br><a href="${escapeHtml(reserve)}" target="_blank" rel="noopener">Reserve ↗</a>` : "");
    L.marker([camp.latitude, camp.longitude], { icon: campIcon, title: camp.name })
      .bindPopup(html)
      .addTo(campLayer);
  });
}

loadParks()
  .then(loadCampgrounds)
  .catch(err => {
    console.error(err);
    document.getElementById("data-source").textContent = "Couldn't load park data. Please refresh.";
  });
