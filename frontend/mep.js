/* ═══════════════════════════════════════════════════════════════════════
   MepView — Interactive 3D X-Ray & 2D Architectural MEP Services Simulator

   Renders color-coded, animated building service networks directly from the
   actual generated FloorPlan geometry:
   • WATER (Fresh Water Supply in electric cyan #38e0ff + Drainage/Soil in
     warm amber #ff8c38): UG Sump -> vertical wet-core riser -> OHT -> branches
     to every Bathroom, Toilet, Kitchen & Utility + soil stack to Inspection Chambers.
   • CURRENT / POWER (Main service & 6A socket circuits in luminous gold #ffd447
     + dedicated 16A AC/Geyser/Kitchen heavy loads in coral-red #ff6b4a):
     Front EB Meter -> Ground MDB -> vertical riser -> Floor Sub-DB -> room circuits.
   • LIGHTING (Warm champagne #ffe89a ceiling loops & glowing fixture nodes):
     Switchboards -> ceiling cove/downlight grids + exterior facade washers & gate lights.
   • ALL MEP: All systems overlaid inside the translucent 3D X-ray architectural shell.
   ═══════════════════════════════════════════════════════════════════════ */

import * as THREE from "three";

const SYS_META = {
  water: {
    title: "Water & Drainage",
    color: "#38e0ff",
    note: "UG Sump → 25 mm CPVC riser → OHT + 20 mm wet branches (cyan) · 110 mm SWR drainage stack → Inspection Chambers (amber).",
  },
  power: {
    title: "Power & Current",
    color: "#ffd447",
    note: "EB Meter → Main DB → 2.5 mm² 6A socket loops (gold) · Dedicated 4.0 mm² 16A AC, geyser & kitchen heavy circuits (coral).",
  },
  lighting: {
    title: "Lighting Circuits",
    color: "#fff0b3",
    note: "1.5 mm² lighting circuits from room switchboards → ceiling LED downlight grids, cove loops & exterior gate/facade washers.",
  },
  mep: {
    title: "All MEP Services",
    color: "#7dd3fc",
    note: "Combined Water, Drainage, Power/Current & Lighting service networks routed cleanly through wet cores and structural risers.",
  },
};

const WET_TYPES = new Set(["bathroom", "toilet", "powder", "kitchen", "utility", "laundry"]);
const HEAVY_AC_TYPES = new Set(["living", "master_bedroom", "bedroom", "guest_bedroom", "children_bedroom", "family", "home_theatre", "study"]);
const OUTDOOR_TYPES = new Set(["balcony", "terrace", "verandah", "courtyard"]);

function roomBBox(r) {
  const pts = r.polygon || [];
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of pts) {
    const x = p.x ?? p[0], y = p.y ?? p[1];
    if (x < x0) x0 = x; if (x > x1) x1 = x;
    if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  return { x0, y0, x1, y1, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, w: x1 - x0, h: y1 - y0 };
}

function siteBBox(plan) {
  const pts = plan?.site?.boundary || [];
  if (!pts.length) return { x0: 0, y0: 0, x1: 12, y1: 18, cx: 6, cy: 9, w: 12, h: 18 };
  return roomBBox({ polygon: pts });
}

