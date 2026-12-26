/* ═══════════════════════════════════════════════════════════════════════
   The homepage's live pieces.

   The hero plays a seamless twilight architectural cinema reel of a grand
   classical limestone residence with animated reflecting pools and warm
   2700K architectural lighting. Below the fold the showcase runs the real
   airflow solve for the demo house.
   ═══════════════════════════════════════════════════════════════════════ */

const CHAPTERS = [
  [0,  "Palladian villa · fluted colonnade · twilight reflection"],
  [6,  "Travertine loggia · classical arches · dusk sconces"],
  [12, "Heritage limestone estate · colonnade · pool terrace"],
];
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export async function mountHero(host, caption) {
  if (!host) return;
  host.innerHTML = "";

  if (reduced()) {
    const img = document.createElement("img");
    img.className = "hero-video";
    img.src = "demo/hero-classical-poster.jpg?v=c1";
    img.alt = "";
    host.append(img);
    if (caption) caption.textContent = CHAPTERS[0][1];
    return;
  }

  const video = document.createElement("video");
  video.className = "hero-video";
  video.src = "demo/hero-classical.mp4?v=c1";
  video.poster = "demo/hero-classical-poster.jpg?v=c1";
  video.autoplay = true;
  video.muted = true;
  video.loop = true;
  video.playsInline = true;
  video.preload = "auto";
  video.setAttribute("muted", "");
  video.setAttribute("playsinline", "");
  host.append(video);

  let lastIdx = -1;
  const syncCap = () => {
    if (!caption) return;
    const t = (video.currentTime || 0) % 18;
    const idx = t < 6 ? 0 : t < 12 ? 1 : 2;
    if (idx !== lastIdx) {
      lastIdx = idx;
      caption.textContent = CHAPTERS[idx][1];
    }
  };
  syncCap();
  video.addEventListener("timeupdate", syncCap);

  // Pause cleanly when scrolled into review phase or hidden tab; resume smoothly on return
  const syncPlayback = () => {
    const onHome = !document.hidden && document.body.dataset.phase === "compose";
    if (onHome) video.play().catch(() => {});
    else video.pause();
  };
  document.addEventListener("visibilitychange", syncPlayback);
  new MutationObserver(syncPlayback).observe(document.body, { attributes: true, attributeFilter: ["data-phase"] });
  video.play().catch(() => {});
}

export async function mountAirShowcase(host) {
  if (!host) return;
  try {
    const [{ AirflowView }, data] = await Promise.all([
      import("./airflow.js"), fetch("demo/air.json").then((r) => r.json()),
    ]);
    const view = new AirflowView(host);
    view.setData(data);
  } catch { /* the tile keeps its caption */ }
}
