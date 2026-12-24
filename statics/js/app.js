// On every page: offline support, a warning on saved copies, and the install button.
(() => {
  const bar = document.getElementById("saved-copy");
  const rendered = new Date(document.documentElement.dataset.rendered);
  function checkAge() {
    const old = Date.now() - rendered > 15 * 60 * 1000;
    if (location.pathname === "/offline" || (navigator.onLine && !old)) { bar.hidden = true; return; }
    const when = rendered.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    bar.textContent = `Saved copy from ${when}. Alerts and closures may have changed.`;
    bar.hidden = false;
  }
  checkAge();
  setInterval(checkAge, 60 * 1000);
  ["online", "offline", "pageshow"].forEach(e => window.addEventListener(e, checkAge));

  // Photos come from nps.gov. Remove any that fail instead of showing a broken icon.
  document.addEventListener("error", e => { if (e.target.tagName === "IMG") e.target.remove(); }, true);
  document.querySelectorAll("img").forEach(i => { if (i.complete && !i.naturalWidth && i.loading !== "lazy") i.remove(); });

  if ("serviceWorker" in navigator) {
    // The first page loads before the worker exists, so save it by hand.
    const firstVisit = !navigator.serviceWorker.controller;
    navigator.serviceWorker.register("/sw.js").then(() => navigator.serviceWorker.ready).then(async () => {
      if (!firstVisit || !navigator.onLine) return;
      await (await caches.open("pages-v2")).add(location.pathname);
      const assets = await caches.open("assets-v2");
      const files = [...document.querySelectorAll('script[src], link[rel="stylesheet"], img[src^="/"]')]
        .map(x => x.src || x.href).filter(u => u.startsWith(location.origin));
      if (document.getElementById("map")) files.push("/api/parks", "/api/campgrounds");
      await Promise.all(files.map(u => assets.add(u)));
    }).catch(console.error);
  }

  const list = document.getElementById("saved-parks");
  if (list && "caches" in window) {
    caches.open("pages-v2").then(c => c.keys()).then(keys => {
      const paths = [...new Set(keys.map(k => new URL(k.url).pathname))].filter(p => p.startsWith("/parks/"));
      list.replaceChildren(...(paths.length ? paths : [null]).map(path => {
        const li = document.createElement("li");
        if (!path) { li.textContent = "None yet. Open a park while you're online to save it."; return li; }
        const a = document.createElement("a");
        a.href = path;
        a.textContent = path.split("/").pop().split("-").map(w => w[0].toUpperCase() + w.slice(1)).join(" ");
        li.append(a);
        return li;
      }));
    });
  }

  const button = document.getElementById("install");
  if (button) {
    if (matchMedia("(display-mode: standalone)").matches || navigator.standalone) {
      document.getElementById("installed").hidden = false;
    }
    const ua = navigator.userAgent;
    const touchMac = /Macintosh/.test(ua) && navigator.maxTouchPoints > 1;  // iPads say "Macintosh"
    const platform = /iPhone|iPad/.test(ua) || touchMac ? "ios" : /Android/.test(ua) ? "android"
      : /Windows/.test(ua) ? "windows" : /Macintosh/.test(ua) ? "mac" : null;
    const mine = platform && document.querySelector(`[data-platform="${platform}"]`);
    if (mine) { mine.classList.add("mine"); mine.parentNode.prepend(mine); }
    window.addEventListener("beforeinstallprompt", event => {
      event.preventDefault();
      button.hidden = false;
      button.onclick = async () => { await event.prompt(); button.hidden = true; };
    });
  }
})();