/** Compute deterministic, realistic architectural MEP runs from actual FloorPlan geometry. */
function computeMepNetwork(plan) {
  const levels = plan?.levels || [];
  const sb = siteBBox(plan);
  const road = (plan?.site?.road_directions?.[0] || "N").toUpperCase();

  // Front gate / utility entry point on the road-facing boundary
  const gatePt = road.includes("S") ? [sb.cx, sb.y0 + 0.4]
    : road.includes("E") ? [sb.x1 - 0.4, sb.cy]
    : road.includes("W") ? [sb.x0 + 0.4, sb.cy]
    : [sb.cx, sb.y1 - 0.4];

  // Underground sump near front-right setback, septic/sewer IC near opposite setback
  const sumpPt = road.includes("S") ? [sb.x1 - 1.2, sb.y0 + 1.1]
    : road.includes("E") ? [sb.x1 - 1.1, sb.y1 - 1.2]
    : road.includes("W") ? [sb.x0 + 1.1, sb.y0 + 1.2]
    : [sb.x1 - 1.2, sb.y1 - 1.1];
  const sewerPt = road.includes("S") ? [sb.x0 + 1.0, sb.y0 + 0.5]
    : road.includes("E") ? [sb.x1 - 0.5, sb.y0 + 1.0]
    : road.includes("W") ? [sb.x0 + 0.5, sb.y1 - 1.0]
    : [sb.x0 + 1.0, sb.y1 - 0.5];

  // Find primary wet riser anchor (centroid of ground wet rooms, else stair/rear corner)
  const allWet = [];
  let stairAnchor = null;
  let dbAnchor = null;
  for (const lv of levels) {
    for (const r of lv.rooms || []) {
      const bb = roomBBox(r);
      if (WET_TYPES.has(r.type)) allWet.push({ level: lv.index, r, bb });
      if (lv.index === 0 && r.type === "staircase" && !stairAnchor) stairAnchor = [bb.cx, bb.cy];
      if (lv.index === 0 && (r.type === "foyer" || r.type === "living") && !dbAnchor) {
        dbAnchor = [bb.x0 + 0.35, bb.cy];
      }
    }
  }
  const wetRiser = allWet.length
    ? [allWet[0].bb.x0 + 0.22, allWet[0].bb.y0 + 0.22]
    : [sb.cx - 1.5, sb.cy - 1.5];
  const drainStack = [wetRiser[0] + 0.28, wetRiser[1]];
  const elecRiser = stairAnchor || dbAnchor || [sb.cx, sb.cy];

  const pipes = []; // { sys: 'water'|'drain'|'power'|'heavy'|'lighting', level, pts: [[x,y,z]...], label }
  const nodes = []; // { sys, level, pos: [x,y,z], tag, detail }

  const PLINTH = 0.45;
  const lvBases = [];
  let yCur = PLINTH;
  for (const lv of levels) {
    lvBases.push(yCur);
    yCur += (lv.floor_to_floor || 3.15);
  }
  const roofY = yCur + 0.35;

  // ── 1. WATER SUPPLY (Cyan) & DRAINAGE (Amber) ──
  // UG Sump -> Ground wet riser -> vertical stack up to Roof OHT
  nodes.push({ sys: "water", level: 0, pos: [sumpPt[0], 0.12, sumpPt[1]], tag: "UG SUMP", detail: "5,000 L RCC Sump + 1 HP Pump" });
  nodes.push({ sys: "water", level: Math.max(0, levels.length - 1), pos: [wetRiser[0], roofY + 0.75, wetRiser[1]], tag: "OHT", detail: "1,500 L Overhead Tank" });
  pipes.push({
    sys: "water", level: -1, label: "Main Rising Line (25mm CPVC)",
    pts: [
      [sumpPt[0], 0.15, sumpPt[1]],
      [wetRiser[0], 0.15, sumpPt[1]],
      [wetRiser[0], 0.15, wetRiser[1]],
      [wetRiser[0], roofY + 0.75, wetRiser[1]],
    ],
  });
  // Vertical Drainage Soil Stack -> Ground IC -> Municipal Sewer
  nodes.push({ sys: "drain", level: 0, pos: [sewerPt[0], 0.10, sewerPt[1]], tag: "SEWER IC", detail: "Inspection Chamber → Municipal Line" });
  pipes.push({
    sys: "drain", level: -1, label: "Soil & Waste Stack (110mm SWR)",
    pts: [
      [drainStack[0], lvBases[lvBases.length - 1] + 0.12, drainStack[1]],
      [drainStack[0], 0.12, drainStack[1]],
      [sewerPt[0], 0.12, drainStack[1]],
      [sewerPt[0], 0.12, sewerPt[1]],
    ],
  });

  // ── 2. POWER / CURRENT (Gold & Coral 16A) ──
  nodes.push({ sys: "power", level: 0, pos: [gatePt[0], 1.35, gatePt[1]], tag: "EB METER", detail: "3-Phase Incoming Meter Board" });
  pipes.push({
    sys: "power", level: -1, label: "Armoured Incoming Main & Riser",
    pts: [
      [gatePt[0], 0.25, gatePt[1]],
      [elecRiser[0], 0.25, gatePt[1]],
      [elecRiser[0], 0.25, elecRiser[1]],
      [elecRiser[0], lvBases[lvBases.length - 1] + 1.55, elecRiser[1]],
    ],
  });

  let wetCount = 0;
  let acCount = 0;
  let lightFixtures = 0;
  let powerCircuits = 0;

  levels.forEach((lv, li) => {
    const base = lvBases[li];
    const f2f = lv.floor_to_floor || 3.15;
    const ceilY = base + f2f - 0.28;
    const swY = base + 1.25;
    const pipeY = base + 0.85;
    const drainY = base + 0.12;

    nodes.push({
      sys: "power", level: li, pos: [elecRiser[0], base + 1.55, elecRiser[1]],
      tag: li === 0 ? "MAIN DB" : `L${li} DB`,
      detail: li === 0 ? "8-Way TPN DB + 30mA RCCB" : `Floor ${li} Sub-DB + MCBs`,
    });

    for (const r of lv.rooms || []) {
      if (r.type === "shaft" || r.type === "corridor" || r.type === "lobby") continue;
      const bb = roomBBox(r);
      const isWet = WET_TYPES.has(r.type);
      const isOut = OUTDOOR_TYPES.has(r.type);

      // Wet room water & drainage branches (orthogonal Manhattan routing!)
      if (isWet) {
        wetCount++;
        const fixX = bb.x0 + Math.min(0.45, bb.w * 0.25);
        const fixY = bb.y1 - Math.min(0.45, bb.h * 0.25);
        pipes.push({
          sys: "water", level: li, label: `${r.name} Supply (20mm CPVC)`,
          pts: [
            [wetRiser[0], pipeY, wetRiser[1]],
            [fixX, pipeY, wetRiser[1]],
            [fixX, pipeY, fixY],
          ],
        });
        pipes.push({
          sys: "drain", level: li, label: `${r.name} Drainage (75/110mm SWR)`,
          pts: [
            [bb.cx, drainY, bb.cy],
            [bb.cx, drainY, drainStack[1]],
            [drainStack[0], drainY, drainStack[1]],
          ],
        });
        nodes.push({ sys: "water", level: li, pos: [fixX, pipeY, fixY], tag: r.type === "kitchen" ? "SINK" : "WET", detail: `${r.name} Hot/Cold CPVC` });
      }

      // Electrical Power Circuits (DB -> ceiling run -> drop to room switchboard)
      if (!isOut) {
        powerCircuits++;
        const sbX = bb.x0 + 0.25;
        const sbY = bb.cy;
        pipes.push({
          sys: "power", level: li, label: `${r.name} 6A Socket Circuit`,
          pts: [
            [elecRiser[0], ceilY - 0.08, elecRiser[1]],
            [sbX, ceilY - 0.08, elecRiser[1]],
            [sbX, ceilY - 0.08, sbY],
            [sbX, swY, sbY],
          ],
        });
        // Dedicated 16A heavy load line for AC rooms, Kitchen & Bathrooms (geyser)
        if (HEAVY_AC_TYPES.has(r.type) || r.type === "kitchen" || r.type === "bathroom") {
          acCount++;
          const acX = bb.x1 - 0.25;
          const acY = bb.y1 - 0.35;
          pipes.push({
            sys: "heavy", level: li,
            label: `${r.name} 16A ${r.type === "kitchen" ? "Appliance" : r.type === "bathroom" ? "Geyser" : "AC"} Line`,
            pts: [
              [elecRiser[0], ceilY - 0.04, elecRiser[1]],
              [elecRiser[0], ceilY - 0.04, acY],
              [acX, ceilY - 0.04, acY],
              [acX, base + 2.25, acY],
            ],
          });
          nodes.push({
            sys: "heavy", level: li, pos: [acX, base + 2.25, acY],
            tag: r.type === "kitchen" ? "16A" : r.type === "bathroom" ? "GYSR" : "AC",
            detail: `${r.name} Dedicated 4.0mm² 16A`,
          });
        }

        // Lighting Circuits (Switchboard -> Ceiling fixture grid / cove loop)
        const cols = bb.w >= 4.2 ? 2 : 1;
        const rows = bb.h >= 4.2 ? 2 : 1;
        const ptsL = [[sbX, swY, sbY], [sbX, ceilY, sbY]];
        for (let ci = 0; ci < cols; ci++) {
          for (let ri = 0; ri < rows; ri++) {
            const lx = bb.x0 + bb.w * ((ci + 0.5) / cols);
            const ly = bb.y0 + bb.h * ((ri + 0.5) / rows);
            ptsL.push([lx, ceilY, ly]);
            lightFixtures++;
            nodes.push({ sys: "lighting", level: li, pos: [lx, ceilY, ly], tag: "LED", detail: `${r.name} 2700K LED Fixture` });
          }
        }
        pipes.push({ sys: "lighting", level: li, label: `${r.name} Lighting Loop`, pts: ptsL });
      }
    }
  });

  // Exterior compound gate & garden bollard lighting loop on Ground
  pipes.push({
    sys: "lighting", level: 0, label: "Exterior Gate & Landscape Loop",
    pts: [
      [elecRiser[0], PLINTH + 1.25, elecRiser[1]],
      [gatePt[0] - 1.2, 0.35, gatePt[1]],
      [gatePt[0] + 1.2, 0.35, gatePt[1]],
    ],
  });
  lightFixtures += 2;

  const estKw = (2.2 + acCount * 1.45 + lightFixtures * 0.015).toFixed(1);
  return {
    pipes,
    nodes,
    stats: {
      wetCount,
      acCount,
      powerCircuits,
      lightFixtures,
      estKw,
      sumpL: levels.length >= 2 ? "6,000 L" : "4,000 L",
      ohtL: levels.length >= 2 ? "2,000 L" : "1,500 L",
    },
  };
}

