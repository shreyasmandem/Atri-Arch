/* ═══════════════════════════════════════════════════════════════════════
   AtriPhysics — Lightweight Real-Time 3D Physics & Shadow Engine

   Self-contained, zero-dependency 60 fps architectural physics for AtriArch:
     1. ContactShadowSolver: computes physically grounded ambient-occlusion
        contact shadows beneath every furniture piece, cabinet, planter,
        bed & table (cool sky-tinted umber matching real photography).
     2. DoorSpringPhysics: second-order angular spring-damper dynamics
        (I·α = -k·(θ - θ0) - c·ω + τ_push) for physical door momentum.
     3. WindPendulumPhysics: multi-frequency harmonic wind gusts gently
        swaying palms, sheer window drapes & hanging chandeliers.
     4. RigidBodyCollider: AABB/SAT solid wall + neighbour collision &
        gravity settling for Interior Studio furniture placement & free-walk
        capsule physics (WASD / Arrow keys inside Walkthrough).
   ═══════════════════════════════════════════════════════════════════════ */

import * as THREE from "three";

// Bake one shared soft-edged rectangular contact shadow texture (cool-tinted umber)
let _contactTex = null;
function contactShadowTexture() {
  if (_contactTex) return _contactTex;
  const N = 128;
  const c = document.createElement("canvas");
  c.width = c.height = N;
  const g = c.getContext("2d");
  const img = g.createImageData(N, N);
  for (let y = 0; y < N; y++) {
    for (let x = 0; x < N; x++) {
      const nx = (x / (N - 1)) * 2 - 1;
      const ny = (y / (N - 1)) * 2 - 1;
      // Rounded-box signed distance falloff (tight dark core under object + soft penumbra)
      const qx = Math.max(0, Math.abs(nx) - 0.56);
      const qy = Math.max(0, Math.abs(ny) - 0.56);
      const d = Math.hypot(qx, qy) / 0.44;
      const penumbra = Math.pow(Math.max(0, 1 - Math.min(1, d)), 1.9);
      const core = Math.pow(Math.max(0, 1 - Math.hypot(nx * 0.85, ny * 0.85)), 1.5) * 0.35;
      const alpha = Math.min(1, penumbra * 0.72 + core);
      const k = (y * N + x) * 4;
      // Cool slate-umber shadow tint (gary-hometown-3d: real shadows carry subtle cool sky tint)
      img.data[k] = 20;
      img.data[k + 1] = 24;
      img.data[k + 2] = 32;
      img.data[k + 3] = Math.round(alpha * 255);
    }
  }
  g.putImageData(img, 0, 0);
  _contactTex = new THREE.CanvasTexture(c);
  _contactTex.colorSpace = THREE.SRGBColorSpace;
  return _contactTex;
}

/**
 * 2D Separating-Axis rigid-body solver for Interior Studio furniture placement.
 * Prevents furniture from clipping through room walls or overlapping neighbors
 * while sliding cleanly along surfaces.
 */
