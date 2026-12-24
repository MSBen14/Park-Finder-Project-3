// Home page: search suggestions and the park map. Data comes from /api/*.
const IMG = "/statics/img/";
const LOWER_48 = [[24.5, -125], [49.5, -66.5]];

// ---- Helpers ----
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

const safeUrl = url => (/^https?:\/\//i.test(url || "") ? url : "");
// Lower case without accents, so "haleakala" finds Haleakalā.
const plain = text => (text || "").normalize("NFKD").replace(/[^\p{L}\p{N}\s]/gu, "").toLowerCase().trim();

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

// ---- Map ----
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

// On phones a one-finger drag must scroll the page, not get stuck in the map.
const touch = matchMedia("(pointer: coarse)").matches;
const map = L.map("map", { layers: [street], scrollWheelZoom: false, dragging: !touch }).fitBounds(LOWER_48);
function unlockMap() { map.scrollWheelZoom.enable(); map.dragging.enable(); }
map.on("click zoomstart popupopen", unlockMap);

const parkIcon = L.divIcon({ className: "park-pin", iconSize: [22, 22], iconAnchor: [11, 11], popupAnchor: [0, -10] });
const campIcon = L.icon({ iconUrl: IMG + "camping.png", iconSize: [18, 18], iconAnchor: [9, 9], popupAnchor: [0, -8] });

const cluster = className => c => L.divIcon({
  html: `<div>${c.getChildCount()}</div>`, className, iconSize: [36, 36] });
const parkLayer = L.markerClusterGroup({
  disableClusteringAtZoom: 6, showCoverageOnHover: false, maxClusterRadius: 36,
  iconCreateFunction: cluster("park-cluster") }).addTo(map);
const campLayer = L.markerClusterGroup({
  disableClusteringAtZoom: 11, showCoverageOnHover: false, iconCreateFunction: cluster("camp-cluster") });
L.control.layers(
  { "Street": street, "Satellite": satellite, "Topographic": topo },
  { "Campgrounds": campLayer }).addTo(map);
// Campgrounds clutter the country view, so they appear once you zoom in.
let campsShown = false;
map.on("zoomend", () => {
  if (!campsShown && map.getZoom() >= 8) { campsShown = true; campLayer.addTo(map); }
});

// ---- State ----
const parksByCode = new Map();
const parkMarkers = new Map();
let allParks = [];
let selectedCode = null;
const showAllBox = document.getElementById("show-all-sites");
const visibleParks = () => (showAllBox.checked ? allParks : allParks.filter(p => p.nationalPark));

// ---- Park panel beside the map ----
const PANEL_FACTS = ["Entrance fee", "Parking", "Reservations", "Drinking water", "Toilets",
  "Water, toilets and food", "Hiking", "Camping"];

function renderPanel(park) {
  const panel = document.getElementById("park-info");
  panel.replaceChildren();
  if (park.photo) {
    const img = el("img");
    img.src = park.photo; img.alt = ""; img.className = "panel-photo";
    panel.append(img);
  }
  const body = el("div", undefined, "panel-body");
  const facts = el("ul", undefined, "quick-facts");
  facts.append(el("li", "Loading…"));
  const alerts = el("div");
  const more = el("a", "See everything about this park", "button");
  more.href = park.path;
  body.append(el("h3", park.name));
  if (park.insight) body.append(el("p", park.insight.bestFor));
  body.append(alerts, facts, more);
  panel.append(body);
  loadFacts(park, facts);
  loadAlerts(park, alerts);
}

async function loadFacts(park, list) {
  try {
    const items = await fetchJson(`/api/checklist?parkCode=${encodeURIComponent(park.parkCode)}`);
    list.replaceChildren(...items.filter(i => PANEL_FACTS.includes(i.label)).map(item => {
      const li = el("li", undefined, item.level);
      li.append(el("span", item.label), el("strong", item.answer));
      return li;
    }));
  } catch (err) {
    console.error(err);
    list.replaceChildren(el("li", "Couldn't load the details right now."));
  }
}

// Writes into this park's own box, so a slow reply can't land under another park.
async function loadAlerts(park, box) {
  try {
    const { source, data } = await fetchJson(`/api/alerts?parkCode=${encodeURIComponent(park.parkCode)}`);
    if (source !== "live") {
      box.append(el("p", "Current alerts can't be loaded. Check the official park page.", "warning"));
    } else if (data.length) {
      const link = el("a", `${data.length} current alert${data.length === 1 ? "" : "s"}: ${data[0].title}`, "alert-link");
      link.href = `${park.path}#alerts`;
      box.append(link);
    }
  } catch (err) {
    console.error(err);
    box.append(el("p", "Couldn't load alerts right now.", "warning"));
  }
}

function selectPark(parkCode, { zoom = true } = {}) {
  const park = parksByCode.get(parkCode);
  if (!park) return;
  selectedCode = parkCode;
  renderPanel(park);
  const marker = parkMarkers.get(parkCode);
  if (zoom && marker) {
    map.setView(marker.getLatLng(), 9);
    parkLayer.zoomToShowLayer(marker, () => { if (selectedCode === parkCode) marker.openPopup(); });
  }
}

function renderMarkers() {
  parkLayer.clearLayers();
  parkMarkers.clear();
  visibleParks().forEach(park => {
    if (park.latitude == null || park.longitude == null) return;
    parkMarkers.set(park.parkCode, L.marker([park.latitude, park.longitude],
      { icon: parkIcon, title: park.name, alt: park.name })
      .bindPopup(`<b>${escapeHtml(park.name)}</b>`)
      .on("click", () => selectPark(park.parkCode, { zoom: false })));
  });
  parkLayer.addLayers([...parkMarkers.values()]);
}

// ---- Search suggestions. Without them, the form still works through /find. ----
const input = document.getElementById("park-search");
const list = document.getElementById("suggestions");
let active = -1;

function closeSuggestions() {
  list.hidden = true;
  active = -1;
  input.setAttribute("aria-expanded", "false");
  input.removeAttribute("aria-activedescendant");
}

function suggest() {
  const q = plain(input.value);
  active = -1;
  input.removeAttribute("aria-activedescendant");
  const rank = p => (p.nationalPark ? 0 : 2) + (plain(p.name).startsWith(q) ? 0 : 1);
  const found = !q ? [] : allParks
    .filter(p => plain(p.name).includes(q) || p.parkCode === q || p.states.toLowerCase().split(",").includes(q) ||
      (q.length > 2 && p.stateNames.some(s => plain(s).startsWith(q))))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name)).slice(0, 7);
  list.replaceChildren(...found.map((park, i) => {
    const li = el("li");
    li.id = `suggestion-${i}`;
    li.setAttribute("role", "option");
    li.append(el("strong", park.name), el("small", park.states.replaceAll(",", ", ")));
    li.addEventListener("mousedown", e => e.preventDefault());  // keep focus until the click lands
    li.addEventListener("click", () => { location.href = park.path; });
    li.dataset.path = park.path;
    return li;
  }));
  list.hidden = !found.length;
  input.setAttribute("aria-expanded", String(!list.hidden));
}