const SYS_COLOR = {
  water: 0x38e0ff,
  drain: 0xff8c38,
  power: 0xffd447,
  heavy: 0xff6247,
  lighting: 0xfff0b3,
};

const SYS_HEX = {
  water: "#38e0ff",
  drain: "#ff8c38",
  power: "#ffd447",
  heavy: "#ff6247",
  lighting: "#fff0b3",
};

function matchesMode(sys, mode) {
  if (mode === "mep") return true;
  if (mode === "water") return sys === "water" || sys === "drain";
  if (mode === "power") return sys === "power" || sys === "heavy";
  if (mode === "lighting") return sys === "lighting";
  return true;
}

export class MepView {
  constructor(host, { plan, glbUrl, mode = "water", level = 0, viewDim = "3d" } = {}) {
    this.host = host;
    this.plan = plan;
    this.glbUrl = glbUrl;
    this.mode = mode;
    this.level = level;
    this.viewDim = viewDim; // "3d" (X-ray Three.js) or "2d" (CAD schematic)
    this.network = computeMepNetwork(plan);
    this.viewer = null;
    this.mepGroup = null;
    this.pulses = [];
    this.raf2d = 0;
    this._unsub3d = null;
    this._build();
  }

  async _build() {
    this.host.innerHTML = "";
    this.wrap = document.createElement("div");
    this.wrap.className = "mep-wrap";
    this.stage = document.createElement("div");
    this.stage.className = "mep-stage";
    this.hud = document.createElement("div");
    this.hud.className = "mep-hud";
    this.wrap.append(this.stage, this.hud);
    this.host.append(this.wrap);
    this._renderHud();

    if (this.viewDim === "3d") {
      await this._mount3D();
    } else {
      this._mount2D();
    }
  }