export function solveFurniturePhysics(roomBox, items, movingUid, targetX, targetY, opts = {}) {
  if (!roomBox) return { x: targetX, y: targetY, collided: false };
  const self = items.find((i) => i.uid === movingUid);
  if (!self) return { x: targetX, y: targetY, collided: false };

  const halfExtents = (it) => {
    const rot = (((Number(it.rotation_deg ?? it.rotation) || 0) % 360) + 360) % 360;
    const rad = (rot * Math.PI) / 180;
    const ca = Math.abs(Math.cos(rad));
    const sa = Math.abs(Math.sin(rad));
    const w = Number(it.width ?? it.w) || 0.6;
    const d = Number(it.depth ?? it.d) || 0.6;
    let hw = (w * ca + d * sa) * 0.5;
    let hd = (w * sa + d * ca) * 0.5;
    const iid = String(it.item_id || "");
    if (iid === "dining_round") {
      hw += 0.52;
      hd += 0.52;
    } else if (iid.startsWith("dining")) {
      hw += 0.54 * sa;
      hd += 0.54 * ca;
    }
    return { hw, hd };
  };

  const { hw, hd } = halfExtents(self);
  const wallPad = Number.isFinite(opts.wallPad) ? opts.wallPad : 0.13;

  let x = targetX;
  let y = targetY;
  let collided = false;

  // Ignore floor rugs / ceiling fixtures / wall-mounted decor for horizontal floor collisions
  const isSolid = (it) => !/^(rug|carpet|chandelier|pendant|ceiling|wall_art|mirror|curtain|blind|ac_|tv_wall|wall_shelf)/.test(String(it.item_id || ""));

  if (isSolid(self)) {
    // Iterative impulse separation against solid room neighbours (5 solver passes)
    for (let pass = 0; pass < 5; pass++) {
      for (const other of items) {
        if (other.uid === movingUid || !isSolid(other)) continue;
        const { hw: ohw, hd: ohd } = halfExtents(other);
        const dx = x - other.x;
        const dy = y - other.y;
        const penX = (hw + ohw + 0.025) - Math.abs(dx);
        const penY = (hd + ohd + 0.025) - Math.abs(dy);
        if (penX > 0 && penY > 0) {
          collided = true;
          if (penX < penY) {
            x += (dx >= 0 ? 1 : -1) * penX;
          } else {
            y += (dy >= 0 ? 1 : -1) * penY;
          }
        }
      }
      // Clamp firmly inside clear interior walls
      const minX = roomBox.min_x + hw + wallPad;
      const maxX = roomBox.max_x - hw - wallPad;
      const minY = roomBox.min_y + hd + wallPad;
      const maxY = roomBox.max_y - hd - wallPad;
      if (minX <= maxX) {
        if (x < minX) { x = minX; collided = true; }
        if (x > maxX) { x = maxX; collided = true; }
      }
      if (minY <= maxY) {
        if (y < minY) { y = minY; collided = true; }
        if (y > maxY) { y = maxY; collided = true; }
      }
    }
  } else {
    x = Math.max(roomBox.min_x + 0.18, Math.min(roomBox.max_x - 0.18, x));
    y = Math.max(roomBox.min_y + 0.18, Math.min(roomBox.max_y - 0.18, y));
  }

  return { x: Math.round(x * 1000) / 1000, y: Math.round(y * 1000) / 1000, collided };
}

export class AtriPhysics {
  constructor(viewer) {
    this.viewer = viewer;
    this.contactGroup = new THREE.Group();
    this.contactGroup.name = "_physics_contact_shadows";
    this.contactGroup.renderOrder = 2;
    this.portalGroup = new THREE.Group();
    this.portalGroup.name = "_physics_window_portals";

    this.wallColliders = [];   // world-space AABB { minX, maxX, minY, maxY, minZ, maxZ }
    this.doorStates = [];      // { dp, theta, omega, stiffness, damping, inertia }
    this.windNodes = [];       // { obj, kind, baseRotX, baseRotZ, phase, amp }
    this.dropBodies = [];      // { obj, y0, y, vy, settled }
    this.portalLights = [];    // soft cool-sky window bounce PointLights
    this._tmpVec = new THREE.Vector3();
    this._elapsed = 0;

    // Free-walk keyboard physics state (WASD / Arrow keys inside Walkthrough)
    this.keys = new Set();
    this.freeWalkPos = null;
    this.freeWalkVel = new THREE.Vector3();
    this.freeWalkYaw = 0;
    this.freeWalkPitch = 0;
    this.freeWalkActive = false;

    // Smooth optical Auto-Exposure state (gary-hometown-3d/post/phone.py AE lag)
    this.aeCurrent = 1.06;
    this.aeTarget = 1.06;
  }

