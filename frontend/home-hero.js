/* ═══════════════════════════════════════════════════════════════════════
   The homepage's live 3D architectural hero.

   A real interactive 3D house from the studio — illuminated in warm
   golden-twilight architectural lighting with glowing 2700K windows,
   facade wall-washers, starry twilight sky and turquoise pool glow —
   assembling itself floor-by-floor while you watch, then orbiting gently
   (and draggable by hand!). Below the fold runs the real airflow solve.
   ═══════════════════════════════════════════════════════════════════════ */

const HOUSES = [
  ["demo/house1.glb", "Kerala · colonnade · tiled hip roof"],
  ["demo/house0.glb", "Haveli · jharokhas · sandstone"],
  ["demo/house2.glb", "Tropical · louvres · timber pergola"],
  ["demo/house3.glb", "Contemporary · cantilevered frame"],
  ["demo/house4.glb", "Nordic · timber gable"],
  ["demo/house5.glb", "Mid-century · breeze block · butterfly roof"],
];
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const ease = (t) => 1 - Math.pow(1 - t, 3);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function tween(ms, fn) {
  return new Promise((resolve) => {
    const t0 = performance.now();
    const step = (now) => {
      const k = Math.min(1, (now - t0) / ms);
      fn(ease(k));
      if (k < 1) requestAnimationFrame(step); else resolve();
    };
    requestAnimationFrame(step);
  });
}

// Pulse a warm champagne-gold construction highlight across a newly-placed storey
function glowStorey(group, strength) {
  group.traverse((o) => {
    if (!o.isMesh) return;
    for (const mat of [].concat(o.material || [])) {
      if (!mat?.emissive) continue;
      if (mat.name === "glass" || mat.name === "light") continue;
      if (mat.userData._heroEm === undefined) {
        mat.userData._heroEm = { c: mat.emissive.getHex(), i: mat.emissiveIntensity || 0 };
      }
      if (strength > 0.01) {
        mat.emissive.setHex(0xd8a85c);
        mat.emissiveIntensity = strength;
      } else {
        mat.emissive.setHex(mat.userData._heroEm.c);
        mat.emissiveIntensity = mat.userData._heroEm.i;
      }
    }
  });
}

// Raise the house in real 3D: site plinth, then floor-by-floor with golden highlight, then roof settling on!
async function build(viewer, caption, label) {
  const m = viewer.model;
  if (!m) return;
  const levels = [];
  m.traverse((o) => { const x = /^level_(\d+)$/.exec(o.name); if (x) levels.push([+x[1], o]); });
  levels.sort((a, b) => a[0] - b[0]);
  const roof = m.getObjectByName("roof");
  const site = m.getObjectByName("site");
  const parts = [site, ...levels.map(([, o]) => o)].filter(Boolean);

  for (const o of parts) { o.scale.y = 0.001; o.visible = true; }
  if (roof) { roof.visible = false; roof.position.y = 0; }

  for (let i = 0; i < parts.length; i++) {
    const o = parts[i];
    if (caption) {
      caption.textContent = o === site
        ? `${label} · 01 Site & plinth`
        : `${label} · 0${i + 1} ${i === 1 ? "Ground storey" : `Level ${i}`}`;
    }
    await tween(o === site ? 680 : 1020, (k) => {
      o.scale.y = Math.max(0.001, k);
      if (o !== site) glowStorey(o, Math.sin(k * Math.PI) * 0.28);
    });
    if (o !== site) glowStorey(o, 0);
  }
  if (roof) {
    if (caption) caption.textContent = `${label} · Roof & finishes`;
    roof.visible = true;
    roof.position.y = 3.2;
    await tween(880, (k) => {
      roof.position.y = 3.2 * (1 - k);
      glowStorey(roof, Math.sin(k * Math.PI) * 0.22);
    });
    glowStorey(roof, 0);
  }
  if (caption) caption.textContent = label;
}

export async function mountHero(host, caption) {
  if (!host) return;
  host.innerHTML = "";
  let Viewer3D;
  try { ({ Viewer3D } = await import("./viewer3d.js?v=p27")); } catch { return; }
  // Use showcase: true so the homepage hero gets rich golden-twilight sky,
  // warm 2700K architectural facade wall-washers, glowing windows & starry dusk!
  const viewer = new Viewer3D(host, { showcase: true });
  viewer.controls.autoRotateSpeed = 0.45;
  viewer.controls.enableZoom = false;
  viewer.controls.enablePan = false;
  let k = 0;
  let busy = false;

  const show = async (first) => {
    if (busy || !document.body.contains(host)) return false;
    if (!first && (document.hidden || document.body.dataset.phase !== "compose")) return false;
    busy = true;
    const [url, label] = HOUSES[k % HOUSES.length];
    try {
      // Frame the house comfortably in the lower 62% clear of the top headline
      await viewer.load(url, { keepView: !first, front: [0, 1], zoom: 1.14, lift: 0.92 });
      // Warm golden-hour architectural lighting (4:25 PM): sunlit cream stucco,
      // terracotta roofs, timber louvers & soft shadows — never a dark silhouette!
      viewer.setTimeOfDay(16.45);
      if (viewer.hemi) viewer.hemi.intensity = Math.max(viewer.hemi.intensity || 1, 1.28);
      if (viewer.fill) viewer.fill.intensity = Math.max(viewer.fill.intensity || 0.5, 0.85);
      if (viewer.renderer) viewer.renderer.toneMappingExposure = 1.24;
      // Ensure every demo GLB mesh has valid vertex normals (older demo GLBs omit NORMAL)
      viewer.model?.traverse((o) => {
        if (!o.isMesh || !o.geometry) return;
        if (!o.geometry.attributes?.normal) {
          o.geometry.computeVertexNormals();
        }
        for (const mat of [].concat(o.material || [])) {
          if (!mat) continue;
          if (mat.flatShading) { mat.flatShading = false; mat.needsUpdate = true; }
          if (!mat.color) continue;
          const hsl = {};
          mat.color.getHSL(hsl);
          if (hsl.l < 0.24 && !/glass|window|dark|iron|steel|black/i.test(mat.name || "")) {
            mat.color.setHSL(hsl.h, Math.min(0.55, hsl.s), Math.min(0.42, hsl.l + 0.18));
          }
        }
      });
      if (caption) caption.textContent = label;
      if (!reduced() && document.body.dataset.phase === "compose") {
        await build(viewer, caption, label);
      }
      return true;
    } catch { return false; } finally { busy = false; }
  };

  if (!(await show(true))) return;
  if (reduced()) return;

  for (;;) {
    await wait(8000);
    if (!document.body.contains(host)) return;
    if (document.hidden || document.body.dataset.phase !== "compose") continue;
    k++;
    await show(false);
  }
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