  _renderHud() {
    const meta = SYS_META[this.mode] || SYS_META.mep;
    const s = this.network.stats;
    const pills = [];
    if (this.mode === "water" || this.mode === "mep") {
      pills.push(["#38e0ff", `Fresh Water · ${s.wetCount} wet points · Sump ${s.sumpL} / OHT ${s.ohtL}`]);
      pills.push(["#ff8c38", `Drainage · 110mm SWR stack → Sewer IC`]);
    }
    if (this.mode === "power" || this.mode === "mep") {
      pills.push(["#ffd447", `6A Circuits · ${s.powerCircuits} rooms · 2.5 mm² FR Cu`]);
      pills.push(["#ff6247", `16A Heavy (AC/Geyser/Kitchen) · ${s.acCount} lines · ~${s.estKw} kW`]);
    }
    if (this.mode === "lighting" || this.mode === "mep") {
      pills.push(["#fff0b3", `Lighting · ${s.lightFixtures} LED nodes · 1.5 mm² · 2700–3000K`]);
    }
    this.hud.innerHTML = `
      <div class="mep-hud__legend">
        ${pills.map(([c, t]) => `<span class="mep-chip"><i style="background:${c};box-shadow:0 0 8px ${c}"></i>${t}</span>`).join("")}
      </div>
      <p class="mep-hud__note">${meta.note}</p>
    `;
  }