  /** Rebuild all physics colliders, contact shadows, wind nodes & window portals for a newly loaded model. */
  attachModel(model) {
    this.clear();
    if (!model) return;
    model.updateWorldMatrix(true, true);

    const floorYs = [0.0, 3.15, 6.3, 9.45];
    const snapFloorY = (y) => {
      let best = 0;
      let minD = 999;
      for (const fy of floorYs) {
        const d = Math.abs(y - fy);
        if (d < minD) { minD = d; best = fy; }
      }
      return minD < 0.85 ? best : y;
    };

    const contactMat = new THREE.MeshBasicMaterial({
      map: contactShadowTexture(),
      transparent: true,
      opacity: 0.48,
      depthWrite: false,
      polygonOffset: true,
      polygonOffsetFactor: -1,
    });
    this._sharedContactMat = contactMat;

    const planeGeo = new THREE.PlaneGeometry(1, 1);
    planeGeo.rotateX(-Math.PI / 2);
    this._sharedContactGeo = planeGeo;

    const tmpBox = new THREE.Box3();
    const tmpSz = new THREE.Vector3();
    const tmpCen = new THREE.Vector3();
    const windowPositions = [];
    let contactCount = 0;

    model.traverse((obj) => {
      if (!obj.isMesh || !obj.geometry) return;
      const name = (obj.name || "").toLowerCase();
      const matName = (Array.isArray(obj.material) ? obj.material[0]?.name : obj.material?.name || "").toLowerCase();

      // 1. Build solid wall AABB colliders for capsule walkthrough physics
      if (/wall|pillar|column|parapet/.test(name) && !/glass|window|door|curtain|art/.test(name)) {
        tmpBox.setFromObject(obj);
        tmpBox.getSize(tmpSz);
        if (tmpSz.y > 1.2 && (tmpSz.x > 0.08 || tmpSz.z > 0.08) && tmpSz.x < 30 && tmpSz.z < 30) {
          this.wallColliders.push({
            minX: tmpBox.min.x, maxX: tmpBox.max.x,
            minY: tmpBox.min.y, maxY: tmpBox.max.y,
            minZ: tmpBox.min.z, maxZ: tmpBox.max.z,
          });
        }
      }

      // 2. Physical Contact Shadows beneath grounded interior furniture & cabinetry
      const isFurn = /__furniture__|__interior__/.test(name)
        && !/rug|carpet|light|chandelier|pendant|art|curtain|drape|blind|ceiling|skirting|mould/.test(name)
        && !/int_light|int_rug|int_curtain|int_drape|int_art|int_ceiling|int_wall|int_accent|glass/.test(matName);

      if (isFurn && contactCount < 140) {
        tmpBox.setFromObject(obj);
        tmpBox.getSize(tmpSz);
        tmpBox.getCenter(tmpCen);
        const floorY = snapFloorY(tmpBox.min.y);
        const heightOffFloor = tmpBox.min.y - floorY;
        // Grounded floor-standing pieces (0 .. 0.35 m off floor, reasonable footprint)
        if (heightOffFloor >= -0.06 && heightOffFloor <= 0.35 && tmpSz.x >= 0.22 && tmpSz.z >= 0.22 && tmpSz.x <= 4.5 && tmpSz.z <= 4.5 && tmpSz.y >= 0.25) {
          const pad = Math.min(0.28, Math.max(0.08, Math.min(tmpSz.x, tmpSz.z) * 0.16));
          const sh = new THREE.Mesh(planeGeo, contactMat);
          sh.scale.set(tmpSz.x + pad * 2, 1, tmpSz.z + pad * 2);
          sh.position.set(tmpCen.x, floorY + 0.018, tmpCen.z);
          sh.userData._floorLevel = Math.round(floorY / 3.15);
          this.contactGroup.add(sh);
          contactCount++;
        }
      }

      // 3. Skip wind-sway rotation on merged glTF foliage/curtain meshes:
      // arch3d.py merges all site trees/palms & drapes by material around (0,0,0),
      // so rotating the merged mesh causes tree crowns & palms to detach from trunks
      // and seesaw through the road/ground! Keep foliage & curtains firmly grounded.

      // 4. Collect exterior glazed window centers for gary-hometown-3d daylight bounce portals
      if (matName === "glass" && /window|openings|facade/.test(name)) {
        tmpBox.setFromObject(obj);
        tmpBox.getSize(tmpSz);
        tmpBox.getCenter(tmpCen);
        if (tmpSz.y >= 0.7 && Math.max(tmpSz.x, tmpSz.z) >= 0.65) {
          windowPositions.push(tmpCen.clone());
        }
      }
    });

    // Attach contact shadow meshes into the scene
    this.viewer.scene.add(this.contactGroup);

    // Build up to 4 clustered cool-sky Window Daylight Portals (gary-hometown-3d/light.py:
    // sky fill 2.3x cool-blue bounce streaming into interior rooms)
    const chosenPortals = [];
    for (const wp of windowPositions) {
      if (chosenPortals.length >= 4) break;
      if (chosenPortals.every((p) => p.distanceTo(wp) > 4.2)) {
        chosenPortals.push(wp);
      }
    }
    for (const wp of chosenPortals) {
      const pl = new THREE.PointLight(0xd4e7ff, 0.0, 9.5, 1.65);
      pl.position.set(wp.x, wp.y + 0.15, wp.z);
      this.portalGroup.add(pl);
      this.portalLights.push(pl);
    }
    this.viewer.scene.add(this.portalGroup);

    // Initialize second-order angular spring-damper physics for every hinged door & gate
    this.doorStates = (this.viewer.doorPivots || []).map((dp) => ({
      dp,
      theta: dp.angle || 0,
      omega: 0,
      stiffness: dp.isGate ? 16.0 : 28.0,
      damping: dp.isGate ? 7.2 : 8.6,
      inertia: dp.isGate ? 1.5 : 1.0,
    }));

    // Tighten directional sun shadow frustum to exact house bounding box for crisp real-time shadows
    this.fitShadowFrustum(model);
  }

