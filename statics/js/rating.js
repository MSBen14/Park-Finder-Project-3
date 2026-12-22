// Shows the park's Google Maps rating. Fetched live because it may not be cached.
(async () => {
  const box = document.getElementById("rating");
  const resp = await fetch(`/api/rating?parkCode=${encodeURIComponent(box.dataset.park)}`);
  const r = resp.ok ? await resp.json() : null;
  if (!r) return;
  const count = Number(r.count).toLocaleString("en-US");
  box.textContent = `★ ${Number(r.rating).toFixed(1)} out of 5 from ${count} ratings for “${r.name}” · Google Maps`;
  box.hidden = false;
  if (/^https:\/\//.test(r.url)) document.querySelector(".rating a").href = r.url;
})().catch(console.error);
