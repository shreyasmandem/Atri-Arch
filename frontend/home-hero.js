/* ═══════════════════════════════════════════════════════════════════════
   The homepage's live 3D Architectural Showreel Hero.

   A seamless 5-act interactive 3D showcase rendered live in Three.js:
     1. Precision Rise: champagne-gold scan ring + staggered floor-by-floor
        assembly in warm golden-hour sunlight
     2. Architectural Night Lighting: deep starry twilight with glowing
        2700K interior windows, warm facade wall-washers, architectural
        uplight cones & glowing streetlamps
     3. Live 3D Airflow & Breeze: translucent architectural glass mode with
        sweeping cyan/mint 3D cross-ventilation streamlines & wind particles
     4. Live 3D X-Ray MEP Services: glowing 3D water, drainage, power &
        lighting risers/branches with animated flow pulses
     5. Smooth return to golden hour & cycle to the next G+1 villa style.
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

function getHouseBox(model) {
  const box = new THREE.Box3();
  model?.traverse((o) => {
    if (o.isMesh && /^(level_|roof)/.test(o.name || o.parent?.name || "")) {
      box.expandByObject(o);
    }
  });
  if (box.isEmpty() && model) box.setFromObject(model);
  return box;
}

function glowStorey(group, strength) {
  group.traverse((o) => {
    if (!o.isMesh) return;
    for (const mat of [].concat(o.material || [])) {
      if (!mat?.emissive || mat.name === "glass" || mat.name === "light") continue;
      if (mat.userData._heroEm === undefined) {
        mat.userData._heroEm = { c: mat.emissive.getHex(), i: mat.emissiveIntensity || 0 };
      }
      if (strength > 0.008) {
        mat.emissive.setHex(0xe8bc6b);
        mat.emissiveIntensity = strength;
      } else {
        mat.emissive.setHex(mat.userData._heroEm.c);
        mat.emissiveIntensity = mat.userData._heroEm.i;
      }
    }
  });
}

// ── Act 2 FX: Dramatic Architectural Night Lighting Rig ──────────────────
function createNightRig(viewer) {
  const box = getHouseBox(viewer.model);
  const sz = box.getSize(new THREE.Vector3());
  const cen = box.getCenter(new THREE.Vector3());
  const group = new THREE.Group();
  group.name = "_hero_night_fx";
  const lights = [];
  const cones = [];
  const windowMats = [];

  // Collect glazed/window materials so we can ignite warm 2700K interior glow
  viewer.model?.traverse((o) => {
    if (!o.isMesh) return;
    for (const mat of [].concat(o.material || [])) {
      if (!mat) continue;
      if (/glass|glaz|window/i.test(mat.name || "") || (mat.transparent && mat.opacity < 0.75)) {
        if (!windowMats.includes(mat)) {
          mat.userData._origEm = mat.emissive ? mat.emissive.getHex() : 0;
          mat.userData._origEmI = mat.emissiveIntensity || 0;
          windowMats.push(mat);
        }
      }
    }
  });

  // Interior warm glow cores (Ground & Level 1)
  const coreSpecs = [
    [cen.x - sz.x * 0.22, box.min.y + sz.y * 0.28, cen.z + sz.z * 0.14, 0xffb866, 9.0, 14],
    [cen.x + sz.x * 0.22, box.min.y + sz.y * 0.28, cen.z - sz.z * 0.12, 0xffc67d, 9.0, 14],
    [cen.x, box.min.y + sz.y * 0.66, cen.z + sz.z * 0.10, 0xffbe6e, 10.5, 16],
  ];
  for (const [x, y, z, col, maxI, dist] of coreSpecs) {
    const pt = new THREE.PointLight(col, 0, dist, 1.45);
    pt.position.set(x, y, z);
    group.add(pt);
    lights.push({ light: pt, maxI });
  }

  // Architectural exterior facade wall-washers & uplight cones
  const padX = sz.x * 0.56;
  const padZ = sz.z * 0.56;
  const washSpecs = [
    [cen.x - sz.x * 0.28, box.min.y + 1.8, cen.z + padZ, 0xffb35c, 7.5, 13],
    [cen.x + sz.x * 0.28, box.min.y + 1.8, cen.z + padZ, 0xffb35c, 7.5, 13],
    [cen.x + padX, box.min.y + 2.2, cen.z, 0xffc278, 6.5, 13],
    [cen.x - padX, box.min.y + 2.2, cen.z, 0xffc278, 6.5, 13],
    [cen.x, box.min.y + 2.4, cen.z - padZ, 0xffc278, 6.0, 13],
  ];
  const coneGeo = new THREE.ConeGeometry(1.15, 3.1, 20, 1, true);
  for (const [x, y, z, col, maxI, dist] of washSpecs) {
    const pt = new THREE.PointLight(col, 0, dist, 1.5);
    pt.position.set(x, y, z);
    group.add(pt);
    lights.push({ light: pt, maxI });

    const cMat = new THREE.MeshBasicMaterial({
      color: 0xffc878,
      transparent: true,
      opacity: 0.0,
      side: THREE.DoubleSide,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const cone = new THREE.Mesh(coneGeo, cMat);
    cone.position.set(x * 0.92 + cen.x * 0.08, box.min.y + 1.55, z * 0.92 + cen.z * 0.08);
    group.add(cone);
    cones.push(cMat);
  }

  viewer.scene.add(group);

  return {
    setStrength(s) {
      const k = Math.max(0, Math.min(1, s));
      for (const item of lights) item.light.intensity = item.maxI * k;
      for (const cm of cones) cm.opacity = 0.095 * k;
      for (const wm of windowMats) {
        if (!wm.emissive) continue;
        if (k > 0.02) {
          wm.emissive.setHex(0xffc773);
          wm.emissiveIntensity = 0.92 * k;
        } else {
          wm.emissive.setHex(wm.userData._origEm || 0);
          wm.emissiveIntensity = wm.userData._origEmI || 0;
        }
      }
    },
    dispose() {
      this.setStrength(0);
      viewer.scene.remove(group);
      coneGeo.dispose();
      for (const cm of cones) cm.dispose();
    },
  };
}

// ── Translucent Architectural X-Ray Glass Toggle ─────────────────────────
function createXrayController(viewer) {
  const saved = [];
  const edges = new THREE.Group();
  edges.name = "_hero_xray_edges";
  const edgeMat = new THREE.LineBasicMaterial({
    color: 0x6ec5ff,
    transparent: true,
    opacity: 0.0,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });

  viewer.model?.traverse((o) => {
    if (!o.isMesh || !o.geometry) return;
    const isHouse = /^(level_|roof)/.test(o.name || o.parent?.name || "");
    for (const mat of [].concat(o.material || [])) {
      if (!mat || saved.some((s) => s.mat === mat)) continue;
      saved.push({
        mat,
        transparent: mat.transparent,
        opacity: mat.opacity,
        depthWrite: mat.depthWrite,
        color: mat.color ? mat.color.getHex() : null,
        emissive: mat.emissive ? mat.emissive.getHex() : null,
        emissiveIntensity: mat.emissiveIntensity || 0,
        isHouse,
      });
    }
    if (isHouse && o.geometry.attributes?.position?.count < 6000) {
      try {
        const eg = new THREE.EdgesGeometry(o.geometry, 32);
        const ln = new THREE.LineSegments(eg, edgeMat);
        o.updateWorldMatrix(true, false);
        ln.applyMatrix4(o.matrixWorld);
        edges.add(ln);
      } catch {}
    }
  });
  viewer.scene.add(edges);

  return {
    setAmount(k) {
      const a = Math.max(0, Math.min(1, k));
      edgeMat.opacity = a * 0.34;
      for (const s of saved) {
        if (a <= 0.01) {
          s.mat.transparent = s.transparent;
          s.mat.opacity = s.opacity;
          s.mat.depthWrite = s.depthWrite;
          if (s.color != null && s.mat.color) s.mat.color.setHex(s.color);
          if (s.emissive != null && s.mat.emissive) {
            s.mat.emissive.setHex(s.emissive);
            s.mat.emissiveIntensity = s.emissiveIntensity;
          }
        } else {
          s.mat.transparent = true;
          s.mat.depthWrite = false;
          const targetOp = s.isHouse ? 0.16 : 0.22;
          s.mat.opacity = s.opacity + (targetOp - s.opacity) * a;
          if (s.mat.emissive) {
            s.mat.emissive.setHex(0x1e5c8c);
            s.mat.emissiveIntensity = 0.28 * a;
          }
        }
        s.mat.needsUpdate = true;
      }
    },
    dispose() {
      this.setAmount(0);
      viewer.scene.remove(edges);
      edges.traverse((o) => o.geometry?.dispose?.());
      edgeMat.dispose();
    },
  };
}

// ── Act 3 FX: Live 3D Cross-Ventilation Airflow Streamlines ──────────────
function createAirflowFX(viewer) {
  const box = getHouseBox(viewer.model);
  const sz = box.getSize(new THREE.Vector3());
  const cen = box.getCenter(new THREE.Vector3());
  const group = new THREE.Group();
  group.name = "_hero_airflow_fx";

  const curves = [];
  const ribbonMats = [];
  const particles = [];
  const geos = [];

  const rows = [
    box.min.y + sz.y * 0.26,
    box.min.y + sz.y * 0.44,
    box.min.y + sz.y * 0.68,
    box.min.y + sz.y * 0.84,
  ];
  const palette = [0x38bdf8, 0x22d3ee, 0x5eead4, 0x67e8f9];

  rows.forEach((yBase, rIdx) => {
    for (let j = -1; j <= 1; j++) {
      const xOff = cen.x + j * sz.x * 0.26;
      const zIn = box.max.z + sz.z * 0.48;
      const zOut = box.min.z - sz.z * 0.45;
      const swirl = (j === 0 ? 0.55 : -j * 0.45) * (rIdx % 2 === 0 ? 1 : -1);
      const pts = [
        new THREE.Vector3(xOff - swirl * 0.9, yBase - 0.15, zIn),
        new THREE.Vector3(xOff + swirl * 0.35, yBase + 0.22, cen.z + sz.z * 0.22),
        new THREE.Vector3(xOff - swirl * 0.45, yBase + 0.05, cen.z - sz.z * 0.05),
        new THREE.Vector3(xOff + swirl * 0.55, yBase + 0.35, cen.z - sz.z * 0.28),
        new THREE.Vector3(xOff + swirl * 0.95, yBase + 0.52, zOut),
      ];
      const curve = new THREE.CatmullRomCurve3(pts);
      curves.push(curve);

      const tubeGeo = new THREE.TubeGeometry(curve, 44, 0.045, 6, false);
      const col = palette[(rIdx + j + 4) % palette.length];
      const rMat = new THREE.MeshBasicMaterial({
        color: col,
        transparent: true,
        opacity: 0.0,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      group.add(new THREE.Mesh(tubeGeo, rMat));
      ribbonMats.push(rMat);
      geos.push(tubeGeo);

      // 3 glowing breeze pulses travelling along each streamline
      for (let p = 0; p < 3; p++) {
        const pGeo = new THREE.SphereGeometry(0.11, 10, 10);
        const pMat = new THREE.MeshBasicMaterial({
          color: 0xe0faff,
          transparent: true,
          opacity: 0.0,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
        });
        const pm = new THREE.Mesh(pGeo, pMat);
        group.add(pm);
        particles.push({ mesh: pm, mat: pMat, curve, offset: (p / 3 + (rIdx * 0.17 + j * 0.11)) % 1 });
        geos.push(pGeo);
      }
    }
  });

  viewer.scene.add(group);
  let opacity = 0;

  return {
    setOpacity(v) {
      opacity = Math.max(0, Math.min(1, v));
      for (const m of ribbonMats) m.opacity = opacity * 0.52;
      for (const p of particles) p.mat.opacity = opacity * 0.95;
    },
    tick(sec) {
      if (opacity <= 0.01) return;
      for (const p of particles) {
        const u = (p.offset + sec * 0.36) % 1;
        p.curve.getPointAt(u, p.mesh.position);
        const edgeFade = Math.sin(u * Math.PI);
        p.mat.opacity = opacity * edgeFade * 0.95;
      }
    },
    dispose() {
      viewer.scene.remove(group);
      for (const g of geos) g.dispose();
      for (const m of ribbonMats) m.dispose();
      for (const p of particles) p.mat.dispose();
    },
  };
}

// ── Act 4 FX: Live 3D X-Ray MEP Service Conduits (Water/Drain/Power/LED) ─
function createMepFX(viewer) {
  const box = getHouseBox(viewer.model);
  const sz = box.getSize(new THREE.Vector3());
  const cen = box.getCenter(new THREE.Vector3());
  const group = new THREE.Group();
  group.name = "_hero_mep_fx";

  const y0 = box.min.y + 0.35;
  const y1 = box.min.y + sz.y * 0.46;
  const yTop = box.max.y + 0.15;
  const xL = cen.x - sz.x * 0.32;
  const xR = cen.x + sz.x * 0.32;
  const zF = cen.z + sz.z * 0.32;
  const zB = cen.z - sz.z * 0.30;

  const specs = [
    // Cyan Fresh Water riser + wet-core branches
    { col: 0x38bdf8, pts: [[xR + 0.4, y0, zF], [xR, y0, zB], [xR, yTop, zB], [xR - 0.8, yTop, zB]] },
    { col: 0x38bdf8, pts: [[xR, y1, zB], [cen.x, y1, zB], [xL, y1, zB]] },
    // Amber 110mm SWR Drainage stack
    { col: 0xf59e0b, pts: [[xL, y1, zB], [xL, y0, zB], [xL, y0, zF + 0.5]] },
    // Gold Electrical Main DB -> 6A circuits
    { col: 0xfacc15, pts: [[cen.x, y0, zF + 0.4], [cen.x, y0 + 1.4, cen.z], [xL, y0 + 1.4, cen.z], [xL, y1 + 1.2, zF]] },
    // Coral 16A Heavy AC/Geyser/Kitchen trunk
    { col: 0xf87171, pts: [[cen.x, y0 + 1.4, cen.z], [xR, y0 + 1.4, cen.z], [xR, y1 + 1.2, zF]] },
    // Warm White Ceiling LED Lighting grid
    { col: 0xfef08a, pts: [[xL, y1 - 0.25, zF], [xR, y1 - 0.25, zF], [xR, y1 - 0.25, zB], [xL, y1 - 0.25, zB]] },
  ];

  const mats = [];
  const pulses = [];
  const geos = [];

  for (let i = 0; i < specs.length; i++) {
    const { col, pts } = specs[i];
    const vecs = pts.map(([x, y, z]) => new THREE.Vector3(x, y, z));
    const curve = new THREE.CatmullRomCurve3(vecs, false, "catmullrom", 0.08);
    const tGeo = new THREE.TubeGeometry(curve, 36, 0.06, 8, false);
    const tMat = new THREE.MeshBasicMaterial({
      color: col,
      transparent: true,
      opacity: 0.0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    group.add(new THREE.Mesh(tGeo, tMat));
    mats.push(tMat);
    geos.push(tGeo);

    for (let p = 0; p < 2; p++) {
      const pGeo = new THREE.SphereGeometry(0.13, 10, 10);
      const pMat = new THREE.MeshBasicMaterial({
        color: 0xffffff,
        transparent: true,
        opacity: 0.0,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const pm = new THREE.Mesh(pGeo, pMat);
      group.add(pm);
      pulses.push({ mesh: pm, mat: pMat, curve, offset: (p * 0.5 + i * 0.19) % 1 });
      geos.push(pGeo);
    }
  }

  viewer.scene.add(group);
  let opacity = 0;

  return {
    setOpacity(v) {
      opacity = Math.max(0, Math.min(1, v));
      for (const m of mats) m.opacity = opacity * 0.88;
      for (const p of pulses) p.mat.opacity = opacity * 0.95;
    },
    tick(sec) {
      if (opacity <= 0.01) return;
      for (const p of pulses) {
        const u = (p.offset + sec * 0.34) % 1;
        p.curve.getPointAt(u, p.mesh.position);
      }
    },
    dispose() {
      viewer.scene.remove(group);
      for (const g of geos) g.dispose();
      for (const m of mats) m.dispose();
      for (const p of pulses) p.mat.dispose();
    },
  };
}

// Keep architectural masonry & louvers richly lit across golden hour & deep starry night
function applyHeroLighting(viewer, hour) {
  viewer.setTimeOfDay(hour);
  const nightMix = Math.max(0, Math.min(1, (hour - 17.2) / 2.6));
  if (viewer.hemi) {
    const floorHemi = 1.26 - nightMix * 0.44; // 1.26 day -> 0.82 sculpted night
    viewer.hemi.intensity = Math.max(viewer.hemi.intensity || 0, floorHemi);
  }
  if (viewer.fill) {
    viewer.fill.color?.setHex?.(nightMix > 0.4 ? 0xaec6f5 : 0xcbd9ff);
    viewer.fill.intensity = Math.max(viewer.fill.intensity || 0, 0.78 - nightMix * 0.16);
  }
  if (viewer.renderer) {
    viewer.renderer.toneMappingExposure = 1.2 + nightMix * 0.16;
  }
}

function createScanRing(viewer) {
  const box = getHouseBox(viewer.model);
  const size = box.getSize(new THREE.Vector3());
  const cen = box.getCenter(new THREE.Vector3());
  const rOut = Math.max(size.x, size.z) * 0.62;
  const geo = new THREE.RingGeometry(rOut - 0.16, rOut, 64);
  geo.rotateX(-Math.PI / 2);
  const mat = new THREE.MeshBasicMaterial({
    color: 0xf4cc80,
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
    maxY: box.max.y + 0.35,
    dispose() {
      viewer.scene.remove(mesh);
      geo.dispose();
      mat.dispose();
    },
  };
}

function cinematicCameraArc(viewer, durationMs, { azimDelta = 0.42, polarEnd = null, distMulEnd = 1.0 } = {}, userGrabbedRef) {
  const cam = viewer.camera;
  const tgt = viewer.controls.target.clone();
  const sph = new THREE.Spherical().setFromVector3(cam.position.clone().sub(tgt));
  const r0 = sph.radius;
  const r1 = sph.radius * distMulEnd;
  const th0 = sph.theta;
  const phi0 = sph.phi;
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

  if (site) { site.scale.set(0.92, 0.001, 0.92); site.visible = true; }
  for (const [, lv] of levels) { lv.scale.set(1, 0.001, 1); lv.position.y = -0.3; lv.visible = false; }
  if (roof) { roof.visible = false; roof.position.y = 2.4; }

  const camIntro = cinematicCameraArc(viewer, 2700, { azimDelta: 0.34, polarEnd: 1.12, distMulEnd: 0.96 }, userGrabbedRef);

  if (site) {
    await tween(600, (k) => {
      const s = 0.92 + 0.08 * k;
      site.scale.set(s, Math.max(0.001, k), s);
      ring.mesh.scale.setScalar(0.55 + 0.5 * k);
      ring.mesh.material.opacity = Math.sin(k * Math.PI) * 0.7;
    });
    site.scale.set(1, 1, 1);
  }
  for (let i = 0; i < levels.length; i++) {
    const [, lv] = levels[i];
    lv.visible = true;
    const yStart = ring.minY + (ring.maxY - ring.minY) * (i / Math.max(1, levels.length + 0.4));
    const yEnd = ring.minY + (ring.maxY - ring.minY) * ((i + 1) / Math.max(1, levels.length + 0.4));
    await tween(760, (k) => {
      lv.scale.y = Math.max(0.001, k);
      lv.position.y = -0.3 * (1 - k);
      ring.mesh.position.y = yStart + (yEnd - yStart) * k;
      ring.mesh.material.opacity = Math.sin(k * Math.PI) * 0.78;
      glowStorey(lv, Math.sin(k * Math.PI) * 0.26);
    });
    lv.scale.y = 1;
    lv.position.y = 0;
    glowStorey(lv, 0);
  }
  if (roof) {
    roof.visible = true;
    await tween(700, (k) => {
      roof.position.y = 2.4 * (1 - k);
      ring.mesh.position.y = ring.maxY;
      ring.mesh.scale.setScalar(1.0 + 0.2 * k);
      ring.mesh.material.opacity = (1 - k) * 0.6;
      glowStorey(roof, Math.sin(k * Math.PI) * 0.22);
    });
    roof.position.y = 0;
    glowStorey(roof, 0);
  }
  ring.dispose();
  await camIntro;
}

export async function mountHero(host) {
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
  let activeAirFX = null;
  let activeMepFX = null;

  // Drive smooth 60fps particle animation for Airflow & MEP acts
  const tStart = performance.now();
  const animParticles = () => {
    if (!document.body.contains(host)) return;
    const sec = (performance.now() - tStart) * 0.001;
    activeAirFX?.tick(sec);
    activeMepFX?.tick(sec);
    requestAnimationFrame(animParticles);
  };
  requestAnimationFrame(animParticles);

  const show = async (first) => {
    if (busy || !document.body.contains(host)) return false;
    if (!first && (document.hidden || document.body.dataset.phase !== "compose")) return false;
    busy = true;
    const [url] = HOUSES[k % HOUSES.length];
    let nightRig = null;
    let xray = null;
    let airFX = null;
    let mepFX = null;

    try {
      await viewer.load(url, { keepView: !first, front: [0, 1], zoom: 1.02, lift: 0.86 });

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

      applyHeroLighting(viewer, 16.35);

      if (!reduced() && document.body.dataset.phase === "compose") {
        viewer.controls.autoRotate = false;

        // ── ACT 1: Golden-Hour Precision Rise ──────────────────────────
        await assembleVilla(viewer, userGrabbedRef);

        nightRig = createNightRig(viewer);
        xray = createXrayController(viewer);
        airFX = createAirflowFX(viewer);
        mepFX = createMepFX(viewer);
        activeAirFX = airFX;
        activeMepFX = mepFX;

        // ── ACT 2: Luxury Architectural Night Lighting ─────────────────
        // Deep starry sky + glowing 2700K interior windows + warm facade uplight cones
        await Promise.all([
          cinematicCameraArc(viewer, 3200, { azimDelta: 0.46, polarEnd: 1.18, distMulEnd: 0.94 }, userGrabbedRef),
          tween(3200, (t) => {
            if (document.body.dataset.phase !== "compose") return;
            applyHeroLighting(viewer, 16.35 + t * 4.1); // 4:20 PM -> 8:27 PM starry night!
            nightRig.setStrength(Math.pow(t, 1.3));
          }, easeInOutSine),
        ]);
        await wait(1400);

        // ── ACT 3: Live 3D Cross-Ventilation Airflow Ribbons ───────────
        // Building glides into cool translucent X-Ray glass while cyan breeze streams sweep through
        await Promise.all([
          cinematicCameraArc(viewer, 2400, { azimDelta: 0.44, polarEnd: 1.06, distMulEnd: 1.04 }, userGrabbedRef),
          tween(1500, (t) => {
            if (document.body.dataset.phase !== "compose") return;
            nightRig.setStrength(1 - t * 0.7);
            xray.setAmount(t);
            airFX.setOpacity(t);
          }, easeInOutSine),
        ]);
        await wait(1800);

        // ── ACT 4: Live 3D X-Ray MEP Service Lines ─────────────────────
        // Airflow fades smoothly into glowing Water / Drainage / Power / Lighting conduits
        await Promise.all([
          cinematicCameraArc(viewer, 2400, { azimDelta: 0.46, polarEnd: 1.02, distMulEnd: 1.0 }, userGrabbedRef),
          tween(1300, (t) => {
            if (document.body.dataset.phase !== "compose") return;
            airFX.setOpacity(1 - t);
            mepFX.setOpacity(t);
          }, easeInOutSine),
        ]);
        await wait(1900);

        // ── ACT 5: Restore Architectural Night Glow -> Golden Dawn ─────
        await Promise.all([
          cinematicCameraArc(viewer, 1800, { azimDelta: 0.32, polarEnd: 1.14, distMulEnd: 1.0 }, userGrabbedRef),
          tween(1600, (t) => {
            if (document.body.dataset.phase !== "compose") return;
            mepFX.setOpacity(1 - t);
            xray.setAmount(1 - t);
            nightRig.setStrength(0.3 + t * 0.7);
          }, easeInOutSine),
        ]);

        if (!userGrabbedRef.grabbed) {
          viewer.controls.autoRotate = true;
          viewer.controls.autoRotateSpeed = 0.65;
        }
        await wait(2400);

        // Sweep cleanly back to warm golden hour for next villa
        await tween(1200, (t) => {
          if (document.body.dataset.phase !== "compose") return;
          nightRig.setStrength(1 - t);
          applyHeroLighting(viewer, 20.45 - t * 4.1);
        }, easeInOutSine);
      }
      return true;
    } catch {
      return false;
    } finally {
      activeAirFX = null;
      activeMepFX = null;
      nightRig?.dispose();
      xray?.dispose();
      airFX?.dispose();
      mepFX?.dispose();
      busy = false;
    }
  };

  if (!(await show(true))) return;
  if (reduced()) return;

  for (;;) {
    await wait(300);
    if (!document.body.contains(host)) return;
    if (document.hidden || document.body.dataset.phase !== "compose") {
      await wait(1000);
      continue;
    }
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
