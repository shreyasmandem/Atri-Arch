/* ═══════════════════════════════════════════════════════════════════════
   The homepage's cinematic 3D architectural hero.

   A 4-act luxury architectural sequence rendered live in Three.js:
     1. Luminous champagne-gold scan ring & staggered floor-by-floor rise
        (smooth quintic elevation + subtle golden construction rim pulse)
     2. Sweeping cinematic camera arc from architectural aerial to hero angle
     3. Live Golden Hour -> Amber Sunset -> Luxury Architectural Twilight
        transition where 2700K interior windows, facade wall-washers &
        streetlamps ignite warmly while masonry stays richly sculpted
     4. Velvety orbital glide (100% interactive — drag to orbit anytime),
        then smooth transition to the next G+1 villa style.
   ═══════════════════════════════════════════════════════════════════════ */

import * as THREE from "three";

const HOUSES = [
  ["demo/hero_tropical.glb", "Tropical Modern"],
  ["demo/hero_classical.glb", "Classical Luxury"],
  ["demo/hero_contemporary.glb", "Contemporary Minimal"],
];

const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const easeOutQuint = (t) => 1 - Math.pow(1 - t, 5);
const easeInOutSine = (t) => -(Math.cos(Math.PI * t) - 1) / 2;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function tween(ms, fn, easeFn = easeOutQuint) {
  return new Promise((resolve) => {
    const t0 = performance.now();
    const step = (now) => {
      const k = Math.min(1, (now - t0) / ms);
      fn(easeFn(k), k);
      if (k < 1) requestAnimationFrame(step);
      else resolve();
    };
    requestAnimationFrame(step);
  });
}

// Pulse a refined champagne-gold architectural highlight across a storey as it locks in
function glowStorey(group, strength) {
  group.traverse((o) => {
    if (!o.isMesh) return;
    for (const mat of [].concat(o.material || [])) {
      if (!mat?.emissive) continue;
      if (mat.name === "glass" || mat.name === "light") continue;
      if (mat.userData._heroEm === undefined) {
        mat.userData._heroEm = { c: mat.emissive.getHex(), i: mat.emissiveIntensity || 0 };
      }
      if (strength > 0.008) {
        mat.emissive.setHex(0xe5b869);
        mat.emissiveIntensity = strength;
      } else {
        mat.emissive.setHex(mat.userData._heroEm.c);
        mat.emissiveIntensity = mat.userData._heroEm.i;
      }
    }
  });
}

// Keep every facade & timber louver richly sculpted even at deep architectural twilight
function applyHeroLighting(viewer, hour) {
  viewer.setTimeOfDay(hour);
  // Blend warm studio rim/fill so twilight looks like a luxury architectural film, never black
  const nightMix = Math.max(0, Math.min(1, (hour - 17.4) / 2.0));
  if (viewer.hemi) {
    const floorHemi = 1.28 - nightMix * 0.36; // 1.28 at golden hour -> 0.92 at luxury twilight
    viewer.hemi.intensity = Math.max(viewer.hemi.intensity || 0, floorHemi);
  }
  if (viewer.fill) {
    viewer.fill.color?.setHex?.(nightMix > 0.45 ? 0xd8c3a5 : 0xcbd9ff);
    viewer.fill.intensity = Math.max(viewer.fill.intensity || 0, 0.82 - nightMix * 0.14);
  }
  if (viewer.renderer) {
    viewer.renderer.toneMappingExposure = 1.22 + nightMix * 0.14;
  }
}