  /** Tighten directional light shadow camera frustum onto the house so 2048x2048 shadow texels are razor sharp. */
  fitShadowFrustum(model) {
    const sun = this.viewer?.sun;
    if (!sun?.shadow?.camera || !model) return;
    const box = new THREE.Box3().setFromObject(model);
    if (box.isEmpty()) return;
    const sz = box.getSize(new THREE.Vector3());
    const cen = box.getCenter(new THREE.Vector3());
    const radius = Math.max(9.0, Math.min(28.0, Math.max(sz.x, sz.z) * 0.68 + 2.5));
    const sc = sun.shadow.camera;
    sc.left = -radius;
    sc.right = radius;
    sc.top = radius;
    sc.bottom = -radius;
    sc.near = 0.5;
    sc.far = radius * 5.2;
    sc.updateProjectionMatrix();
    sun.target.position.copy(cen);
    sun.target.updateMatrixWorld();
    sun.shadow.bias = -0.00028;
    sun.shadow.normalBias = 0.018;
    sun.shadow.radius = 2.6; // smooth soft PCF shadow penumbra
  }

  /** Sync contact-shadow visibility when hiding upper storeys in Cutaway / Floor Plan mode. */
  setVisibleFloor(maxFloor = null) {
    for (const ch of this.contactGroup.children) {
      ch.visible = maxFloor == null || (ch.userData._floorLevel ?? 0) <= maxFloor;
    }
  }

  /** Update cool-sky Window Daylight Portal intensities based on time of day & indoor view. */
  updateWindowPortals(hour = 16.4, isIndoor = false) {
    const dayFactor = Math.max(0, Math.min(1, 1 - Math.abs(hour - 13.0) / 6.2));
    const intensity = isIndoor ? (1.85 * dayFactor) : (0.55 * dayFactor);
    for (const pl of this.portalLights) {
      pl.intensity = intensity;
    }
  }

  /** Smooth optical Auto-Exposure solver (gary-hometown-3d/post/phone.py temporal AE lag). */
  stepAutoExposure(dt, targetExposure) {
    this.aeTarget = targetExposure;
    // Asymmetric eye/camera adaptation: brightens slightly slower than darkening (natural AE curve)
    const tau = targetExposure > this.aeCurrent ? 1.85 : 2.65;
    this.aeCurrent += (this.aeTarget - this.aeCurrent) * Math.min(1, dt * tau);
    if (this.viewer?.renderer) {
      this.viewer.renderer.toneMappingExposure = this.aeCurrent;
    }
    return this.aeCurrent;
  }

  /** Second-order angular spring-damper physics step for all hinged doors & gates. */
  stepDoors(camPos, dt, openActive, allow360Open, isWalk) {
    let swinging = false;
    const stepDt = Math.min(0.033, Math.max(0.001, dt));
    for (const st of this.doorStates) {
      const dp = st.dp;
      dp.node.getWorldPosition(this._tmpVec);
      const dist = this._tmpVec.distanceTo(camPos);
      const reach = dp.isGate ? 9.5 : 5.4;
      const shouldOpen = openActive && dist < reach && (isWalk || allow360Open || dp.isGate);
      const target = shouldOpen ? dp.swingSign * 1.62 : 0.0;

      // Soft physical push impulse when camera approaches close to doorway
      const pushTorque = (shouldOpen && dist < 2.2) ? dp.swingSign * (2.2 - dist) * 2.4 : 0.0;
      const springTorque = -st.stiffness * (st.theta - target) - st.damping * st.omega;
      const alpha = (springTorque + pushTorque) / st.inertia;
      st.omega += alpha * stepDt;
      st.theta += st.omega * stepDt;
      // Physical hinge stops (-1.75 rad .. +1.75 rad)
      if (Math.abs(st.theta) > 1.75) {
        st.theta = Math.sign(st.theta) * 1.75;
        st.omega *= -0.18;
      }
      dp.angle = st.theta;
      dp.node.rotation.y = st.theta;
      if (shouldOpen && Math.abs(target - st.theta) > 0.16 && dist < 4.8) {
        swinging = true;
      }
    }
    return swinging;
  }

