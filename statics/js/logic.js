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

const parkLayer = L.layerGroup().addTo(map);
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
let currentSource = "live";

// ---- Panels ----
function renderParkInfo(park) {
  const panel = document.getElementById("park-info");
  panel.replaceChildren();
  if (!park) return;

  panel.append(el("h3", park.name));
  if (park.designation || park.states) {
    panel.append(el("p", [park.designation, park.states].filter(Boolean).join(" · "), "muted"));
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
  document.getElementById("park-select").value = parkCode;
  renderParkInfo(park);
  renderAlerts(parkCode);
  const marker = parkMarkers.get(parkCode);
  if (zoom && marker) {
    map.flyTo(marker.getLatLng(), 9, { duration: 1.2 });
    marker.openPopup();
  }
}

// ---- Load data ----
async function loadParks() {
  const payload = await fetchJson("/api/parks");
  currentSource = payload.source;
  showSource(payload);

  const parks = payload.data
    .filter(p => p.parkCode && p.name)
    .sort((a, b) => a.name.localeCompare(b.name));

  const select = document.getElementById("park-select");
  select.replaceChildren();
  parks.forEach(park => {
    parksByCode.set(park.parkCode, park);
    const option = el("option", park.name);
    option.value = park.parkCode;
    select.append(option);

    if (park.latitude == null || park.longitude == null) return;
    const marker = L.marker([park.latitude, park.longitude], { icon: parkIcon, title: park.name })
      .bindPopup(`<b>${escapeHtml(park.name)}</b><br>${escapeHtml(park.states)}`)
      .on("click", () => selectPark(park.parkCode, { zoom: false }))
      .addTo(parkLayer);
    parkMarkers.set(park.parkCode, marker);
  });
  select.disabled = false;
  select.addEventListener("change", e => selectPark(e.target.value));

  window.dispatchEvent(new CustomEvent("parks-loaded", { detail: parks }));
  selectPark(parksByCode.has("grca") ? "grca" : parks[0]?.parkCode, { zoom: false });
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