// Create a sleek champagne-gold luminous architectural scan ring that sweeps upward during assembly
function createScanRing(viewer) {
  const box = new THREE.Box3().setFromObject(viewer.model);
  const size = box.getSize(new THREE.Vector3());
  const cen = box.getCenter(new THREE.Vector3());
  const rOut = Math.max(size.x, size.z) * 0.56;
  const rIn = rOut - 0.14;

  const geo = new THREE.RingGeometry(rIn, rOut, 64);
  geo.rotateX(-Math.PI / 2);
  const mat = new THREE.MeshBasicMaterial({
    color: 0xf2c97d,
    transparent: true,
    opacity: 0.0,
    side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.set(cen.x, box.min.y + 0.08, cen.z);
  viewer.scene.add(mesh);

  return {
    mesh,
    minY: box.min.y + 0.08,
    maxY: box.max.y + 0.4,
    dispose() {
      viewer.scene.remove(mesh);
      geo.dispose();
      mat.dispose();
    },
  };
}

// Smooth cinematic camera glide (yields immediately if user grabs the canvas)
function cinematicCameraArc(viewer, durationMs, { azimDelta = 0.42, polarStart = null, polarEnd = null, distMulStart = 1.08, distMulEnd = 0.96 } = {}, userGrabbedRef) {
  const cam = viewer.camera;
  const tgt = viewer.controls.target.clone();
  const offset = cam.position.clone().sub(tgt);
  const sph = new THREE.Spherical().setFromVector3(offset);
  const r0 = sph.radius * distMulStart;
  const r1 = sph.radius * distMulEnd;
  const th0 = sph.theta;
  const phi0 = polarStart != null ? polarStart : sph.phi;
  const phi1 = polarEnd != null ? polarEnd : sph.phi;

  return tween(
    durationMs,
    (k) => {
      if (userGrabbedRef.grabbed) return;
      const curSph = new THREE.Spherical(
        r0 + (r1 - r0) * k,
        phi0 + (phi1 - phi0) * k,
        th0 + azimDelta * k,
      );
      cam.position.copy(tgt).add(new THREE.Vector3().setFromSpherical(curSph));
      cam.lookAt(tgt);
      viewer.controls.update();
    },
    easeInOutSine,
  );
}

// Act 1: Precision blueprint reveal — plinth, staggered floors with golden scan plane, roof float-down
async function assembleVilla(viewer, userGrabbedRef) {
  const m = viewer.model;
  if (!m) return;

  const levels = [];
  m.traverse((o) => {
    const x = /^level_(\d+)$/.exec(o.name);
    if (x) levels.push([+x[1], o]);
  });
  levels.sort((a, b) => a[0] - b[0]);
  const roof = m.getObjectByName("roof");
  const site = m.getObjectByName("site");

  const ring = createScanRing(viewer);

  // Prep hidden starting state
  if (site) { site.scale.set(0.92, 0.001, 0.92); site.visible = true; }
  for (const [, lv] of levels) {
    lv.scale.set(1, 0.001, 1);
    lv.position.y = -0.35;
    lv.visible = false;
  }
  if (roof) {
    roof.visible = false;
    roof.position.y = 2.6;
  }

  // Kick off gentle sweeping camera intro in parallel with assembly
  const camIntro = cinematicCameraArc(
    viewer,
    3400,
    { azimDelta: 0.36, polarStart: 1.02, polarEnd: 1.14, distMulStart: 1.07, distMulEnd: 0.98 },
    userGrabbedRef,
  );

  // 1. Site & landscaped plinth bloom outward with golden ring pulse
  if (site) {
    await tween(760, (k) => {
      const s = 0.92 + 0.08 * k;
      site.scale.set(s, Math.max(0.001, k), s);
      ring.mesh.scale.setScalar(0.55 + 0.52 * k);
      ring.mesh.material.opacity = Math.sin(k * Math.PI) * 0.65;
    });
    site.scale.set(1, 1, 1);
  }

  // 2. Each floor glides up cleanly while the champagne-gold scan ring ascends past it
  for (let i = 0; i < levels.length; i++) {
    const [, lv] = levels[i];
    lv.visible = true;
    const yStart = ring.minY + (ring.maxY - ring.minY) * (i / Math.max(1, levels.length + 0.4));
    const yEnd = ring.minY + (ring.maxY - ring.minY) * ((i + 1) / Math.max(1, levels.length + 0.4));
    await tween(920, (k) => {
      lv.scale.y = Math.max(0.001, k);
      lv.position.y = -0.35 * (1 - k);
      ring.mesh.position.y = yStart + (yEnd - yStart) * k;
      ring.mesh.scale.setScalar(1.0 + Math.sin(k * Math.PI) * 0.08);
      ring.mesh.material.opacity = Math.sin(k * Math.PI) * 0.72;
      glowStorey(lv, Math.sin(k * Math.PI) * 0.24);
    });
    lv.scale.y = 1;
    lv.position.y = 0;
    glowStorey(lv, 0);
  }

  // 3. Roof settles smoothly from above with a refined golden lock-in shimmer
  if (roof) {
    roof.visible = true;
    await tween(840, (k) => {
      roof.position.y = 2.6 * (1 - k);
      ring.mesh.position.y = ring.maxY;
      ring.mesh.scale.setScalar(1.02 + 0.18 * k);
      ring.mesh.material.opacity = (1 - k) * 0.55;
      glowStorey(roof, Math.sin(k * Math.PI) * 0.22);
    });
    roof.position.y = 0;
    glowStorey(roof, 0);
  }

  ring.dispose();
  await camIntro;
}

export async function mountHero(host, caption) {
  if (!host) return;
  host.innerHTML = "";
  let Viewer3D;
  try { ({ Viewer3D } = await import("./viewer3d.js?v=p27")); } catch { return; }

  const viewer = new Viewer3D(host, { showcase: true });
  viewer.controls.autoRotateSpeed = 0.55;
  viewer.controls.enableZoom = false;
  viewer.controls.enablePan = false;

  const userGrabbedRef = { grabbed: false };
  viewer.controls.addEventListener("start", () => { userGrabbedRef.grabbed = true; });

  let k = 0;
  let busy = false;

  const show = async (first) => {
    if (busy || !document.body.contains(host)) return false;
    if (!first && (document.hidden || document.body.dataset.phase !== "compose")) return false;
    busy = true;
    const [url, label] = HOUSES[k % HOUSES.length];
    try {
      await viewer.load(url, { keepView: !first, front: [0, 1], zoom: 1.02, lift: 0.86 });

      // Ensure crisp vertex normals and warm balanced masonry tones
      viewer.model?.traverse((o) => {
        if (!o.isMesh || !o.geometry) return;
        if (!o.geometry.attributes?.normal) o.geometry.computeVertexNormals();
        for (const mat of [].concat(o.material || [])) {
          if (!mat) continue;
          if (mat.flatShading) { mat.flatShading = false; mat.needsUpdate = true; }
          if (!mat.color) continue;
          const hsl = {};
          mat.color.getHSL(hsl);
          if (hsl.l < 0.22 && !/glass|window|dark|iron|steel|black/i.test(mat.name || "")) {
            mat.color.setHSL(hsl.h, Math.min(0.55, hsl.s), Math.min(0.42, hsl.l + 0.16));
          }
        }
      });

      // Start in rich warm golden hour
      applyHeroLighting(viewer, 16.3);
      if (caption) caption.textContent = label;

      if (!reduced() && document.body.dataset.phase === "compose") {
        // Act 1: Cinematic staggered 3D assembly + golden scan ring
        viewer.controls.autoRotate = false;
        await assembleVilla(viewer, userGrabbedRef);

        // Act 2: Sweeping Golden Hour -> Amber Sunset -> Luxury Twilight glow!
        // Windows ignite, facade sconces bloom warm 2700K, camera sweeps low & cinematic
        const twilightArc = cinematicCameraArc(
          viewer,
          4400,
          { azimDelta: 0.48, polarStart: null, polarEnd: 1.18, distMulStart: 1.0, distMulEnd: 0.94 },
          userGrabbedRef,
        );
        const lightingSweep = tween(
          4400,
          (t) => {
            if (!document.body.contains(host) || document.body.dataset.phase !== "compose") return;
            const h = 16.3 + t * 3.15; // 4:18 PM -> 7:27 PM luxury architectural twilight
            applyHeroLighting(viewer, h);
          },
          easeInOutSine,
        );
        await Promise.all([twilightArc, lightingSweep]);

        // Act 3: Hand off to silky slow orbital glide so the illuminated twilight villa breathes
        if (!userGrabbedRef.grabbed) {
          viewer.controls.autoRotate = true;
          viewer.controls.autoRotateSpeed = 0.65;
        }
      }
      return true;
    } catch {
      return false;
    } finally {
      busy = false;
    }
  };

  if (!(await show(true))) return;
  if (reduced()) return;

  for (;;) {
    await wait(6500);
    if (!document.body.contains(host)) return;
    if (document.hidden || document.body.dataset.phase !== "compose") continue;
    // Gently sweep back toward warm golden hour before rising the next villa
    await tween(1200, (t) => {
      if (document.body.dataset.phase !== "compose") return;
      applyHeroLighting(viewer, 19.45 - t * 3.15);
    }, easeInOutSine);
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