  async _mount3D() {
    const cap = document.createElement("p");
    cap.className = "model-cap";
    cap.textContent = "Building 3D X-Ray MEP network…";
    this.stage.append(cap);
    try {
      const { Viewer3D } = await import("./viewer3d.js?v=p31");
      const viewer = (this.viewer = new Viewer3D(this.stage, { showcase: false }));
      viewer.renderer.setClearColor(0x070b14, 1);
      viewer.scene.background = new THREE.Color(0x070b14);
      viewer.controls.autoRotateSpeed = 0.35;
      await viewer.load(this.glbUrl, { front: [0, 1], zoom: 1.05, lift: 0.35 });
      cap.remove();

      // Convert architectural building into a sleek translucent X-Ray glass blueprint shell!
      const xrayMat = new THREE.MeshPhysicalMaterial({
        color: 0x3b6696,
        emissive: 0x0d1d33,
        emissiveIntensity: 0.45,
        transparent: true,
        opacity: 0.14,
        roughness: 0.3,
        depthWrite: false,
        side: THREE.DoubleSide,
      });
      const edgeMat = new THREE.LineBasicMaterial({ color: 0x4b7cb5, transparent: true, opacity: 0.24 });
      viewer.model.traverse((o) => {
        if (!o.isMesh) return;
        if (/__furniture__|__lights__/.test(o.name)) { o.visible = false; return; }
        o.material = xrayMat;
        o.castShadow = false;
        o.receiveShadow = false;
        if (/^level_\d+__(plaster|slab|wall)/.test(o.name) && o.geometry) {
          const edges = new THREE.LineSegments(new THREE.EdgesGeometry(o.geometry, 35), edgeMat);
          o.add(edges);
        }
      });
      if (viewer.ground) {
        viewer.ground.material = new THREE.MeshBasicMaterial({ color: 0x090f1c });
      }
      // Subtle floor grid on ground
      const grid = new THREE.GridHelper(Math.max(24, (viewer.span || 20) * 1.6), 32, 0x1b3352, 0x101e33);
      grid.position.y = 0.01;
      viewer.scene.add(grid);

      // Build glowing 3D MEP conduits & animated flow pulses inside `viewer.model` local space!
      const grp = (this.mepGroup = new THREE.Group());
      grp.name = "_mep_3d_overlay";
      this.pulses = [];
      const pulseGeo = new THREE.SphereGeometry(0.11, 10, 10);
      const nodeGeo = new THREE.SphereGeometry(0.16, 12, 12);

      for (const pipe of this.network.pipes) {
        if (!matchesMode(pipe.sys, this.mode)) continue;
        const col = SYS_COLOR[pipe.sys] || 0x38e0ff;
        const pts3 = pipe.pts.map(([x, y, py]) => new THREE.Vector3(x, y, -py));
        if (pts3.length < 2) continue;
        const curve = new THREE.CurvePath();
        for (let i = 0; i < pts3.length - 1; i++) {
          if (pts3[i].distanceTo(pts3[i + 1]) > 0.02) {
            curve.add(new THREE.LineCurve3(pts3[i], pts3[i + 1]));
          }
        }
        if (!curve.curves.length) continue;
        const radius = pipe.sys === "drain" ? 0.055 : pipe.sys === "water" ? 0.045 : pipe.sys === "heavy" ? 0.042 : 0.034;
        const tubeGeo = new THREE.TubeGeometry(curve, Math.max(8, pts3.length * 6), radius, 8, false);
        const tubeMat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.92 });
        grp.add(new THREE.Mesh(tubeGeo, tubeMat));

        // Animated glowing flow bead gliding along the service run!
        const beadMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
        const bead = new THREE.Mesh(pulseGeo, beadMat);
        grp.add(bead);
        this.pulses.push({
          mesh: bead,
          curve,
          phase: Math.random(),
          speed: pipe.sys === "power" || pipe.sys === "heavy" ? 0.42 : pipe.sys === "lighting" ? 0.34 : 0.24,
        });
      }

      for (const nd of this.network.nodes) {
        if (!matchesMode(nd.sys, this.mode)) continue;
        const col = SYS_COLOR[nd.sys] || 0xffffff;
        const m = new THREE.Mesh(nodeGeo, new THREE.MeshBasicMaterial({ color: col }));
        m.position.set(nd.pos[0], nd.pos[1], -nd.pos[2]);
        grp.add(m);
      }