  /** Subtle multi-frequency harmonic wind gusts on foliage & sheer curtains (backyard-pov LIFE). */
  stepWind(dt) {
    this._elapsed += dt;
    const t = this._elapsed;
    const gust = 0.65 + 0.35 * Math.sin(t * 0.55) + 0.18 * Math.sin(t * 1.37);
    for (const wn of this.windNodes) {
      const w = Math.sin(t * (wn.kind === "curtain" ? 1.4 : 1.9) + wn.phase) * wn.amp * gust;
      wn.obj.rotation.z = wn.baseRotZ + w;
      wn.obj.rotation.x = wn.baseRotX + w * 0.45;
    }
  }

  /** Trigger a short physical gravity-settle bounce on a newly added/moved 3D object. */
  triggerDropBounce(obj, dropHeight = 0.24) {
    if (!obj) return;
    const y0 = obj.position.y;
    obj.position.y = y0 + dropHeight;
    this.dropBodies.push({ obj, y0, y: y0 + dropHeight, vy: 0, settled: false });
  }

  /** Step rigid-body gravity drop animations (-9.81 m/s² with damped bounce). */
  stepDrops(dt) {
    if (!this.dropBodies.length) return;
    const stepDt = Math.min(0.033, dt);
    for (let i = this.dropBodies.length - 1; i >= 0; i--) {
      const b = this.dropBodies[i];
      b.vy -= 9.81 * stepDt;
      b.y += b.vy * stepDt;
      if (b.y <= b.y0) {
        b.y = b.y0;
        b.vy = -b.vy * 0.28; // damped floor restitution
        if (Math.abs(b.vy) < 0.12) {
          b.y = b.y0;
          b.settled = true;
        }
      }
      b.obj.position.y = b.y;
      if (b.settled) this.dropBodies.splice(i, 1);
    }
  }

  /** Resolve 3D horizontal capsule collision against solid walls for free-walk physics. */
  resolveCapsule(pos, radius = 0.30) {
    const out = pos.clone();
    for (const w of this.wallColliders) {
      if (out.y < w.minY - 0.1 || out.y - 1.4 > w.maxY) continue;
      const cx = Math.max(w.minX, Math.min(out.x, w.maxX));
      const cz = Math.max(w.minZ, Math.min(out.z, w.maxZ));
      const dx = out.x - cx;
      const dz = out.z - cz;
      const d2 = dx * dx + dz * dz;
      if (d2 < radius * radius) {
        const d = Math.sqrt(d2) || 1e-4;
        const push = radius - d;
        out.x += (dx / d) * push;
        out.z += (dz / d) * push;
      }
    }
    return out;
  }

  /** Main 60fps physics step called from Viewer3D._tick. */
  step(dt, camPos, { openActive = false, allow360Open = false, isWalk = false } = {}) {
    this.stepWind(dt);
    this.stepDrops(dt);
    return this.stepDoors(camPos, dt, openActive, allow360Open, isWalk);
  }

  clear() {
    this.viewer?.scene?.remove(this.contactGroup);
    this.viewer?.scene?.remove(this.portalGroup);
    this.contactGroup.clear();
    this.portalGroup.clear();
    this._sharedContactGeo?.dispose?.();
    this._sharedContactMat?.dispose?.();
    this._sharedContactGeo = null;
    this._sharedContactMat = null;
    this.wallColliders = [];
    this.doorStates = [];
    this.windNodes = [];
    this.dropBodies = [];
    this.portalLights = [];
  }

  dispose() {
    this.clear();
  }
}