input.setAttribute("role", "combobox");
input.setAttribute("aria-autocomplete", "list");
input.setAttribute("aria-controls", "suggestions");
input.setAttribute("aria-expanded", "false");
input.addEventListener("input", suggest);
input.addEventListener("focus", suggest);
input.addEventListener("blur", closeSuggestions);
input.addEventListener("keydown", e => {
  const items = [...list.children];
  if (e.key === "Escape") return closeSuggestions();
  if (e.key === "Enter" && active >= 0) { e.preventDefault(); location.href = items[active].dataset.path; return; }
  if (list.hidden || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
  e.preventDefault();
  active = (active + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
  if (active < 0) active = items.length - 1;
  items.forEach((li, i) => li.setAttribute("aria-selected", String(i === active)));
  input.setAttribute("aria-activedescendant", items[active].id);
});

// ---- Load data ----
function showSource(payload) {
  const note = document.getElementById("data-source");
  const live = payload.source === "live";
  note.textContent = live ? payload.label
    : `Offline data (${payload.label}). Fees and hours may be out of date.`;
  note.className = "source " + (live ? "live" : "stale");
}

function openLinkedPark() {  // /#yose opens a park on the map
  const park = parksByCode.get(location.hash.slice(1));
  if (!park) return;
  if (!park.nationalPark && !showAllBox.checked) { showAllBox.checked = true; renderMarkers(); }
  selectPark(park.parkCode);
  document.getElementById("map-section").scrollIntoView();
}

async function loadParks() {
  const payload = await fetchJson("/api/parks");
  showSource(payload);
  allParks = payload.data.filter(p => p.parkCode && p.name);
  allParks.forEach(park => parksByCode.set(park.parkCode, park));
  // Only offer the toggle when it changes something.
  const national = allParks.filter(p => p.nationalPark).length;
  if (national === 0 || national === allParks.length) showAllBox.checked = true;
  else document.getElementById("all-sites-toggle").hidden = false;
  showAllBox.addEventListener("change", renderMarkers);
  renderMarkers();
  openLinkedPark();
  window.addEventListener("hashchange", openLinkedPark);
  if (document.activeElement === input) suggest();
}

async function loadCampgrounds() {
  const { data } = await fetchJson("/api/campgrounds");
  campLayer.addLayers(data.filter(c => c.latitude != null && c.longitude != null).map(camp => {
    const park = parksByCode.get(camp.parkCode);
    const reserve = safeUrl(camp.reservationUrl);
    return L.marker([camp.latitude, camp.longitude], { icon: campIcon, title: camp.name, alt: camp.name })
      .bindPopup(`<b>${escapeHtml(camp.name)}</b>` + (park ? `<br>${escapeHtml(park.name)}` : "") +
        (reserve ? `<br><a href="${escapeHtml(reserve)}" target="_blank" rel="noopener">Reserve</a>` : ""));
  }));
}

loadParks()
  .catch(err => {
    console.error(err);
    document.getElementById("data-source").textContent = "Couldn't load the map's parks. Please refresh.";
  })
  .then(loadCampgrounds).catch(console.error);