      viewer.model.add(grp);
      this._unsub3d = viewer.onFrame((ts) => {
        const sec = ts * 0.001;
        for (const p of this.pulses) {
          const u = (p.phase + sec * p.speed) % 1.0;
          try { p.mesh.position.copy(p.curve.getPointAt(u)); } catch {}
        }
      });
    } catch (err) {
      cap.textContent = `Could not build 3D X-Ray MEP view (${err.message}).`;
    }
  }

  _mount2D() {
    const canvas = document.createElement("canvas");
    canvas.className = "mep-canvas2d";
    this.stage.append(canvas);
    const draw = (ts) => {
      if (!document.body.contains(canvas)) return;
      const W = this.stage.clientWidth || 800;
      const H = this.stage.clientHeight || 560;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
        canvas.width = Math.round(W * dpr);
        canvas.height = Math.round(H * dpr);
      }
      const g = canvas.getContext("2d");
      g.save();
      g.scale(dpr, dpr);
      g.fillStyle = "#080c15";
      g.fillRect(0, 0, W, H);

      const sb = siteBBox(this.plan);
      const pad = 44;
      const scale = Math.min((W - pad * 2) / Math.max(1, sb.w), (H - pad * 2) / Math.max(1, sb.h));
      const ox = (W - sb.w * scale) / 2 - sb.x0 * scale;
      const oy = (H + sb.h * scale) / 2 + sb.y0 * scale;
      const tx = (x) => ox + x * scale;
      const ty = (y) => oy - y * scale;

      // Site boundary
      g.strokeStyle = "rgba(110, 155, 210, 0.28)";
      g.setLineDash([6, 4]);
      g.lineWidth = 1.2;
      g.strokeRect(tx(sb.x0), ty(sb.y1), sb.w * scale, sb.h * scale);
      g.setLineDash([]);

      // Rooms on active level
      const lv = (this.plan?.levels || []).find((l) => l.index === this.level) || this.plan?.levels?.[0];
      for (const r of lv?.rooms || []) {
        const pts = r.polygon || [];
        if (pts.length < 3) continue;
        g.beginPath();
        pts.forEach((p, i) => {
          const x = tx(p.x ?? p[0]), y = ty(p.y ?? p[1]);
          if (i === 0) g.moveTo(x, y); else g.lineTo(x, y);
        });
        g.closePath();
        g.fillStyle = WET_TYPES.has(r.type) ? "rgba(40, 110, 150, 0.16)" : "rgba(255, 255, 255, 0.035)";
        g.fill();
        g.strokeStyle = "rgba(180, 208, 240, 0.35)";
        g.lineWidth = 1.4;
        g.stroke();
        const bb = roomBBox(r);
        g.fillStyle = "rgba(220, 232, 248, 0.58)";
        g.font = "500 10px Geist, sans-serif";
        g.textAlign = "center";
        g.fillText((r.name || r.type).toUpperCase(), tx(bb.cx), ty(bb.cy) + 3);
      }

      // Draw MEP lines on active level (+ vertical risers)
      const dashOff = -((ts || 0) * 0.025);
      for (const pipe of this.network.pipes) {
        if (!matchesMode(pipe.sys, this.mode)) continue;
        if (pipe.level !== -1 && pipe.level !== this.level) continue;
        const hex = SYS_HEX[pipe.sys] || "#38e0ff";
        g.save();
        g.beginPath();
        pipe.pts.forEach(([x, _h, y], i) => {
          if (i === 0) g.moveTo(tx(x), ty(y)); else g.lineTo(tx(x), ty(y));
        });
        g.strokeStyle = hex;
        g.shadowColor = hex;
        g.shadowBlur = 10;
        g.lineWidth = pipe.sys === "drain" ? 3.0 : pipe.sys === "water" ? 2.6 : 2.2;
        g.setLineDash(pipe.sys === "drain" ? [8, 6] : [14, 6]);
        g.lineDashOffset = dashOff;
        g.stroke();
        g.restore();
      }

      // Labeled nodes
      for (const nd of this.network.nodes) {
        if (!matchesMode(nd.sys, this.mode)) continue;
        if (nd.level !== this.level && !(this.level === 0 && nd.tag === "OHT")) continue;
        const hex = SYS_HEX[nd.sys] || "#fff";
        const nx = tx(nd.pos[0]), ny = ty(nd.pos[2]);
        g.fillStyle = hex;
        g.beginPath();
        g.arc(nx, ny, nd.tag === "LED" ? 3.5 : 5.5, 0, Math.PI * 2);
        g.fill();
        if (nd.tag !== "LED") {
          g.fillStyle = "#080c15";
          g.fillRect(nx + 7, ny - 8, nd.tag.length * 6.5 + 8, 14);
          g.fillStyle = hex;
          g.font = "600 9px Geist, sans-serif";
          g.textAlign = "left";
          g.fillText(nd.tag, nx + 11, ny + 2);
        }
      }
      g.restore();
      this.raf2d = requestAnimationFrame(draw);
    };
    this.raf2d = requestAnimationFrame(draw);
  }

  dispose() {
    cancelAnimationFrame(this.raf2d);
    this._unsub3d?.();
    this._unsub3d = null;
    this.viewer?.dispose?.();
    this.viewer = null;
  }
}
