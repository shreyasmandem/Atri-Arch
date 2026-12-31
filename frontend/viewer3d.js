/* ═══════════════════════════════════════════════════════════════════════
   Viewer3D: the scheme's glTF model, in the page.

   The same .glb the studio exports, loaded as is and lit like a massing
   model on a dark table. Drag to orbit, scroll to zoom. It opens at a
   three-quarter view from the road side and turns slowly until touched.
   ═══════════════════════════════════════════════════════════════════════ */

import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { dress, skyTexture, dynamicSkyTexture, drawSkyForHour, glowHaloTexture } from "./materials.js?v=m11";
import { AtriPhysics } from "./physics3d.js?v=ph4";
import { iconHTML } from "./icons.js?v=i2";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

// Rich architectural photo-studio + sky reflection dome for crisp PBR highlights
// on Blender-sculpted curves, brushed brass, honed marble, ceramic & architectural glass.
export function studioEnvironment(renderer) {
  const env = new THREE.Scene();
  const dome = new THREE.Mesh(
    new THREE.SphereGeometry(24, 24, 16),
    new THREE.MeshBasicMaterial({ color: 0x9aa9bc, side: THREE.BackSide })
  );
  env.add(dome);
  const panel = (color, intensity, w, h, pos, rot) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(intensity), side: THREE.DoubleSide }));
    m.position.set(...pos);
    m.rotation.set(...rot);
    env.add(m);
  };
  // Overhead warm daylight key softbox + crisp sun disc + cool sky fill + warm horizon bounce
  panel(0xfff4e2, 4.6, 14, 10, [0, 7.5, 0], [Math.PI / 2, 0, 0]);
  panel(0xffe0b2, 7.5, 5, 5, [10, 8.5, 8], [Math.PI / 3, -Math.PI / 4, 0]);
  panel(0xb8d4ff, 2.2, 14, 7, [-11, 3.2, -2], [0, Math.PI / 2, 0]);
  panel(0xfff1dc, 2.6, 11, 6, [11, 3.0, 4], [0, -Math.PI / 2, 0]);
  panel(0xe8d9c4, 1.5, 16, 5, [0, 1.8, -11], [0, 0, 0]);
  panel(0xd8c8b4, 1.4, 16, 5, [0, 1.8, 11], [0, Math.PI, 0]);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(36, 36), new THREE.MeshBasicMaterial({ color: 0x3b352d }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -6.5;
  env.add(floor);
  const pmrem = new THREE.PMREMGenerator(renderer);
  const tex = pmrem.fromScene(env, 0.035).texture;
  pmrem.dispose();
  return tex;
}

// Free a replaced model's GPU buffers: a customised facade reloads often.
function disposeTree(root) {
  root.traverse((o) => {
    o.geometry?.dispose();
    for (const m of [].concat(o.material || [])) m.dispose?.();
  });
}

// The ground beyond the plot, fading to the horizon instead of ending in an edge.
function fadeMap() {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const r = g.createRadialGradient(64, 64, 20, 64, 64, 64);
  r.addColorStop(0, "#fff"); r.addColorStop(0.7, "#bbb"); r.addColorStop(1, "#000");
  g.fillStyle = r; g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

export class Viewer3D {
  // `daylight`: the exterior under a sky on open ground, as a house is seen;
  // without it, the dark studio table the drawings and hero use.
  constructor(host, { daylight = false, showcase = false } = {}) {
    this.host = host;
    this.THREE = THREE;          // for callers that measure the model (part labels)
    this.daylight = daylight;
    this.showcase = showcase;
    const r = (this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, stencil: true, preserveDrawingBuffer: true }));
    r.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    r.outputColorSpace = THREE.SRGBColorSpace;
    r.toneMapping = THREE.ACESFilmicToneMapping;
    r.shadowMap.enabled = true;
    r.shadowMap.type = THREE.PCFSoftShadowMap;
    r.setClearColor(0x0b0a09, 1);
    r.domElement.className = "v3-canvas";
    host.append(r.domElement);

    const scene = (this.scene = new THREE.Scene());
    // A soft studio environment for reflections: glass, metal and polished
    // stone need something to reflect, or they read as flat colour.
    scene.environment = studioEnvironment(r);
    this.sky = showcase ? dynamicSkyTexture(17.25) : daylight ? skyTexture() : null;
    scene.background = this.sky;
    r.toneMappingExposure = 1.0;
    this.hemi = new THREE.HemisphereLight(0xf4ead8, 0x221c16, 0.7);
    scene.add(this.hemi);
    const sun = (this.sun = new THREE.DirectionalLight(0xfff1dc, 2.15));
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.024;
    scene.add(sun, sun.target);
    const fill = (this.fill = new THREE.DirectionalLight(0xbcd0ff, 0.45));
    fill.position.set(-1, 0.6, -0.8);
    scene.add(fill);
    // Movable warm interior room light for Evening / Night / Golden moods.
    this.roomLight = new THREE.PointLight(0xffe4be, 0.0, 14, 1.4);
    scene.add(this.roomLight);
    // Multi-room warm architectural lights (populated in Showcase mode).
    this.roomLights = [];
    this._roomAnchors = [];
    this._frameCbs = new Set();
    this._timeHour = null;
    this._room360 = null;
    this._walk = null;
    this._litLevel = null;
    this.doorPivots = [];
    this.lampHalos = [];
    this.waterMats = [];
    this.fireMats = [];
    this.physics = new AtriPhysics(this);
    // Soft golden-hour distant glow sprite (billboards softly toward the horizon)
    const sunHaloMat = new THREE.SpriteMaterial({
      map: glowHaloTexture(),
      color: 0xffc684,
      transparent: true,
      opacity: 0.0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      fog: false,
    });
    this.sunGlow = new THREE.Sprite(sunHaloMat);
    scene.add(this.sunGlow);
    this.ceilingVisible = false;
    this.lightMood = "daylight";
    this.lightKelvin = 3000;

    this.camera = new THREE.PerspectiveCamera(32, 1, 0.1, 500);
    const c = (this.controls = new OrbitControls(this.camera, r.domElement));
    c.enableDamping = true;
    c.dampingFactor = 0.08;
    c.maxPolarAngle = Math.PI * 0.49;
    c.autoRotate = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    c.autoRotateSpeed = 0.5;
    c.addEventListener("start", () => { c.autoRotate = false; });

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    this._tick = this._tick.bind(this);
    this.raf = requestAnimationFrame(this._tick);
  }

  resize() {
    const w = this.host.clientWidth, h = this.host.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    if (this.orthoKind) this.setOrtho(this.orthoKind, { cut: this.cut });
  }

  async load(url, { keepView = false, front = null, zoom = 1, lift = 0.3 } = {}) {
    // Live edits fire loads back to back: only the latest may land, or a slow
    // earlier model could replace a newer one.
    const seq = (this.loadSeq = (this.loadSeq || 0) + 1);
    const gltf = await new GLTFLoader().loadAsync(url);
    if (seq !== this.loadSeq) return null;
    keepView = keepView && !!this.model;
    this.lamps = [];
    this.panes = [];
    this.doorPivots = [];
    for (const sp of this.lampHalos || []) sp.removeFromParent();
    this.lampHalos = [];
    this.waterMats = [];
    this.fireMats = [];
    if (this.model) { this.scene.remove(this.model); disposeTree(this.model); }
    const m = (this.model = gltf.scene);
    this._house = 0;
    let tris = 0;
    const pivotSeen = new Set();
    m.traverse((o) => {
      // Detect hinged door & front gate pivot nodes exported by arch3d.py
      const pm = /(doorpivot|gatepivot)_s(-?1)_\d+$/.exec(o.name || "");
      if (pm && !pivotSeen.has(o)) {
        pivotSeen.add(o);
        this.doorPivots.push({
          node: o,
          isGate: pm[1] === "gatepivot",
          swingSign: parseInt(pm[2], 10) || 1,
          angle: 0,
        });
      }
      if (!o.isMesh) return;
      o.castShadow = true;
      o.receiveShadow = true;
      const g = o.geometry;
      if (g && !g.attributes?.normal) g.computeVertexNormals();
      tris += (g.index ? g.index.count : g.attributes.position.count) / 3;
      for (const mat of [].concat(o.material)) {
        if (mat && mat.transparent) {
          o.castShadow = false; mat.depthWrite = false;
          if (mat.name === "glass") {
            mat.roughness = Math.min(mat.roughness ?? 0.08, 0.06);
            mat.metalness = Math.max(mat.metalness ?? 0.0, 0.14);
            mat.envMapIntensity = 1.85;
            this.panes.push(mat);
          }
        }
        if (mat && mat.name === "pool_water") {
          mat.roughness = 0.08;
          mat.envMapIntensity = 1.7;
          this.waterMats.push(mat);
        }
        if (mat && /^(ceramic|brass|metal|int_metal|gate_steel)/.test(mat.name || "")) {
          mat.envMapIntensity = 1.4;
        }
        if (mat && mat.name === "fire_glow") this.fireMats.push(mat);
        if (mat && mat.emissive && mat.emissive.getHex() !== 0) {
          o.castShadow = false;
          mat.emissiveIntensity = 0;
          this.lamps.push(mat);
          // Attach soft warm radial bloom halo over architectural fixtures & streetlamps
          if (/(__lights__|facade_light)/.test(o.name || "")) {
            const box = new THREE.Box3().setFromObject(o);
            if (!box.isEmpty()) {
              const c = box.getCenter(new THREE.Vector3());
              const sz = box.getSize(new THREE.Vector3());
              if (Math.max(sz.x, sz.z) < 2.2) {
                const sp = new THREE.Sprite(new THREE.SpriteMaterial({
                  map: glowHaloTexture(),
                  color: 0xffd59c,
                  transparent: true,
                  opacity: 0.0,
                  blending: THREE.AdditiveBlending,
                  depthWrite: false,
                }));
                sp.position.copy(c);
                const rHalo = /facade_light/.test(o.name) ? 1.5 : 0.95;
                sp.scale.set(rHalo, rHalo, rHalo);
                sp.userData.lvlMatch = /^level_(\d+)__/.exec(o.name || "")?.[1] ?? null;
                m.add(sp);
                this.lampHalos.push(sp);
              }
            }
          }
        }
        dress(mat);
      }
    });
    this.scene.add(m);

    // Frame it: centre on the footprint, sit it on the table, and light it
    // from over the viewer's shoulder so the faces you see first read.
    const box = new THREE.Box3().setFromObject(m);
    const size = box.getSize(new THREE.Vector3());
    const centre = box.getCenter(new THREE.Vector3());
    m.position.sub(new THREE.Vector3(centre.x, box.min.y, centre.z));
    const span = Math.max(size.x, size.z, size.y * 1.5);
    this.span = span;

    const ground = new THREE.Mesh(new THREE.CircleGeometry(span * (this.daylight ? 3 : 1.6), 64),
      this.daylight
        ? new THREE.MeshStandardMaterial({ color: 0x8f8877, roughness: 1, transparent: true, alphaMap: (this.fade ||= fadeMap()) })
        : new THREE.MeshStandardMaterial({ color: 0x141312, roughness: 1 }));
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -0.002;
    ground.receiveShadow = true;
    if (this.ground) { this.scene.remove(this.ground); disposeTree(this.ground); }
    this.ground = ground;
    this.scene.add(ground);

    const sc = this.sun.shadow.camera;
    sc.left = -span; sc.right = span; sc.top = span; sc.bottom = -span; sc.far = span * 6;
    sc.updateProjectionMatrix();
    this.sun.position.set(span * 0.35, span * 1.7, span * 1.25);
    this._buildExteriorNightLights();
    // Attach real-time 3D physics: contact shadows, spring doors, wind sway, wall colliders & window portals
    this.physics?.attachModel(m);

    if (keepView) {
      if (this.mode) this.setMode(this.mode, this.modeLevel || 0);
      if (this.lightMood && this.lightMood !== "daylight") this.setLightMood(this.lightMood, this.lightKelvin, this._lastRoomWorld || null);
      if (this.vastuData) this.setVastu(this.vastuData, this.vastuLevel);
      return { triangles: Math.round(tris), width: size.x, depth: size.z, height: size.y };
    }
    // A tall, narrow view (a side column, a phone) stands further back, or
    // the house's width would be cut off at the sides.
    const narrow = Math.max(1, 1 / (this.camera.aspect || 1)) ** 0.85;
    const dist = span / (2 * Math.tan((this.camera.fov * Math.PI) / 360)) * 1.35 * zoom * narrow;
    // Open on the street side, three-quarters on: the face the house shows.
    if (front) {
      const a = Math.atan2(-front[1], front[0]) + 0.6;
      this.camera.position.set(Math.cos(a) * dist, dist * 0.55, Math.sin(a) * dist);
    } else this.camera.position.set(dist * 0.62, dist * 0.55, dist * 0.78);
    this.controls.target.set(0, size.y * lift, 0);
    this.controls.minDistance = span * 0.4;
    this.controls.maxDistance = span * 4;
    this.controls.update();
    return { triangles: Math.round(tris), width: size.x, depth: size.z, height: size.y };
  }

  // Exterior: the whole house. Interior: the roof and every floor above the
  // one in view lifted away, ceiling lights hidden so the rooms read from
  // above. Night: dusk light, the lamps on and glowing through the glass.
  // ── zoom in to go inside ────────────────────────────────────────────
  // Close in on the house and its roof and upper floors lift away, showing
  // the floor at the camera's height; draw back and it closes up again. Only
  // an outside view steps in on its own, and only a step it took itself
  // steps back out, so a floor picked from the tabs stays put.
  autoInterior(onChange) {
    this.onAutoMode = onChange;
    if (this._autoBound) return;
    this._autoBound = true;
    this.controls.minDistance = 1.5;
    this.controls.addEventListener("change", () => this._autoStep());
  }

  _autoStep() {
    if (!this.model || !this.span || this.orthoKind || this._gliding) return;
    const d = this.camera.position.distanceTo(this.controls.target);
    // The house itself, not the plot round it, and the view's shape: a tall
    // phone view stands further back to show the same house.
    if (!this._house) {
      const box = new THREE.Box3();
      this.model.traverse((o) => { if (o.isMesh && /^level_\d+__/.test(o.name)) box.expandByObject(o); });
      const sz = box.isEmpty() ? new THREE.Vector3(this.span, 0, this.span) : box.getSize(new THREE.Vector3());
      this._house = Math.max(sz.x, sz.z, sz.y * 1.2);
    }
    const reach = this._house * Math.max(1, 1 / (this.camera.aspect || 1)) ** 0.85;
    // In once the house fills the view; out only well beyond, so it never flickers.
    if ((this.mode || "exterior") === "exterior" && d < reach * 1.6) {
      // Inside from the top: the roof lifts first, then each floor in turn.
      const top = this._topLevel();
      this._auto = true;
      this.setMode("interior", top);
      this.onAutoMode?.("interior", top);
      this._entryD = this._glideInto(top, d) || d;
    } else if (this._auto && this.mode === "interior") {
      if (d > reach * 2.4) {
        this._auto = false;
        this.setMode("exterior");
        this.onAutoMode?.("exterior", 0);
        return;
      }
      // Peel the house: every further 28% closer lifts the floor in view
      // away to show the one below; drawing back puts them back in order.
      const top = this._topLevel();
      const depth = Math.max(0, Math.floor(Math.log((this._entryD || d) / d) / Math.log(1 / 0.72)));
      const level = Math.max(0, top - depth);
      if (level !== this.modeLevel) {
        this.setMode("interior", level);
        this.onAutoMode?.("interior", level);
        this._shiftTo(level);
      }
    }
  }

  _topLevel() {
    let top = 0;
    this.model.traverse((o) => { const m = /^level_(\d+)$/.exec(o.name); if (m) top = Math.max(top, +m[1]); });
    return top;
  }

  // The floor's box: its rooms, walls and furniture.
  _levelBox(level) {
    const box = new THREE.Box3();
    this.model.traverse((o) => { if (o.isMesh && o.name.startsWith(`level_${level}__`)) box.expandByObject(o); });
    return box;
  }

  // Down (or up) to another floor: the view drops by a storey, keeping its
  // angle and distance, so the zoom carries on without a jump.
  _shiftTo(level) {
    const box = this._levelBox(level);
    if (box.isEmpty()) return;
    const dy = box.min.y + 1.0 - this.controls.target.y;
    const fromC = this.camera.position.clone(), fromT = this.controls.target.clone();
    const t0 = performance.now(), ms = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 450;
    this._gliding = true;
    const step = (now) => {
      const k = ms ? Math.min(1, (now - t0) / ms) : 1, e = 1 - (1 - k) ** 3;
      this.camera.position.set(fromC.x, fromC.y + dy * e, fromC.z);
      this.controls.target.set(fromT.x, fromT.y + dy * e, fromT.z);
      this.controls.update();
      if (k < 1) requestAnimationFrame(step); else this._gliding = false;
    };
    requestAnimationFrame(step);
  }

  // Into the floor as a dollhouse: from the side the client was looking,
  // high enough to see down into every room, the floor filling the view.
  // Returns the distance it settles at.
  _glideInto(level, d) {
    const box = this._levelBox(level);
    if (box.isEmpty()) return 0;
    const centre = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const floorY = box.min.y + 1.0;
    const target = new THREE.Vector3(centre.x, floorY, centre.z);
    const dir = this.camera.position.clone().sub(this.controls.target).setY(0);
    if (dir.lengthSq() < 1e-6) dir.set(1, 0, 1);
    dir.normalize();
    // As far off as the client zoomed, tipped to look down at about 50 degrees.
    const dist = Math.max(d, Math.max(size.x, size.z) * 0.9);
    const to = target.clone().add(dir.multiplyScalar(dist * 0.77)).setY(floorY + dist * 0.64);
    const from = this.camera.position.clone(), fromT = this.controls.target.clone();
    const t0 = performance.now(), ms = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 650;
    this._gliding = true;
    const step = (now) => {
      const k = ms ? Math.min(1, (now - t0) / ms) : 1, e = 1 - (1 - k) ** 3;
      this.camera.position.lerpVectors(from, to, e);
      this.controls.target.lerpVectors(fromT, target, e);
      this.controls.update();
      if (k < 1) requestAnimationFrame(step); else this._gliding = false;
    };
    requestAnimationFrame(step);
    return dist;
  }

  // A mode picked by hand: the zoom no longer owns it.
  pickMode(mode, level = 0) {
    this._auto = false;
    return this.setMode(mode, level);
  }

  // ── parts: what a click lands on, and lighting a part up ────────────
  // Each mesh is named node__material__key (arch3d); the key names the part.
  partAt(clientX, clientY) {
    if (!this.model) return null;
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    const ray = (this._ray ||= new THREE.Raycaster());
    ray.setFromCamera(ndc, this.camera);
    const meshes = [];
    this.model.traverse((o) => { if (o.isMesh && o.visible) meshes.push(o); });
    for (const hit of ray.intersectObjects(meshes, false)) {
      let o = hit.object, ok = true;
      for (let q = o; q; q = q.parent) if (!q.visible) { ok = false; break; }
      if (!ok) continue;
      const key = o.name.split("__").pop();
      return { key, mesh: o, point: hit.point };
    }
    return null;
  }

  // Every part key in the model, with the colour it wears now.
  parts() {
    const out = new Map();
    this.model?.traverse((o) => {
      if (!o.isMesh) return;
      const key = o.name.split("__").pop();
      const m = [].concat(o.material)[0];
      if (!out.has(key) && m?.color) out.set(key, `#${m.color.getHexString()}`);
    });
    return out;
  }

  // Light a part up (null: none), so the client sees what they are about to change.
  highlight(key) {
    if (this._lit === key) return;
    this._lit = key;
    this.model?.traverse((o) => {
      if (!o.isMesh) return;
      const on = key && o.name.split("__").pop() === key;
      for (const m of [].concat(o.material)) {
        if (!m?.emissive || this.lamps?.includes(m)) continue;
        m.userData.glow ??= { c: m.emissive.getHex(), i: m.emissiveIntensity };
        if (on) { m.emissive.setHex(0x6a8cff); m.emissiveIntensity = 0.45; }
        else { m.emissive.setHex(m.userData.glow.c); m.emissiveIntensity = m.userData.glow.i; }
      }
    });
  }

  setMode(mode, level = 0) {
    if (!this.model) return;
    const levels = [];
    this.model.traverse((o) => { const m = /^level_(\d+)$/.exec(o.name); if (m) levels.push([+m[1], o]); });
    const top = levels.length ? Math.max(...levels.map(([i]) => i)) : 0;
    const show = mode === "interior" ? Math.min(level, top) : top;
    for (const [i, o] of levels) o.visible = i <= show;
    const roof = this.model.getObjectByName("roof");
    if (roof) roof.visible = mode !== "interior";
    const showCeil = mode !== "interior" || !!this.ceilingVisible;
    this.model.traverse((o) => {
      if (!o.isMesh) return;
      if (/__ceilings__/.test(o.name)) o.visible = showCeil;
      if (/__lights__/.test(o.name)) o.visible = showCeil || this.lightMood === "evening" || this.lightMood === "night";
    });
    const night = mode === "night";
    this.hemi.intensity = night ? 0.05 : 0.7;
    this.sun.intensity = night ? 0.08 : 2.1;
    this.renderer.toneMappingExposure = night ? 0.85 : 1.0;
    this.scene.environmentIntensity = night ? 0.06 : 1.0;
    for (const m of this.lamps) m.emissiveIntensity = night ? 2.4 : 0;
    // Lit rooms seen from outside: the glass carries the warm interior glow.
    for (const m of this.panes) {
      m.emissive.setHex(night ? 0xffc27a : 0x000000);
      m.emissiveIntensity = night ? 0.9 : 0;
      m.opacity = night ? 0.85 : 0.32;
    }
    this.renderer.setClearColor(night ? 0x07080c : 0x0b0a09, 1);
    // Daylight outside: the sky, open ground and a sky-tinted fill. Inside,
    // at night and for Vastu the studio dark reads the rooms better — except in
    // Showcase mode where the continuous time-of-day sky stays active.
    if (this.showcase && this._timeHour != null) {
      this.mode = mode;
      this.modeLevel = level;
      this.setTimeOfDay(this._timeHour);
      return { levels: top + 1 };
    }
    const day = this.daylight && mode === "exterior";
    const moodHour = this.lightMood === "golden" ? 17.25 : this.lightMood === "evening" ? 18.6 : this.lightMood === "night" ? 20.5 : 11.5;
    if (this.sky?._canvas) {
      drawSkyForHour(this.sky._canvas, mode === "exterior" ? (this._timeHour ?? 15.0) : moodHour);
      this.sky.needsUpdate = true;
    }
    this.scene.background = this.sky || null;
    if (this.ground) this.ground.material.opacity = (day || !this.daylight || mode === "interior") ? 1 : 0;
    this.hemi.color.setHex(day ? 0xdde6ee : 0xf4ead8);
    this.hemi.groundColor.setHex(day ? 0x6b5f4f : 0x2b241c);
    if (day) this.hemi.intensity = 0.95;
    this.mode = mode;
    this.modeLevel = level;
    this.physics?.setVisibleFloor(mode === "interior" ? level : null);
    if (mode === "interior") {
      this.setLightMood(this.lightMood || "daylight", this.lightKelvin || 3000, this._lastRoomWorld || null);
    }
    return { levels: top + 1 };
  }

  setCeilingVisible(show) {
    this.ceilingVisible = !!show;
    if (!this.model) return;
    const on = this.mode !== "interior" || this.ceilingVisible;
    this.model.traverse((o) => {
      if (!o.isMesh) return;
      if (/__ceilings__/.test(o.name)) o.visible = on;
      if (/__lights__/.test(o.name)) o.visible = on || this.lightMood === "evening" || this.lightMood === "night";
    });
  }

  // Interior lighting atmosphere: daylight, golden hour, warm evening, or cozy night,
  // with fixture colour temperature (2700K / 3000K / 4000K / 5000K).
  setLightMood(mood = "daylight", kelvin = 3000, worldPos = null) {
    this.lightMood = mood;
    this.lightKelvin = kelvin;
    if (worldPos) this._lastRoomWorld = worldPos.clone ? worldPos.clone() : worldPos;
    const kHex = kelvin <= 2800 ? 0xffcb8c : kelvin <= 3300 ? 0xffe3b8 : kelvin <= 4300 ? 0xfff6e8 : 0xeef5ff;
    this.roomLight.color.setHex(kHex);
    if (this._lastRoomWorld) this.roomLight.position.copy(this._lastRoomWorld);

    if (mood === "golden") {
      if (this.sky?._canvas) { drawSkyForHour(this.sky._canvas, 17.25); this.sky.needsUpdate = true; }
      if (this.sky) this.scene.background = this.sky;
      // gary-hometown-3d calibrated warm sun + subtle cool-violet shadow fill
      this.hemi.color.setHex(0xdce6f5);
      this.hemi.groundColor.setHex(0x524234);
      this.hemi.intensity = 0.78;
      this.sun.color.setHex(0xffc078);
      this.sun.intensity = 2.15;
      this.fill.color.setHex(0xb8d2f4);
      this.fill.intensity = 0.42;
      this.roomLight.intensity = 2.4;
      this.scene.environmentIntensity = 0.82;
      this.renderer.toneMappingExposure = 1.00;
      this.renderer.setClearColor(0x13100d, 1);
      for (const m of this.lamps) m.emissiveIntensity = 1.45;
      this.physics?.updateWindowPortals(17.25, true);
    } else if (mood === "evening") {
      if (this.sky?._canvas) { drawSkyForHour(this.sky._canvas, 18.6); this.sky.needsUpdate = true; }
      if (this.sky) this.scene.background = this.sky;
      this.hemi.color.setHex(0x88a2cc);
      this.hemi.groundColor.setHex(0x322920);
      this.hemi.intensity = 0.46;
      this.sun.color.setHex(0xffa66b);
      this.sun.intensity = 0.45;
      this.fill.color.setHex(0x9cb8e2);
      this.fill.intensity = 0.28;
      this.roomLight.intensity = 4.2;
      this.scene.environmentIntensity = 0.42;
      this.renderer.toneMappingExposure = 1.00;
      this.renderer.setClearColor(0x101117, 1);
      for (const m of this.lamps) m.emissiveIntensity = 2.4;
      this.physics?.updateWindowPortals(18.6, true);
    } else if (mood === "night") {
      if (this.sky?._canvas) { drawSkyForHour(this.sky._canvas, 20.6); this.sky.needsUpdate = true; }
      if (this.sky) this.scene.background = this.sky;
      this.hemi.color.setHex(0x4b5c80);
      this.hemi.groundColor.setHex(0x1e1812);
      this.hemi.intensity = 0.28;
      this.sun.intensity = 0.12;
      this.fill.intensity = 0.18;
      this.roomLight.intensity = 5.4;
      this.scene.environmentIntensity = 0.24;
      this.renderer.toneMappingExposure = 0.98;
      this.renderer.setClearColor(0x08090e, 1);
      for (const m of this.lamps) m.emissiveIntensity = 3.0;
      this.physics?.updateWindowPortals(20.6, true);
    } else {
      // Daylight calibrated to real photography (gary-hometown-3d/light.py):
      // warm sunlit key + cool sky-blue shadow bounce (shadows only 1-2 stops below lit surfaces!)
      if (this.sky?._canvas) { drawSkyForHour(this.sky._canvas, 15.8); this.sky.needsUpdate = true; }
      if (this.sky) this.scene.background = this.sky;
      const day = this.daylight && this.mode === "exterior";
      this.hemi.color.setHex(0xc8def8);
      this.hemi.groundColor.setHex(0x6e5f4f);
      this.hemi.intensity = day ? 1.05 : 0.84;
      this.sun.color.setHex(0xffe8c7);
      this.sun.intensity = day ? 2.25 : 1.95;
      this.fill.color.setHex(0xb8d4f6);
      this.fill.intensity = day ? 0.52 : 0.42;
      this.roomLight.intensity = day ? 0.85 : 1.45;
      this.scene.environmentIntensity = day ? 1.0 : 0.86;
      this.renderer.toneMappingExposure = day ? 1.02 : 0.98;
      this.renderer.setClearColor(0x0b0a09, 1);
      for (const m of this.lamps) m.emissiveIntensity = 0.85;
      this.physics?.updateWindowPortals(15.8, !day);
    }
    this.setCeilingVisible(this.ceilingVisible);
  }


  // Vastu over the model, read as a plan: the floor washed in the nine zone
  // tints, each key room ringed in its verdict colour, the quarters named
  // around the house (labels that stay legible at any size), and a dashed arc
  // for every move or swap that would help.
  setVastu(data, level = 0) {
    this.clearVastu();
    this.vastuData = data; this.vastuLevel = level;
    if (!data || !this.model) return;
    const g = (this.vastu = new THREE.Group());
    const lv = data.levels.find((l) => l.index === level) || data.levels[0];
    const y = (lv?.base ?? 0.45) + 0.03;
    const V = (x, py, h = y) => new THREE.Vector3(x, h, -py);
    this.pins = [];
    const tag = (cls, html, obj, dy = 0) => {
      const el = document.createElement("div");
      el.className = cls; el.innerHTML = html;
      this.host.append(el);
      this.pins.push({ el, obj, dy });
      return el;
    };

    // Zone tints: one flat shape per cell, opaque, on the floor.
    for (const z of data.zones) {
      const shape = new THREE.Shape(z.polygon.map(([x, py]) => new THREE.Vector2(x, py)));
      const geo = new THREE.ShapeGeometry(shape);
      geo.rotateX(-Math.PI / 2);
      const base = new THREE.Color(0xe2d8c6).lerp(new THREE.Color(z.colour), z.dir === "CENTRE" ? 0.25 : 0.55);
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: base }));
      m.position.y = y;
      g.add(m);
      const edge = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(z.polygon.map(([x, py]) => V(x, py, y + 0.01))),
        new THREE.LineBasicMaterial({ color: 0x1c1a17, transparent: true, opacity: 0.45 }));
      g.add(edge);
    }
    // The quarters named outside the house, and the centre kept open.
    const [x0, y0, x1, y1] = data.envelope;
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, pad = 1.4;
    for (const z of data.zones) {
      const [px, py] = z.point;
      const out = z.dir === "CENTRE" ? V(px, py, y + 0.2)
        : V(cx + (px - cx) * (1 + pad / Math.max(1e-3, Math.abs(px - cx) + Math.abs(py - cy)) * 1.6), cy + (py - cy) * (1 + pad / Math.max(1e-3, Math.abs(px - cx) + Math.abs(py - cy)) * 1.6), y + 0.2);
      const o = new THREE.Object3D(); o.position.copy(out); g.add(o);
      tag(`v3-zone${z.dir === "CENTRE" ? " v3-zone--c" : ""}`,
        z.dir === "CENTRE" ? "<b>Brahmasthan</b><span>keep open</span>" : `<b>${z.dir}</b><span>${z.element}</span>`, o);
    }

    // Key rooms on this floor: a ring in the verdict colour, a chip, a move.
    // The 2D mandala's language: cream where a room fits, sand where it is out of place, brick only where it is forbidden.
    const COLS = { ideal: 0xede6dc, fair: 0xc9b497, avoid: 0xc4553f };
    for (const r of data.rooms.filter((x) => x.level === lv.index)) {
      const pts = r.polygon.map(([x, py]) => new THREE.Vector2(x, py));
      const outer = new THREE.Shape(pts);
      // Inset hole: a band about 25 cm wide just inside the walls.
      const c = pts.reduce((a, p) => a.add(p), new THREE.Vector2()).multiplyScalar(1 / pts.length);
      const hole = new THREE.Path(pts.map((p) => {
        const d = p.clone().sub(c); const L = d.length() || 1;
        return c.clone().add(d.multiplyScalar(Math.max(0.2, (L - 0.42) / L)));
      }));
      outer.holes.push(hole);
      const geo = new THREE.ShapeGeometry(outer);
      geo.rotateX(-Math.PI / 2);
      const ring = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: COLS[r.verdict] }));
      ring.position.y = y + 0.02;
      g.add(ring);
      const anchor = new THREE.Object3D(); anchor.position.copy(V(r.centre[0], r.centre[1], y + 0.1)); g.add(anchor);
      const mark = iconHTML(r.verdict === "ideal" ? "check" : r.verdict === "avoid" ? "close" : "dash", "ico ico--sm");
      const move = r.target ? (r.swap ? `swap with ${r.swap}` : `better in the ${r.target}`) : "";
      const el = tag(`v3-chip v3-chip--${r.verdict}`, `<b>${mark} ${r.name}</b><span>${r.zone}${move ? ` · ${move}` : ""}</span>`, anchor);
      el.title = `${r.rule}\nIdeal: ${r.ideal.join(", ")}${r.avoid.length ? `\nAvoid: ${r.avoid.join(", ")}` : ""}\n${r.why || ""}${r.remedy ? `\nIf it stays: ${r.remedy}` : ""}`;
      if (r.target_point) {
        const a = V(r.centre[0], r.centre[1], y + 0.4), b = V(r.target_point[0], r.target_point[1], y + 0.4);
        const mid = a.clone().lerp(b, 0.5); mid.y += Math.max(1.2, a.distanceTo(b) * 0.4);
        const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
        const arc = new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(40)),
          new THREE.LineDashedMaterial({ color: COLS[r.verdict], dashSize: 0.3, gapSize: 0.18 }));
        arc.computeLineDistances();
        const tip = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.42, 14), new THREE.MeshBasicMaterial({ color: COLS[r.verdict] }));
        tip.position.copy(b);
        tip.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), curve.getTangent(1).normalize());
        g.add(arc, tip);
      }
    }
    this.model.add(g);
    // Look down on the floor so it reads as a plan.
    const focus = this.model.localToWorld(V(cx, cy));
    const span = Math.max(x1 - x0, y1 - y0) + pad * 4;
    const to = new THREE.Vector3(focus.x + span * 0.05, focus.y + span * 2.1, focus.z + span * 0.7);
    const from = this.camera.position.clone(), t0 = this.controls.target.clone();
    this.controls.autoRotate = false;
    const start = performance.now();
    const step = (now) => {
      const k = Math.min(1, (now - start) / 900), e = 1 - Math.pow(1 - k, 3);
      this.camera.position.lerpVectors(from, to, e);
      this.controls.target.lerpVectors(t0, focus, e);
      if (k < 1 && this.vastu === g) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  clearVastu() {
    if (this.vastu) {
      this.vastu.removeFromParent();
      this.vastu.traverse((o) => { o.geometry?.dispose(); o.material?.dispose?.(); });
    }
    this.vastu = null;
    (this.pins || []).forEach((p) => p.el.remove());
    this.pins = [];
  }

  _pinsTick() {
    if (!this.pins?.length) return;
    const w = this.host.clientWidth, h = this.host.clientHeight;
    const v = new THREE.Vector3();
    for (const p of this.pins) {
      p.obj.getWorldPosition(v);
      v.y += p.dy;
      v.project(this.orthoKind ? this.ortho : this.camera);
      const hidden = v.z > 1 || Math.abs(v.x) > 1.1 || Math.abs(v.y) > 1.1;
      p.el.style.opacity = hidden ? "0" : "1";
      p.el.style.transform = `translate(-50%, -50%) translate(${(v.x * 0.5 + 0.5) * w}px, ${(-v.y * 0.5 + 0.5) * h}px)`;
    }
  }

  // Drawings from the model itself: an elevation is the house seen square-on
  // from one side, a section is the house cut through and seen from the cut,
  // the roof and site plans are seen from directly above. All orthographic,
  // all lit by a sun you can move, so the shadows read the depth of every
  // projection - the way a rendered presentation elevation does.
  setOrtho(kind, { cut = 0.5 } = {}) {
    if (!this.model) return;
    this.cut = cut;
    this.orthoKind = kind;
    this.controls.autoRotate = false;
    const box = new THREE.Box3().setFromObject(this.model);
    const size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3());
    const W = this.host.clientWidth || 1, H = this.host.clientHeight || 1, aspect = W / H;
    const top = kind === "roof" || kind === "site";
    // What the frame must hold: width x height of the projection.
    const span = top ? [size.x, size.z] : kind === "E" || kind === "W" || kind === "sectionB" ? [size.z, size.y] : [size.x, size.y];
    const fit = kind === "site" ? 1.15 : 1.25;
    let hw = (span[0] / 2) * fit, hh = (span[1] / 2) * fit;
    if (hw / hh > aspect) hh = hw / aspect; else hw = hh * aspect;
    const cam = (this.ortho ||= new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 1000));
    cam.left = -hw; cam.right = hw; cam.top = hh; cam.bottom = -hh;
    const far = Math.max(size.x, size.y, size.z) * 4;
    cam.up.set(0, 1, 0);
    const look = mid.clone();
    if (top) { cam.position.set(mid.x, mid.y + far, mid.z + 0.001); cam.up.set(0, 0, -1); look.copy(mid); }
    else if (kind === "S" || kind === "sectionA") cam.position.set(mid.x, mid.y, mid.z + far);
    else if (kind === "N") cam.position.set(mid.x, mid.y, mid.z - far);
    else if (kind === "E" || kind === "sectionB") cam.position.set(mid.x + far, mid.y, mid.z);
    else cam.position.set(mid.x - far, mid.y, mid.z);
    cam.far = far * 3;
    cam.lookAt(look);
    cam.updateProjectionMatrix();
    this.controls.object = cam;
    this.controls.target.copy(look);
    this.controls.enableRotate = false;
    this.controls.screenSpacePanning = true;
    this.controls.update();
    // A section: everything nearer than the cut is clipped away.
    this.renderer.localClippingEnabled = true;
    const plane = kind === "sectionA" ? new THREE.Plane(new THREE.Vector3(0, 0, -1), box.min.z + size.z * cut)
      : kind === "sectionB" ? new THREE.Plane(new THREE.Vector3(-1, 0, 0), box.min.x + size.x * cut) : null;
    this.renderer.clippingPlanes = plane ? [plane] : [];
    // Roof plan: the whole house. Site plan: the same, wider. Elevations and
    // sections show every floor.
    this.model.traverse((o) => { if (/^level_\d+$/.test(o.name) || o.name === "roof") o.visible = true; });
    this.ground.visible = kind === "site";
    // The compound wall and planting would hide the ground floor in an
    // elevation; drawings show the building alone, the site plan shows all.
    const site = this.model.getObjectByName("site");
    if (site) site.visible = kind === "site" || kind === "roof";
    this._datums(kind, box);
    this.setSun(this.sunHour ?? 15);
  }

  // Level datums down the side of an elevation or section: FFL heights.
  _datums(kind, box) {
    (this.datums || []).forEach((d) => d.el.remove());
    this.datums = [];
    if (kind === "roof" || kind === "site") return;
    const levels = [];
    this.model.traverse((o) => {
      const m = /^level_(\d+)$/.exec(o.name);
      if (m) { const b = new THREE.Box3().setFromObject(o); if (!b.isEmpty()) levels.push([+m[1], b.min.y]); }
    });
    levels.sort((a, b) => a[0] - b[0]);
    const roof = this.model.getObjectByName("roof");
    if (roof) { const b = new THREE.Box3().setFromObject(roof); if (!b.isEmpty()) levels.push(["Top", b.max.y]); }
    const ground = box.min.y + 0.12;
    for (const [i, yv] of levels) {
      const el = document.createElement("div");
      el.className = "v3-datum";
      el.innerHTML = `<b>${i === "Top" ? "TOP" : i === 0 ? "GROUND FFL" : `LEVEL ${i} FFL`}</b><span>+${(yv - ground).toFixed(2)} m</span>`;
      this.host.append(el);
      this.datums.push({ el, y: yv });
    }
  }

  // The sun's position for an hour of a summer day, as an arc east to west.
  setSun(hour) {
    this.sunHour = hour;
    const t = (hour - 6) / 12, a = Math.PI * Math.min(1, Math.max(0, t));
    const box = new THREE.Box3().setFromObject(this.model);
    const span = box.getSize(new THREE.Vector3()).length();
    this.sun.position.set(Math.cos(a) * span * 1.2, Math.sin(a) * span * 1.1 + span * 0.15, span * 0.55);
    this.sun.intensity = 0.4 + 1.9 * Math.sin(a);
    const low = Math.sin(a) < 0.35;
    this.sun.color.setHex(low ? 0xffc690 : 0xfff1dc);
  }

  exitOrtho() {
    this.orthoKind = null;
    this.renderer.clippingPlanes = [];
    this.controls.object = this.camera;
    this.controls.enableRotate = true;
    (this.datums || []).forEach((d) => d.el.remove());
    this.datums = [];
    if (this.ground) this.ground.visible = true;
    const site = this.model?.getObjectByName("site");
    if (site) site.visible = true;
  }

  _datumTick() {
    if (!this.datums?.length || !this.ortho) return;
    const h = this.host.clientHeight;
    const v = new THREE.Vector3();
    for (const d of this.datums) {
      v.set(this.controls.target.x, d.y, this.controls.target.z).project(this.ortho);
      d.el.style.transform = `translate(0, -50%) translate(16px, ${(-v.y * 0.5 + 0.5) * h}px)`;
    }
  }


  // Smoothly glide camera & controls to a target pose.
  _glideCamera(eye, at, instant = false, ms = 750) {
    this.controls.autoRotate = false;
    if (instant || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      this.camera.position.copy(eye);
      this.controls.target.copy(at);
      this.controls.update();
      return;
    }
    const from = this.camera.position.clone(), t0 = this.controls.target.clone();
    const start = performance.now();
    const glideId = (this._glideId = (this._glideId || 0) + 1);
    const step = (now) => {
      if (glideId !== this._glideId) return;
      const k = Math.min(1, (now - start) / ms), e = 1 - Math.pow(1 - k, 3);
      this.camera.position.lerpVectors(from, eye, e);
      this.controls.target.lerpVectors(t0, at, e);
      this.controls.update();
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  _floorBase(level = 0) {
    let base = 0;
    const g = this.model?.getObjectByName(`level_${level}`);
    if (g) {
      const bb = new THREE.Box3().setFromObject(g);
      if (!bb.isEmpty()) base = bb.min.y;
    }
    return base - (this.model?.position?.y || 0);
  }

  // Stand above a room corner looking down into it: a crisp architectural dollhouse view.
  focusRoom(box, level = 0, instant = false) {
    if (!this.model) return;
    this.camera.fov = 34;
    this.camera.updateProjectionMatrix();
    this.controls.minDistance = 1.2;
    this.controls.maxDistance = Math.max(this.span || 20, 12) * 3;
    this.controls.maxPolarAngle = Math.PI * 0.49;
    this.setMode("interior", level);
    const local = (x, y, h) => this.model.localToWorld(new THREE.Vector3(x, h, -y));
    const cx = (box.x0 + box.x1) / 2, cy = (box.y0 + box.y1) / 2;
    const w = box.x1 - box.x0, d = box.y1 - box.y0;
    const floorY = this._floorBase(level);
    this._lastRoomWorld = local(cx, cy, floorY + 2.35);
    if (this.roomLight) this.roomLight.position.copy(this._lastRoomWorld);
    const fov = (this.camera.fov * Math.PI) / 180;
    const fit = (Math.max(w, d) + 2.0) / (2 * Math.tan(fov / 2)) / Math.min(1, this.camera.aspect || 1);
    const eye = local(cx - 0.34 * fit, cy - 0.52 * fit, floorY + 0.82 * fit);
    const at = local(cx, cy, floorY + 0.55);
    this._glideCamera(eye, at, instant, 820);
  }

  // Step right inside a room at eye height (1.48 m) with a wide 64° architectural lens
  // so you can see the entire room (floor, walls, ceiling, furniture) clearly without wall/plant clipping.
  focusRoomEyeLevel(box, level = 0, instant = false, corner = 0, avoid = [], hero = null) {
    if (!this.model) return;
    this.camera.near = 0.08;
    this.camera.fov = 64;
    this.camera.updateProjectionMatrix();
    this.controls.minDistance = 0.25;
    this.controls.maxDistance = 12;
    this.controls.maxPolarAngle = Math.PI * 0.84;
    this.setMode("interior", level);
    const local = (x, y, h) => this.model.localToWorld(new THREE.Vector3(x, h, -y));
    const cx = (box.x0 + box.x1) / 2, cy = (box.y0 + box.y1) / 2;
    const w = box.x1 - box.x0, d = box.y1 - box.y0;
    const floorY = this._floorBase(level);
    this._lastRoomWorld = local(cx, cy, floorY + 2.35);
    if (this.roomLight) this.roomLight.position.copy(this._lastRoomWorld);
    // Keep camera safely inset inside interior wall thickness (~0.23m) + skirting + plants
    const padX = Math.min(0.68, Math.max(0.42, w * 0.19));
    const padY = Math.min(0.68, Math.max(0.42, d * 0.19));
    const corners = [
      [box.x0 + padX, box.y0 + padY,  1,  1],
      [box.x1 - padX, box.y0 + padY, -1,  1],
      [box.x1 - padX, box.y1 - padY, -1, -1],
      [box.x0 + padX, box.y1 - padY,  1, -1],
    ];
    let cIdx = corner == null ? 0 : (((corner % 4) + 4) % 4);
    if (corner == null && (hero || (Array.isArray(avoid) && avoid.length))) {
      // Pick the corner farthest from tall obstructions AND opposite the hero furniture piece
      let bestScore = -1e9;
      for (let i = 0; i < 4; i++) {
        const [px, py] = corners[i];
        let minD = 3.5;
        for (const a of (avoid || [])) {
          const dist = Math.hypot(px - a.x, py - a.y);
          if (dist < minD) minD = dist;
        }
        const heroDist = hero ? Math.hypot(px - hero.x, py - hero.y) : 0;
        const score = minD * 1.2 + heroDist * 0.9;
        if (score > bestScore) { bestScore = score; cIdx = i; }
      }
    }
    const [ex, ey, sx, sy] = corners[cIdx];
    const ax = hero ? (cx * 0.55 + hero.x * 0.45) : (cx + sx * w * 0.08);
    const ay = hero ? (cy * 0.55 + hero.y * 0.45) : (cy + sy * d * 0.08);
    const eye = local(ex, ey, floorY + 1.48);
    const at = local(ax, ay, floorY + 1.05);
    this._glideCamera(eye, at, instant, 680);
  }

  // Zero-latency live colour swap directly on loaded Three.js interior materials
  // (eliminates full GLB reloads whenever the user taps a paint, fabric, wood, or rug swatch!).
  updateStudioColor(roomTag, field, hex) {
    if (!this.model || !hex) return false;
    const FIELD_PREFIX = {
      wall: "int_wall_",
      accent: "int_accent_",
      ceiling_colour: "int_ceiling_",
      joinery: "int_joinery_",
      upholstery: "int_uph_",
      metal: "int_metal_",
      curtain_colour: "int_curtain_",
      rug_colour: "int_rug_",
      counter: "int_counter_",
      linen: "int_linen_",
    };
    const pfx = FIELD_PREFIX[field];
    if (!pfx) return false;
    const targetSuffix = roomTag ? `${pfx}${roomTag}` : null;
    const col = new THREE.Color(hex);
    let hits = 0;
    this.model.traverse((o) => {
      if (!o.isMesh || !o.material) return;
      const key = (o.name || "").split("__").pop();
      const match = targetSuffix ? key === targetSuffix : key.startsWith(pfx);
      if (match) {
        o.material.color.copy(col);
        o.material.needsUpdate = true;
        hits++;
      }
    });
    return hits > 0;
  }

  setInsideAutoPan(on) {
    if (!this.controls) return;
    this.controls.autoRotate = !!on;
    this.controls.autoRotateSpeed = on ? 0.55 : 0;
  }

  // Auto-zoom camera inside the room aimed directly at the surface or piece the user opened!
  focusRoomSurface(box, targetKind = "room", level = 0, itemPos = null) {
    if (!this.model || !box) return;
    const isCeiling = /^(ceiling|cove|lighting|light_mood|fixture)/.test(targetKind);
    const isFloor = /^(floor|rug)/.test(targetKind);
    const isCurtain = /^(curtain)/.test(targetKind);
    const isWall = /^(wall|accent|wall_art)/.test(targetKind);

    this.camera.fov = isCeiling || isWall || isCurtain || itemPos ? 54 : 42;
    this.camera.updateProjectionMatrix();
    this.controls.minDistance = 0.25;
    this.controls.maxDistance = Math.max(this.span || 20, 12) * 2.8;
    this.controls.maxPolarAngle = isCeiling ? Math.PI * 0.88 : Math.PI * 0.78;
    this.setMode("interior", level);
    if (isCeiling) this.setCeilingVisible(true);

    const local = (x, y, h) => this.model.localToWorld(new THREE.Vector3(x, h, -y));
    const cx = (box.x0 + box.x1) / 2, cy = (box.y0 + box.y1) / 2;
    const w = box.x1 - box.x0, d = box.y1 - box.y0;
    const floorY = this._floorBase(level);
    this._lastRoomWorld = local(cx, cy, floorY + 2.35);
    if (this.roomLight) this.roomLight.position.copy(this._lastRoomWorld);

    const padX = Math.min(0.48, w * 0.16), padY = Math.min(0.48, d * 0.16);
    let eye, at;
    if (itemPos) {
      // Frame a specific furniture piece from across the room
      const sx = itemPos.x < cx ? 1 : -1;
      const sy = itemPos.y < cy ? 1 : -1;
      const ex = Math.max(box.x0 + 0.35, Math.min(box.x1 - 0.35, itemPos.x + sx * Math.max(1.5, w * 0.42)));
      const ey = Math.max(box.y0 + 0.35, Math.min(box.y1 - 0.35, itemPos.y + sy * Math.max(1.5, d * 0.42)));
      eye = local(ex, ey, floorY + 1.55);
      at = local(itemPos.x, itemPos.y, floorY + 0.65);
    } else if (isCeiling) {
      eye = local(box.x0 + padX, box.y0 + padY, floorY + 1.10);
      at = local(cx + w * 0.08, cy + d * 0.08, floorY + 2.45);
    } else if (isFloor) {
      eye = local(cx - w * 0.28, cy - d * 0.44, floorY + 2.55);
      at = local(cx, cy, floorY + 0.18);
    } else if (isCurtain) {
      eye = local(cx - w * 0.20, box.y0 + padY, floorY + 1.48);
      at = local(cx + w * 0.10, box.y1 - 0.25, floorY + 1.45);
    } else {
      eye = local(box.x0 + padX, box.y0 + padY, floorY + 1.52);
      at = local(cx + w * 0.12, cy + d * 0.12, floorY + (isWall ? 1.38 : 0.95));
    }
    this._glideCamera(eye, at, false, 680);
  }

  // Full cutaway view of one floor so you see how every room flows together.
  focusFloor(level = 0, instant = false) {
    if (!this.model) return;
    this.camera.fov = 34;
    this.camera.updateProjectionMatrix();
    this.controls.minDistance = 2.0;
    this.controls.maxDistance = Math.max(this.span || 20, 12) * 3.5;
    this.controls.maxPolarAngle = Math.PI * 0.49;
    this.setMode("interior", level);
    const box = this._levelBox(level);
    if (box.isEmpty()) return;
    const centre = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const span = Math.max(size.x, size.z) * 1.15;
    this._lastRoomWorld = new THREE.Vector3(centre.x, box.min.y + 2.4, centre.z);
    if (this.roomLight) this.roomLight.position.copy(this._lastRoomWorld);
    const fov = (this.camera.fov * Math.PI) / 180;
    const dist = (span / (2 * Math.tan(fov / 2))) / Math.min(1, this.camera.aspect || 1) * 1.12;
    const eye = new THREE.Vector3(centre.x + dist * 0.48, box.min.y + dist * 0.84, centre.z + dist * 0.56);
    const at = new THREE.Vector3(centre.x, box.min.y + 0.6, centre.z);
    this._glideCamera(eye, at, instant, 750);
  }

  // ── Luxury Architectural Showcase API (time-of-day, floor hover, 360° room, viewpoints) ──

  onFrame(cb) {
    this._frameCbs.add(cb);
    return () => this._frameCbs.delete(cb);
  }

  snapshotDataUrl() {
    this.renderer.render(this.scene, this.orthoKind ? this.ortho : this.camera);
    try { return this.renderer.domElement.toDataURL("image/jpeg", 0.84); } catch { return ""; }
  }

  // Convert plan-space (x, y) + floor-relative height to host screen pixels.
  projectPlanPoint(x, y, level = 0, heightOffset = 1.65) {
    if (!this.model) return null;
    const floorY = this._floorBase(level);
    const wv = this.model.localToWorld(new THREE.Vector3(x, floorY + heightOffset, -y));
    wv.project(this.orthoKind ? this.ortho : this.camera);
    const W = this.host.clientWidth, H = this.host.clientHeight;
    return {
      x: (wv.x * 0.5 + 0.5) * W,
      y: (-wv.y * 0.5 + 0.5) * H,
      visible: wv.z >= -1 && wv.z <= 1 && wv.x >= -1.08 && wv.x <= 1.08 && wv.y >= -1.08 && wv.y <= 1.08,
    };
  }

  // Provide room centers [{ x, y, level }] so multi-room architectural warm lights
  // illuminate the active floor as evening/night falls.
  setRoomLightAnchors(anchors = []) {
    this._roomAnchors = anchors;
    while (this.roomLights.length < 8) {
      const pl = new THREE.PointLight(0xffd29a, 0.0, 12, 1.45);
      this.scene.add(pl);
      this.roomLights.push(pl);
    }
    if (this._timeHour != null) this.setTimeOfDay(this._timeHour);
  }

  // Architectural dusk & night lighting rig: warm 2700K facade wall-washers,
  // balcony/portico sconces, subtle turquoise underwater pool light & garden uplights.
  _clearExteriorNightLights() {
    if (this._nightRig) {
      this.scene.remove(this._nightRig);
      this._nightRig.traverse((o) => { o.material?.dispose?.(); });
      this._nightRig = null;
    }
    this._extWashLights = [];
    this._extSconceHalos = [];
    this._poolLights = [];
  }

  _buildExteriorNightLights() {
    this._clearExteriorNightLights();
    if (!this.model) return;
    const hBox = this._houseBox();
    if (hBox.isEmpty()) return;
    const rig = new THREE.Group();
    rig.name = "_architectural_night_rig";
    const hSize = hBox.getSize(new THREE.Vector3());
    const hCen = hBox.getCenter(new THREE.Vector3());

    // Place 6 warm architectural grazing lights around the house perimeter so
    // every facade, colonnade, louver & balcony glows richly at twilight/night.
    const yLo = hBox.min.y + Math.min(2.1, hSize.y * 0.32);
    const yHi = hBox.min.y + Math.max(2.6, hSize.y * 0.66);
    const padX = Math.max(1.3, hSize.x * 0.14);
    const padZ = Math.max(1.3, hSize.z * 0.14);
    const washSpecs = [
      [hCen.x, yLo, hBox.max.z + padZ, 1.15, 16],
      [hCen.x, yHi, hBox.min.z - padZ, 1.00, 16],
      [hBox.max.x + padX, yLo, hCen.z, 1.05, 15],
      [hBox.min.x - padX, yHi, hCen.z, 1.00, 15],
      [hBox.max.x + padX * 0.65, yHi, hBox.max.z + padZ * 0.65, 0.90, 14],
      [hBox.min.x - padX * 0.65, yLo, hBox.min.z - padZ * 0.65, 0.90, 14],
    ];
    for (const [x, y, z, mult, dist] of washSpecs) {
      const pl = new THREE.PointLight(0xffbe6b, 0.0, dist, 1.35);
      pl.position.set(x, y, z);
      pl.userData.mult = mult;
      rig.add(pl);
      this._extWashLights.push(pl);
    }

    // Subtle warm sconce bloom sprites hugging the 4 upper & lower facade piers
    const sconcePts = [
      [hBox.min.x + 0.3, hBox.min.y + 2.35, hBox.max.z + 0.16],
      [hBox.max.x - 0.3, hBox.min.y + 2.35, hBox.max.z + 0.16],
      [hBox.min.x + 0.3, hBox.min.y + 2.35, hBox.min.z - 0.16],
      [hBox.max.x - 0.3, hBox.min.y + 2.35, hBox.min.z - 0.16],
    ];
    for (const [x, y, z] of sconcePts) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({
        map: glowHaloTexture(),
        color: 0xffcf84,
        transparent: true,
        opacity: 0.0,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      }));
      sp.position.set(x, y, z);
      sp.scale.set(1.65, 1.65, 1.65);
      rig.add(sp);
      this._extSconceHalos.push(sp);
    }

    // Detect swimming pool water mesh and add glowing turquoise underwater illumination!
    const poolBox = new THREE.Box3();
    this.model.traverse((o) => {
      if (!o.isMesh) return;
      for (const mat of [].concat(o.material || [])) {
        if (mat?.name === "pool_water") poolBox.expandByObject(o);
      }
    });
    if (!poolBox.isEmpty()) {
      const pc = poolBox.getCenter(new THREE.Vector3());
      const poolPl = new THREE.PointLight(0x36e4f5, 0.0, 14, 1.35);
      poolPl.position.set(pc.x, poolBox.max.y + 0.55, pc.z);
      rig.add(poolPl);
      this._poolLights.push(poolPl);
    }

    this._nightRig = rig;
    this.scene.add(rig);
  }

  // Continuous time-of-day lighting (6.0 = 6 AM sunrise, 17.25 = 5:15 PM golden, 20.0 = 8 PM night).
  setTimeOfDay(hour = 17.25) {
    const h = Math.max(6.0, Math.min(22.5, Number(hour) || 17.25));
    this._timeHour = h;
    if (this.sky?._canvas) {
      drawSkyForHour(this.sky._canvas, h);
      this.sky.needsUpdate = true;
    }
    const isCutaway = this.mode === "interior" && !this._room360;
    const isDark = h >= 18.4;
    const duskT = Math.max(0, Math.min(1, (h - 16.0) / 3.4));   // 0 at 4pm -> 1 at 7:24pm
    const nightT = Math.max(0, Math.min(1, (h - 18.0) / 1.9));  // 0 at 6pm -> 1 at 7:54pm
    const goldenT = Math.max(0, 1 - Math.abs(h - 17.25) / 1.85);

    // Sun arc from East (6 AM) through Zenith (12:30 PM) to low West (6:45 PM)
    const season = this._sunSeason || "equinox";
    const sElevMul = season === "summer" ? 1.18 : season === "winter" ? 0.72 : 1.0;
    const sZShift = season === "summer" ? -0.35 : season === "winter" ? 0.95 : 0.35;
    const span = this.span || 22;
    const dayFrac = Math.max(0.03, Math.min(0.97, (h - 6.0) / 13.0));
    const elev = Math.sin(Math.PI * dayFrac);
    const azim = Math.PI * (0.12 + 0.78 * dayFrac);
    if (nightT < 0.85) {
      this.sun.position.set(
        Math.cos(azim) * span * 1.4,
        Math.max(span * 0.22, elev * span * 1.45 * sElevMul),
        Math.sin(azim) * span * 0.95 + span * sZShift,
      );
    } else {
      // Crisp three-quarter architectural moonlight key casting sculptural relief
      this.sun.position.set(-span * 0.65, span * 1.35, span * 0.95);
    }

    const sunDay = new THREE.Color(0xfff1dc);
    const sunGold = new THREE.Color(0xffb468);
    const sunMoon = new THREE.Color(0x96b8f5);
    const sunCol = sunDay.clone().lerp(sunGold, goldenT * 0.92).lerp(sunMoon, nightT);
    this.sun.color.copy(sunCol);
    // Keep clean silver-blue moonlight key (>= 0.82) so facades never crush to pitch black
    this.sun.intensity = Math.max(0.82, (2.25 * (0.38 + 0.62 * elev)) * (1 - nightT * 0.60));

    const hemiDay = new THREE.Color(0xdde6ee);
    const hemiGold = new THREE.Color(0xf6cfa8);
    const hemiNight = new THREE.Color(0x526fa8);
    this.hemi.color.copy(hemiDay).lerp(hemiGold, goldenT * 0.7).lerp(hemiNight, nightT);
    const gDay = new THREE.Color(0x6b604e);
    const gNight = new THREE.Color(0x32281e);
    this.hemi.groundColor.copy(gDay).lerp(gNight, duskT);
    this.hemi.intensity = (isCutaway ? 0.82 : 0.96) * (1 - nightT * 0.42) + 0.12;

    const fillDay = new THREE.Color(0xbcd0ff);
    const fillNight = new THREE.Color(0x88aae8);
    this.fill.color.copy(fillDay).lerp(fillNight, nightT);
    this.fill.intensity = 0.46 * (1 - nightT * 0.28) + 0.14;

    this.scene.environmentIntensity = Math.max(0.36, 1.0 - nightT * 0.62);
    this.renderer.toneMappingExposure = 1.06 + nightT * 0.04;

    // Warm architectural facade wall-washers, sconces & turquoise pool glow at dusk/night!
    const extNightVis = this.mode !== "interior" && !this._room360 && !this.orthoKind;
    const washPower = extNightVis ? (duskT * 2.2 + nightT * 4.8) : 0.0;
    for (const pl of this._extWashLights || []) {
      pl.intensity = washPower * (pl.userData.mult || 1.0);
    }
    const sconceAlpha = extNightVis ? Math.min(0.62, duskT * 0.22 + nightT * 0.42) : 0.0;
    for (const sp of this._extSconceHalos || []) {
      sp.visible = sconceAlpha > 0.02;
      sp.material.opacity = sconceAlpha;
    }
    const poolPower = extNightVis ? (duskT * 1.4 + nightT * 4.2) : 0.0;
    for (const pl of this._poolLights || []) pl.intensity = poolPower;
    for (const wm of this.waterMats || []) {
      if (wm.emissive) {
        wm.emissive.setHex(0x168ea4);
        wm.emissiveIntensity = duskT * 0.28 + nightT * 0.72;
      }
    }

    // Sky, atmospheric sunset haze & surround ground smoothly match the hour
    if (this.sky) this.scene.background = this.sky;
    const showFog = this.showcase && !this.orthoKind && !this._room360 && this.mode !== "interior";
    if (showFog) {
      const fogDay = new THREE.Color(0xcfc8bc);
      const fogGold = new THREE.Color(0xe6a874);
      const fogNight = new THREE.Color(0x0f1524);
      const fogCol = fogDay.clone().lerp(fogGold, goldenT * 0.85).lerp(fogNight, nightT);
      const density = 0.0042 + goldenT * 0.0022 + nightT * 0.0026;
      if (!this.scene.fog) this.scene.fog = new THREE.FogExp2(fogCol.getHex(), density);
      else { this.scene.fog.color.copy(fogCol); this.scene.fog.density = density; }
    } else {
      this.scene.fog = null;
    }

    // Golden-hour horizon sun halo billboard
    if (this.sunGlow) {
      this.sunGlow.position.copy(this.sun.position).multiplyScalar(2.4);
      const haloSize = span * 1.45;
      this.sunGlow.scale.set(haloSize, haloSize, 1);
      this.sunGlow.material.opacity = showFog ? Math.max(0, goldenT * 0.62 * (1 - nightT)) : 0.0;
    }

    if (this.ground) {
      this.ground.material.opacity = 1;
      const grDay = new THREE.Color(0x888172);
      const grGold = new THREE.Color(0x6b5c49);
      const grNight = new THREE.Color(0x161922);
      this.ground.material.color.copy(grDay).lerp(grGold, goldenT * 0.65).lerp(grNight, nightT);
    }

    // Warm interior fixtures & exterior glowing glass ramp smoothly after 4:30 PM!
    const lampGlow = 0.25 + duskT * 2.1 + nightT * 2.1;
    for (const m of this.lamps || []) m.emissiveIntensity = lampGlow;
    const haloAlpha = Math.min(0.65, 0.14 + duskT * 0.34 + nightT * 0.26);
    for (const sp of this.lampHalos || []) {
      const lvStr = sp.userData.lvlMatch;
      const hiddenLv = lvStr != null && this.mode === "interior" && +lvStr > (this.modeLevel || 0);
      const ceilingHidden = lvStr != null && this.mode === "interior" && !this.ceilingVisible && !this._walk && !this._room360 && duskT <= 0.25;
      sp.visible = !hiddenLv && !ceilingHidden;
      sp.material.opacity = sp.visible ? haloAlpha : 0;
    }
    const extGlow = this.mode !== "interior" ? (duskT * 0.52 + nightT * 1.15) : 0;
    for (const m of this.panes || []) {
      m.emissive.setHex(extGlow > 0.05 ? 0xffc670 : 0x000000);
      m.emissiveIntensity = extGlow;
      m.opacity = extGlow > 0.05 ? Math.min(0.88, 0.36 + extGlow * 0.38) : 0.32;
    }

    // Show interior light meshes whenever evening/night OR ceiling is visible
    if (this.model) {
      const showL = this.mode !== "interior" || !!this.ceilingVisible || duskT > 0.25;
      this.model.traverse((o) => {
        if (o.isMesh && /__lights__/.test(o.name)) o.visible = showL;
      });
    }

    // Position warm multi-room architectural lights on the active floor
    const activeLv = this.mode === "interior" ? (this.modeLevel || 0) : 0;
    const wantLights = this._room360
      ? 0
      : (this.mode === "interior" ? (0.55 + duskT * 2.8 + nightT * 4.4) : (duskT * 0.9 + nightT * 2.2));
    const onFloor = (this._roomAnchors || []).filter((a) => a.level === activeLv);
    const list = onFloor.length ? onFloor : (this._roomAnchors || []);
    const floorY = this.model ? this._floorBase(activeLv) : 0;
    for (let i = 0; i < this.roomLights.length; i++) {
      const pl = this.roomLights[i];
      const a = list[i];
      if (a && this.model && wantLights > 0.05) {
        const wp = this.model.localToWorld(new THREE.Vector3(a.x, floorY + 2.35, -a.y));
        pl.position.copy(wp);
        pl.intensity = wantLights;
        pl.distance = 13;
      } else {
        pl.intensity = 0;
      }
    }
    if (this._room360) {
      // Balanced architectural interior bounce: crisp key light + subtle floor fill so sculpted
      // Blender timber/fabric bevels read richly without blowing out matte plaster walls.
      this.roomLight.intensity = 3.6 + duskT * 3.0 + nightT * 3.4;
      this.roomLight.distance = 14;
      this.roomLight.decay = 1.35;
      this.hemi.intensity = Math.max(this.hemi.intensity, 0.72 * (1 - nightT * 0.35) + 0.16);
      this.scene.environmentIntensity = Math.max(this.scene.environmentIntensity, 0.62 - nightT * 0.20);
    } else {
      this.roomLight.intensity = isDark && this.mode === "interior" && !list.length ? 7.5 : 0;
    }
  }

  // Raycast which floor (`level_0`, `level_1`, ...) the pointer hovers on the exterior building.
  levelAt(clientX, clientY) {
    if (!this.model) return null;
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    const ray = (this._ray ||= new THREE.Raycaster());
    ray.setFromCamera(ndc, this.camera);
    const meshes = [];
    this.model.traverse((o) => { if (o.isMesh && o.visible && /^level_\d+__/.test(o.name)) meshes.push(o); });
    for (const hit of ray.intersectObjects(meshes, false)) {
      const m = /^level_(\d+)__/.exec(hit.object.name);
      if (m) return +m[1];
    }
    return null;
  }

  // Softly illuminate a hovered floor on the exterior building in warm champagne gold.
  highlightLevel(levelIndex) {
    if (this._litLevel === levelIndex) return;
    this._litLevel = levelIndex;
    this.model?.traverse((o) => {
      if (!o.isMesh || !/^level_\d+__/.test(o.name)) return;
      const m = /^level_(\d+)__/.exec(o.name);
      const on = levelIndex !== null && levelIndex !== undefined && m && +m[1] === levelIndex;
      for (const mat of [].concat(o.material)) {
        if (!mat?.emissive || this.lamps?.includes(mat) || this.panes?.includes(mat)) continue;
        mat.userData.lvGlow ??= { c: mat.emissive.getHex(), i: mat.emissiveIntensity };
        if (on) { mat.emissive.setHex(0xd6a65a); mat.emissiveIntensity = 0.24; }
        else { mat.emissive.setHex(mat.userData.lvGlow.c); mat.emissiveIntensity = mat.userData.lvGlow.i; }
      }
    });
  }

  // Strictly isolate one room so ONLY that room is visible in 360° (checks actual world-space
  // room bounds instead of array index, so every joinery/wall/floor/furniture mesh inside the
  // selected room stays 100% intact while other rooms' meshes are cleanly hidden & clipped).
  isolateRoom(box, level = 0, roomIndex = null) {
    if (!this.model || !box) return;
    this.model.updateMatrixWorld(true);
    this._isolatedRoom = { box, level, roomIndex };
    const pad = 0.42;
    const pMin = this.model.localToWorld(new THREE.Vector3(box.x0 - pad, 0, -(box.y1 + pad)));
    const pMax = this.model.localToWorld(new THREE.Vector3(box.x1 + pad, 0, -(box.y0 - pad)));
    const minX = Math.min(pMin.x, pMax.x), maxX = Math.max(pMin.x, pMax.x);
    const minZ = Math.min(pMin.z, pMax.z), maxZ = Math.max(pMin.z, pMax.z);
    this.renderer.localClippingEnabled = true;
    this.renderer.clippingPlanes = [
      new THREE.Plane(new THREE.Vector3( 1, 0,  0), -minX),
      new THREE.Plane(new THREE.Vector3(-1, 0,  0),  maxX),
      new THREE.Plane(new THREE.Vector3( 0, 0,  1), -minZ),
      new THREE.Plane(new THREE.Vector3( 0, 0, -1),  maxZ),
    ];
    // Hide interior meshes whose world-space bounding box does not intersect the selected room
    const rMin = this.model.localToWorld(new THREE.Vector3(box.x0 - 0.12, 0, -(box.y1 + 0.12)));
    const rMax = this.model.localToWorld(new THREE.Vector3(box.x1 + 0.12, 0, -(box.y0 - 0.12)));
    const rx0 = Math.min(rMin.x, rMax.x), rx1 = Math.max(rMin.x, rMax.x);
    const rz0 = Math.min(rMin.z, rMax.z), rz1 = Math.max(rMin.z, rMax.z);
    const tmpBox = new THREE.Box3();
    this.model.traverse((o) => {
      if (!o.isMesh) return;
      const key = (o.name || "").split("__").pop() || "";
      if (!/^int_/.test(key)) return;
      o.userData._preIsoVis ??= o.visible;
      tmpBox.setFromObject(o);
      if (tmpBox.isEmpty()) return;
      const overlaps = tmpBox.max.x >= rx0 && tmpBox.min.x <= rx1 && tmpBox.max.z >= rz0 && tmpBox.min.z <= rz1;
      o.visible = overlaps && o.userData._preIsoVis;
    });
  }

  clearRoomIsolation() {
    if (!this._isolatedRoom) return;
    this._isolatedRoom = null;
    if (!this.orthoKind) this.renderer.clippingPlanes = [];
    this.model?.traverse((o) => {
      if (o.isMesh && o.userData._preIsoVis !== undefined) {
        o.visible = o.userData._preIsoVis;
        delete o.userData._preIsoVis;
      }
    });
  }

  // Enter live interactive 360° eye-level camera right inside a specific room!
  enterRoom360(box, level = 0, { onAzimuth, autoPan = null, keepDoorsClosed = false, roomIndex = null, hero = null } = {}) {
    if (!this.model) return;
    if (!this._room360) {
      this._room360Saved = {
        pos: this.camera.position.clone(),
        target: this.controls.target.clone(),
        fov: this.camera.fov,
        mode: this.mode || "interior",
        level: this.modeLevel || 0,
        ceil: this.ceilingVisible,
      };
    } else {
      this._unbind360?.();
    }
    this.clearRoomIsolation();
    this.highlightLevel(null);
    this.setMode("interior", level);
    this.setCeilingVisible(true);

    const floorY = this._floorBase(level);
    const cx = (box.x0 + box.x1) / 2, cy = (box.y0 + box.y1) / 2;
    const eye = this.model.localToWorld(new THREE.Vector3(cx, floorY + 1.50, -cy));
    this._lastRoomWorld = this.model.localToWorld(new THREE.Vector3(cx, floorY + 2.38, -cy));
    this.roomLight.position.copy(this._lastRoomWorld);

    // Aim initial 360° heading straight at the room's hero piece (sofa, bed, counter, table)
    let initYaw = 0.72;
    if (hero && hero.x != null && hero.y != null) {
      const targetW = this.model.localToWorld(new THREE.Vector3(hero.x, floorY + 1.0, -hero.y));
      const dx = targetW.x - eye.x, dz = targetW.z - eye.z;
      if (Math.hypot(dx, dz) > 0.15) initYaw = Math.atan2(dx, dz);
    }

    if (roomIndex != null) {
      this.isolateRoom(box, level, roomIndex);
    }

    this.controls.enabled = false;
    this.controls.autoRotate = false;
    this.camera.near = 0.08;
    this.camera.fov = 66;
    this.camera.updateProjectionMatrix();
    this.camera.position.copy(eye);

    const wantPan = autoPan != null ? !!autoPan : !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const state = (this._room360 = {
      eye,
      level,
      floorY,
      yaw: initYaw,
      pitch: -0.06,
      targetYaw: initYaw,
      targetPitch: -0.06,
      autoPan: wantPan,
      keepDoorsClosed: !!keepDoorsClosed,
      dragging: false,
      lastX: 0,
      lastY: 0,
      onAzimuth,
    });

    const dom = this.renderer.domElement;
    const onDown = (e) => {
      state.dragging = true;
      state.autoPan = false;
      state.lastX = e.clientX;
      state.lastY = e.clientY;
      dom.setPointerCapture?.(e.pointerId);
    };
    const onMove = (e) => {
      if (!state.dragging) return;
      const dx = e.clientX - state.lastX, dy = e.clientY - state.lastY;
      state.lastX = e.clientX; state.lastY = e.clientY;
      state.targetYaw += dx * 0.0062;
      state.targetPitch = Math.max(-0.68, Math.min(0.68, state.targetPitch + dy * 0.0048));
    };
    const onUp = (e) => {
      state.dragging = false;
      try { dom.releasePointerCapture?.(e.pointerId); } catch {}
    };
    const onWheel = (e) => {
      e.preventDefault();
      this.camera.fov = Math.max(44, Math.min(78, this.camera.fov + e.deltaY * 0.03));
      this.camera.updateProjectionMatrix();
    };
    dom.addEventListener("pointerdown", onDown);
    dom.addEventListener("pointermove", onMove);
    dom.addEventListener("pointerup", onUp);
    dom.addEventListener("pointercancel", onUp);
    dom.addEventListener("wheel", onWheel, { passive: false });
    this._unbind360 = () => {
      dom.removeEventListener("pointerdown", onDown);
      dom.removeEventListener("pointermove", onMove);
      dom.removeEventListener("pointerup", onUp);
      dom.removeEventListener("pointercancel", onUp);
      dom.removeEventListener("wheel", onWheel);
    };

    if (this._timeHour != null) this.setTimeOfDay(this._timeHour);
    else this.setLightMood(this.lightMood || "daylight", this.lightKelvin || 3000, this._lastRoomWorld);
  }

  setRoom360AutoPan(on) {
    if (this._room360) this._room360.autoPan = !!on;
  }

  // Smoothly turn the 360° camera inside the room to look directly at a piece or surface
  lookAtRoom360(x, y, h = 0.9, level = null) {
    if (!this._room360 || !this.model) return;
    const s = this._room360;
    const fy = level != null ? this._floorBase(level) : s.floorY;
    const targetW = this.model.localToWorld(new THREE.Vector3(x, fy + h, -y));
    const dx = targetW.x - s.eye.x, dy = targetW.y - s.eye.y, dz = targetW.z - s.eye.z;
    const horiz = Math.hypot(dx, dz);
    if (horiz > 0.08) {
      // Shortest-angle yaw turn
      const desired = Math.atan2(dx, dz);
      const diff = Math.atan2(Math.sin(desired - s.targetYaw), Math.cos(desired - s.targetYaw));
      s.targetYaw += diff;
      s.targetPitch = Math.max(-0.62, Math.min(0.62, Math.atan2(dy, horiz)));
      s.autoPan = false;
    }
  }

  exitRoom360() {
    this.clearRoomIsolation();
    if (!this._room360) return;
    this._unbind360?.();
    this._unbind360 = null;
    this._room360 = null;
    const s = this._room360Saved;
    this._room360Saved = null;
    this.controls.enabled = true;
    if (s) {
      this.camera.fov = s.fov;
      this.camera.updateProjectionMatrix();
      this.setCeilingVisible(s.ceil);
      this.setMode(s.mode, s.level);
      this._glideCamera(s.pos, s.target, false, 580);
    }
    if (this._timeHour != null) this.setTimeOfDay(this._timeHour);
  }

  // Curated cinematic exterior viewpoints for Exterior & Arrival modes.
  flyToViewpoint(kind = "hero", road = [0, 1], instant = false) {
    if (!this.model) return;
    this.highlightLevel(null);
    this.camera.fov = kind === "entrance" ? 38 : 32;
    this.camera.updateProjectionMatrix();
    this.controls.maxPolarAngle = kind === "entrance" ? Math.PI * 0.51 : Math.PI * 0.49;
    this.setMode("exterior", 0);
    const box = new THREE.Box3().setFromObject(this.model);
    const size = box.getSize(new THREE.Vector3());
    const span = this.span || Math.max(size.x, size.z, size.y * 1.5);
    const narrow = Math.max(1, 1 / (this.camera.aspect || 1)) ** 0.85;
    const baseDist = span / (2 * Math.tan((this.camera.fov * Math.PI) / 360)) * 1.25 * narrow;
    const a0 = Math.atan2(-(road?.[1] ?? 1), road?.[0] ?? 0);
    let eye, at;
    if (kind === "entrance") {
      // Dramatic low architectural arrival shot looking up at the main entrance
      const d = Math.max(span * 0.72, baseDist * 0.62);
      eye = new THREE.Vector3(Math.cos(a0 + 0.22) * d, Math.max(1.8, size.y * 0.24), Math.sin(a0 + 0.22) * d);
      at = new THREE.Vector3(0, size.y * 0.34, 0);
    } else if (kind === "garden") {
      // Three-quarter garden/lawn perspective showing footpaths & greenery
      const d = baseDist * 0.88;
      eye = new THREE.Vector3(Math.cos(a0 - 0.85) * d, size.y * 0.55 + d * 0.22, Math.sin(a0 - 0.85) * d);
      at = new THREE.Vector3(0, size.y * 0.28, 0);
    } else if (kind === "rear") {
      const d = baseDist * 0.92;
      eye = new THREE.Vector3(Math.cos(a0 + Math.PI - 0.42) * d, size.y * 0.65 + d * 0.28, Math.sin(a0 + Math.PI - 0.42) * d);
      at = new THREE.Vector3(0, size.y * 0.28, 0);
    } else if (kind === "side") {
      const d = baseDist * 0.90;
      eye = new THREE.Vector3(Math.cos(a0 + Math.PI * 0.52) * d, size.y * 0.50 + d * 0.24, Math.sin(a0 + Math.PI * 0.52) * d);
      at = new THREE.Vector3(0, size.y * 0.30, 0);
    } else if (kind === "aerial") {
      const d = baseDist * 1.08;
      eye = new THREE.Vector3(Math.cos(a0 + 0.62) * d * 0.78, d * 0.92, Math.sin(a0 + 0.62) * d * 0.78);
      at = new THREE.Vector3(0, size.y * 0.14, 0);
    } else {
      // Default hero 3/4 establishing shot
      const d = baseDist * 1.02;
      eye = new THREE.Vector3(Math.cos(a0 + 0.58) * d, d * 0.42, Math.sin(a0 + 0.58) * d);
      at = new THREE.Vector3(0, size.y * 0.30, 0);
    }
    this._glideCamera(eye, at, instant, 820);
  }

  // Continuous scroll-driven architectural walkthrough along a Catmull-Rom spline
  // (street approach -> front door -> living -> dining -> kitchen -> garden -> hero reveal).
  startWalkthroughPath(waypoints = [], { onProgress } = {}) {
    if (!this.model || waypoints.length < 2) return;
    this.stopWalkthroughPath();
    if (this._room360) this.exitRoom360();
    this.highlightLevel(null);
    this.setMode("exterior", 0);
    this.setCeilingVisible(true);
    this.controls.enabled = false;
    this.controls.autoRotate = false;

    const toWorld = ([x, h, py]) => this.model.localToWorld(new THREE.Vector3(x, h, -py));
    const eyePts = waypoints.map((w) => toWorld(w.pos));
    const lookPts = waypoints.map((w) => toWorld(w.look));
    const eyeCurve = new THREE.CatmullRomCurve3(eyePts, false, "centripetal", 0.5);
    const lookCurve = new THREE.CatmullRomCurve3(lookPts, false, "centripetal", 0.5);

    const wState = (this._walk = {
      eyeCurve,
      lookCurve,
      waypoints,
      curT: 0,
      targetT: 0,
      auto: false,
      lastNow: performance.now(),
      parallaxX: 0,
      parallaxY: 0,
      onProgress,
      lastReportedT: -1,
    });

    const dom = this.renderer.domElement;
    let touchY = null;
    const onWheel = (e) => {
      e.preventDefault();
      wState.auto = false;
      const step = Math.sign(e.deltaY) * Math.min(0.028, Math.max(0.008, Math.abs(e.deltaY) * 0.00022));
      wState.targetT = Math.max(0, Math.min(1, wState.targetT + step));
    };
    const onMove = (e) => {
      const r = dom.getBoundingClientRect();
      wState.parallaxX = ((e.clientX - r.left) / Math.max(1, r.width) - 0.5) * 0.14;
      wState.parallaxY = ((e.clientY - r.top) / Math.max(1, r.height) - 0.5) * -0.07;
    };
    const onTouchStart = (e) => { if (e.touches.length === 1) touchY = e.touches[0].clientY; };
    const onTouchMove = (e) => {
      if (e.touches.length !== 1 || touchY === null) return;
      e.preventDefault();
      wState.auto = false;
      const dy = touchY - e.touches[0].clientY;
      touchY = e.touches[0].clientY;
      wState.targetT = Math.max(0, Math.min(1, wState.targetT + dy * 0.0014));
    };
    const onTouchEnd = () => { touchY = null; };
    const onKeyDown = (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "")) return;
      const k = e.key.toLowerCase();
      if (["w", "a", "s", "d", "arrowup", "arrowdown", "arrowleft", "arrowright"].includes(k)) {
        this.physics?.keys.add(k);
        if (!this.physics?.freeWalkActive) {
          wState.auto = false;
          this.physics.freeWalkActive = true;
          this.physics.freeWalkPos = this.camera.position.clone();
          const fwd = new THREE.Vector3();
          this.camera.getWorldDirection(fwd);
          this.physics.freeWalkYaw = Math.atan2(fwd.x, fwd.z);
          this.physics.freeWalkPitch = Math.asin(Math.max(-0.6, Math.min(0.6, fwd.y)));
        }
      }
    };
    const onKeyUp = (e) => { this.physics?.keys.delete(e.key.toLowerCase()); };
    dom.addEventListener("wheel", onWheel, { passive: false });
    dom.addEventListener("pointermove", onMove);
    dom.addEventListener("touchstart", onTouchStart, { passive: true });
    dom.addEventListener("touchmove", onTouchMove, { passive: false });
    dom.addEventListener("touchend", onTouchEnd);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    this._unbindWalk = () => {
      dom.removeEventListener("wheel", onWheel);
      dom.removeEventListener("pointermove", onMove);
      dom.removeEventListener("touchstart", onTouchStart);
      dom.removeEventListener("touchmove", onTouchMove);
      dom.removeEventListener("touchend", onTouchEnd);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      if (this.physics) { this.physics.keys.clear(); this.physics.freeWalkActive = false; }
    };

    // Snap initial pose immediately + ignite warm architectural interior lights & cool-sky portals!
    this._preWalkHour = this._timeHour;
    this.setTimeOfDay(16.45);
    // gary-hometown-3d real-photo sky bounce (cool sky-blue shadow fill so shadows stay clean 1-2 stops)
    this.hemi.color.setHex(0xc4dcf8);
    this.hemi.groundColor.setHex(0x6b5c4d);
    this.hemi.intensity = Math.max(this.hemi.intensity || 0.8, 0.96);
    this.physics?.updateWindowPortals(16.45, true);
    for (const m of this.lamps || []) {
      m.emissive.setHex(0xffdfa8);
      m.emissiveIntensity = 1.65;
    }
    for (const sp of this.lampHalos || []) {
      if (sp.material) sp.material.opacity = 0.24;
    }
    for (const rl of this.roomLights || []) {
      rl.color.setHex(0xffe0b2);
      rl.intensity = 3.2;
      rl.distance = 13.5;
    }
    this.camera.fov = 46;
    this.camera.updateProjectionMatrix();
    this.camera.position.copy(eyeCurve.getPoint(0));
    this.camera.lookAt(lookCurve.getPoint(0));
    if (this.physics) this.physics.aeCurrent = 1.06;
    wState.onProgress?.(0, false);
  }

  setWalkthroughProgress(t, instant = false) {
    if (!this._walk) return;
    if (this.physics) this.physics.freeWalkActive = false;
    const clamped = Math.max(0, Math.min(1, Number(t) || 0));
    this._walk.targetT = clamped;
    if (instant) this._walk.curT = clamped;
  }

  setWalkthroughAuto(on) {
    if (!this._walk) return;
    if (on && this.physics) this.physics.freeWalkActive = false;
    this._walk.auto = !!on;
    this._walk.lastNow = performance.now();
    if (on && this._walk.targetT >= 0.98) {
      this._walk.targetT = 0;
      this._walk.curT = 0;
    }
  }

  setWalkthroughSpeed(mult = 1.0) {
    if (!this._walk) return;
    this._walk.speed = Math.max(0.35, Math.min(2.5, Number(mult) || 1.0));
  }

  stopWalkthroughPath() {
    if (!this._walk) return;
    this._unbindWalk?.();
    this._unbindWalk = null;
    this._walk = null;
    this.controls.enabled = true;
    this.camera.fov = 34;
    this.camera.updateProjectionMatrix();
    if (this.renderer) this.renderer.toneMappingExposure = 1.08;
    if (this._preWalkHour != null) {
      this.setTimeOfDay(this._preWalkHour);
      this._preWalkHour = null;
    } else if (this._timeHour != null) {
      this.setTimeOfDay(this._timeHour);
    }
  }

  _updateDoors(camPos, dt = 0.016) {
    const openActive = !!(this._walk || this._room360 || this.mode === "exterior" || this.mode === "interior");
    const allow360Open = !!(this._room360 && !this._room360.keepDoorsClosed);
    if (this.physics) {
      this._doorSwinging = this.physics.step(dt, camPos, {
        openActive,
        allow360Open,
        isWalk: !!this._walk,
      });
      return;
    }
    this._doorSwinging = false;
  }

  _tick(now) {
    this.raf = requestAnimationFrame(this._tick);
    const ts = now || performance.now();
    const dt = Math.min(0.05, Math.max(0.001, (ts - (this._lastTickMs || ts)) / 1000));
    this._lastTickMs = ts;

    // Subtle organic VFX shimmer on pool water & garden fire bowls
    for (const wm of this.waterMats || []) {
      wm.roughness = 0.08 + Math.sin(ts * 0.0024) * 0.035;
    }
    for (const fm of this.fireMats || []) {
      fm.emissiveIntensity = 1.65 + Math.sin(ts * 0.017) * 0.35 + Math.cos(ts * 0.029) * 0.22;
    }

    if (this._walk) {
      const w = this._walk;
      w.lastNow = ts;
      const curIdx = Math.min(w.waypoints.length - 1, Math.floor(w.curT * (w.waypoints.length - 1) + 0.35));
      const curWp = w.waypoints[curIdx];
      let pos, targetLook;
      if (this.physics?.freeWalkActive && this.physics.freeWalkPos) {
        // Live WASD / Arrow-key capsule physics with solid wall collision & natural walking bob!
        const ks = this.physics.keys;
        const turnSpeed = 1.65;
        if (ks.has("arrowleft")) this.physics.freeWalkYaw += turnSpeed * dt;
        if (ks.has("arrowright")) this.physics.freeWalkYaw -= turnSpeed * dt;
        const yaw = this.physics.freeWalkYaw;
        const fwd = new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw));
        const rightV = new THREE.Vector3(-Math.cos(yaw), 0, Math.sin(yaw));
        const move = new THREE.Vector3();
        if (ks.has("w") || ks.has("arrowup")) move.add(fwd);
        if (ks.has("s") || ks.has("arrowdown")) move.sub(fwd);
        if (ks.has("d")) move.add(rightV);
        if (ks.has("a")) move.sub(rightV);
        const speed = 2.6;
        if (move.lengthSq() > 0.001) {
          move.normalize().multiplyScalar(speed);
          this.physics.freeWalkVel.lerp(move, Math.min(1, dt * 10));
        } else {
          this.physics.freeWalkVel.multiplyScalar(Math.max(0, 1 - dt * 10));
        }
        const nextP = this.physics.freeWalkPos.clone().addScaledVector(this.physics.freeWalkVel, dt);
        this.physics.freeWalkPos.copy(this.physics.resolveCapsule(nextP, 0.30));
        pos = this.physics.freeWalkPos.clone();
        const stepBob = Math.min(1, this.physics.freeWalkVel.length() / 2.2) * Math.sin(ts * 0.011) * 0.018;
        pos.y += stepBob;
        targetLook = pos.clone().add(new THREE.Vector3(
          Math.sin(yaw) * Math.cos(this.physics.freeWalkPitch),
          Math.sin(this.physics.freeWalkPitch) + w.parallaxY * 0.5,
          Math.cos(yaw) * Math.cos(this.physics.freeWalkPitch),
        ));
        this.camera.position.copy(pos);
        this.camera.lookAt(targetLook);
      } else {
        if (w.auto) {
          // Deliberate cinematic pacing: linger during full-room sweeps & wait smoothly as doors open
          const doorSlow = this._doorSwinging ? 0.50 : 1.0;
          const paceMul = (curWp?.sweep ? 0.52 : curWp?.slow ? 0.48 : curWp?.indoor ? 0.70 : 1.0) * (w.speed || 1.0) * doorSlow;
          // Scale base rate by waypoint count so multi-floor narrated tours stay calm (~2.4-3.2s per stop)
          const baseRate = Math.min(0.013, Math.max(0.0055, 0.25 / Math.max(12, w.waypoints.length)));
          w.targetT = Math.min(1, w.targetT + dt * baseRate * paceMul);
          if (w.targetT >= 1) w.auto = false;
        }
        w.curT += (w.targetT - w.curT) * Math.min(1, dt * 4.0);
        const t = Math.max(0, Math.min(1, w.curT));
        pos = w.eyeCurve.getPoint(t);
        const look = w.lookCurve.getPoint(t);
        // Gentle natural human gait cadence (backyard-pov CAMERA)
        pos.y += Math.sin(t * 96.0) * 0.008;
        const dir = look.clone().sub(pos);
        const right = new THREE.Vector3().crossVectors(dir, new THREE.Vector3(0, 1, 0)).normalize();
        targetLook = look.clone()
          .addScaledVector(right, w.parallaxX * dir.length())
          .add(new THREE.Vector3(0, w.parallaxY * dir.length(), 0));
        this.camera.position.copy(pos);
        this.camera.lookAt(targetLook);
        if (Math.abs(t - w.lastReportedT) > 0.002 || (!w.auto && w.lastReportedT < 1 && t > 0.99)) {
          w.lastReportedT = t;
          w.onProgress?.(t, w.auto);
        }
      }

      // Smoothly adjust cinema lens FOV (58° architectural interior lens — zero fish-eye warping!)
      const wantFov = (curWp?.indoor || this.physics?.freeWalkActive) ? 58 : 44;
      if (Math.abs(this.camera.fov - wantFov) > 0.12) {
        this.camera.fov += (wantFov - this.camera.fov) * 0.07;
        this.camera.updateProjectionMatrix();
      }
      // Optical temporal Auto-Exposure adaptation (gary-hometown-3d/post/phone.py AE lag!)
      const wantExp = (curWp?.indoor || this.physics?.freeWalkActive) ? 1.02 : 1.09;
      this.physics?.stepAutoExposure(dt, wantExp);
      // Subtle warm eye-level bounce fill (real ceiling lights + cove strips + cool-sky window portals!)
      if (curWp?.indoor || this.physics?.freeWalkActive) {
        this.roomLight.color.setHex(0xffe1b5);
        this.roomLight.position.set(pos.x, pos.y + 0.55, pos.z);
        this.roomLight.intensity = 1.25;
        this.roomLight.distance = 10.5;
      } else {
        this.roomLight.intensity = 0;
      }
    } else if (this._room360) {
      const s = this._room360;
      if (s.autoPan && !s.dragging) s.targetYaw += 0.0011;
      s.yaw += (s.targetYaw - s.yaw) * 0.14;
      s.pitch += (s.targetPitch - s.pitch) * 0.14;
      const look = new THREE.Vector3(
        s.eye.x + Math.sin(s.yaw) * Math.cos(s.pitch),
        s.eye.y + Math.sin(s.pitch),
        s.eye.z + Math.cos(s.yaw) * Math.cos(s.pitch),
      );
      this.camera.position.copy(s.eye);
      this.camera.lookAt(look);
      if (s.onAzimuth) {
        const deg = (((s.yaw * 180) / Math.PI) % 360 + 360) % 360;
        s.onAzimuth(Math.round(deg));
      }
    } else {
      this.controls.update();
    }
    this._updateDoors(this.camera.position, dt);
    this.renderer.render(this.scene, this.orthoKind ? this.ortho : this.camera);
    this._pinsTick(ts);
    this._datumTick();
    for (const cb of this._frameCbs) cb(ts);
  }

  // Raycast directly onto any building level to map a 3D click -> plan (x, y, level)
  roomAtPoint(clientX, clientY) {
    if (!this.model) return null;
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(
      ((clientX - rect.left) / rect.width) * 2 - 1,
      -((clientY - rect.top) / rect.height) * 2 + 1,
    );
    const rc = (this._ray ||= new THREE.Raycaster());
    rc.setFromCamera(ndc, this.orthoKind ? this.ortho : this.camera);
    const targets = [];
    this.model.traverse((o) => {
      if (o.isMesh && o.visible && /^level_\d+__/.test(o.name) && !/__ceilings__/.test(o.name)) {
        targets.push(o);
      }
    });
    const plane = this._dollhousePlane || null;
    const hits = rc.intersectObjects(targets, false);
    for (const h of hits) {
      if (plane && plane.distanceToPoint(h.point) < -0.02) continue;
      let vis = true;
      for (let p = h.object; p; p = p.parent) if (!p.visible) { vis = false; break; }
      if (!vis) continue;
      const m = /^level_(\d+)__/.exec(h.object.name);
      if (!m) continue;
      const local = this.model.worldToLocal(h.point.clone());
      return { x: local.x, y: -local.z, level: +m[1], point: h.point };
    }
    return null;
  }

  _clearCutawayStencilCaps() {
    if (this._cutCapGroup) {
      this.scene.remove(this._cutCapGroup);
      this._cutCapGroup.traverse((o) => {
        if (o.userData?._capOwnGeo) o.geometry?.dispose?.();
        if (o.material) {
          for (const m of [].concat(o.material)) m.dispose?.();
        }
      });
      this._cutCapGroup = null;
      this._cutCapPlaneMesh = null;
    }
    this._dollhousePlane = null;
  }

  _buildCutawayStencilCaps(plane, box) {
    this._clearCutawayStencilCaps();
    if (!this.model || !plane) return;
    this._dollhousePlane = plane;
    const group = new THREE.Group();
    group.name = "_cutaway_stencil_caps";

    const backMat = new THREE.MeshBasicMaterial({
      colorWrite: false,
      depthWrite: false,
      depthTest: false,
      side: THREE.BackSide,
      clippingPlanes: [plane],
      stencilWrite: true,
      stencilRef: 0,
      stencilFunc: THREE.AlwaysStencilFunc,
      stencilFail: THREE.IncrementWrapStencilOp,
      stencilZFail: THREE.IncrementWrapStencilOp,
      stencilZPass: THREE.IncrementWrapStencilOp,
    });
    const frontMat = new THREE.MeshBasicMaterial({
      colorWrite: false,
      depthWrite: false,
      depthTest: false,
      side: THREE.FrontSide,
      clippingPlanes: [plane],
      stencilWrite: true,
      stencilRef: 0,
      stencilFunc: THREE.AlwaysStencilFunc,
      stencilFail: THREE.DecrementWrapStencilOp,
      stencilZFail: THREE.DecrementWrapStencilOp,
      stencilZPass: THREE.DecrementWrapStencilOp,
    });

    this.model.updateMatrixWorld(true);
    this.model.traverse((o) => {
      if (!o.isMesh || !o.visible || !o.geometry) return;
      // Only watertight architectural solids (walls, slabs, plinths, floors, columns) get poché caps
      if (!/^level_\d+__(plaster|ex_|wall|slab|plinth|column|floor|stair|brick|stone|concrete|terrazzo)/.test(o.name)) return;
      if (/__furniture__|__lights__|__glass__|__window__|__ceilings__|__door|__facade__|__rail/.test(o.name)) return;
      const mBack = new THREE.Mesh(o.geometry, backMat);
      mBack.matrixAutoUpdate = false;
      mBack.matrix.copy(o.matrixWorld);
      mBack.renderOrder = 2;
      const mFront = new THREE.Mesh(o.geometry, frontMat);
      mFront.matrixAutoUpdate = false;
      mFront.matrix.copy(o.matrixWorld);
      mFront.renderOrder = 2;
      group.add(mBack, mFront);
    });

    const sz = box.getSize(new THREE.Vector3());
    const span = Math.max(sz.x, sz.y, sz.z) * 2.2;
    const capGeo = new THREE.PlaneGeometry(span, span);
    const capMat = new THREE.MeshStandardMaterial({
      color: 0x26221e,
      roughness: 0.90,
      metalness: 0.04,
      side: THREE.DoubleSide,
      stencilWrite: true,
      stencilRef: 0,
      stencilFunc: THREE.NotEqualStencilFunc,
      stencilFail: THREE.ZeroStencilOp,
      stencilZFail: THREE.ZeroStencilOp,
      stencilZPass: THREE.ZeroStencilOp,
    });
    const capMesh = new THREE.Mesh(capGeo, capMat);
    capMesh.userData._capOwnGeo = true;
    capMesh.renderOrder = 6;
    capMesh.onAfterRender = (renderer) => { renderer.clearStencil(); };
    group.add(capMesh);

    this._cutCapGroup = group;
    this._cutCapPlaneMesh = capMesh;
    this._cutCapBackMat = backMat;
    this._cutCapFrontMat = frontMat;
    this.scene.add(group);
    this._updateCutawayCapTransform(plane, box);
  }

  _updateCutawayCapTransform(plane, box) {
    if (!this._cutCapPlaneMesh || !plane) return;
    this._dollhousePlane = plane;
    if (this._cutCapBackMat) this._cutCapBackMat.clippingPlanes = [plane];
    if (this._cutCapFrontMat) this._cutCapFrontMat.clippingPlanes = [plane];
    const c = box.getCenter(new THREE.Vector3());
    const proj = plane.projectPoint(c, new THREE.Vector3());
    this._cutCapPlaneMesh.position.copy(proj);
    const target = proj.clone().add(plane.normal);
    this._cutCapPlaneMesh.lookAt(target);
  }

  // ── Architectural Section Cutaway ("Dollhouse") View ─────────────────
  // Slices away one exterior wall + hides the roof so ALL floors stack
  // visibly in a single elevated 3/4 isometric cutaway, while leaving the
  // surrounding site, paving, trees, and compound walls completely intact.
  _houseBox() {
    const box = new THREE.Box3();
    if (!this.model) return box;
    this.model.traverse((o) => {
      if (o.isMesh && /^level_\d+__/.test(o.name)) box.expandByObject(o);
    });
    return box;
  }

  _applyBuildingClip(plane, hideRoof = true) {
    if (!this.model) return;
    const top = this._topLevel();
    const planes = plane ? [plane] : [];
    this.renderer.localClippingEnabled = Boolean(plane || this._sectionCut);
    const roof = this.model.getObjectByName("roof");
    if (roof) roof.visible = plane ? !hideRoof : (this.mode !== "interior");
    this.model.traverse((o) => {
      if (!o.isMesh) return;
      const isBldg = /^level_\d+__/.test(o.name) || /^roof/.test(o.name) || o.parent?.name === "roof";
      if (!isBldg) return;
      if (plane) {
        // Hide ONLY the top-level ceiling so the top floor opens cleanly to the sky
        // while lower-floor ceilings / slabs remain solid and stacked!
        if (/__ceilings__/.test(o.name)) {
          const m = /^level_(\d+)__/.exec(o.name);
          o.visible = m ? (+m[1] < top || !hideRoof) : !hideRoof;
        }
        if (/__lights__/.test(o.name)) o.visible = true;
      }
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      for (const mat of mats) {
        if (!mat) continue;
        if (plane) {
          if (mat.userData._origSide === undefined) mat.userData._origSide = mat.side;
          mat.side = THREE.DoubleSide;
          mat.clippingPlanes = planes;
          mat.clipShadows = true;
        } else {
          if (mat.userData._origSide !== undefined) mat.side = mat.userData._origSide;
          mat.clippingPlanes = [];
          mat.clipShadows = false;
        }
        mat.needsUpdate = true;
      }
    });
  }

  enterDollhouseCutaway(side = "auto", depthFrac = 0.09, hideRoof = true, instant = false) {
    if (!this.model) return null;
    this._dollhouse = true;
    this.mode = "dollhouse";
    this.highlightLevel(null);
    // Show every floor stacked vertically
    this.model.traverse((o) => {
      if (/^level_\d+$/.test(o.name)) o.visible = true;
    });
    const box = this._houseBox();
    if (box.isEmpty()) return null;
    const size = box.getSize(new THREE.Vector3());
    const resolvedSide = side === "auto"
      ? (size.z >= size.x ? "right" : "front")
      : side;
    const res = this.updateDollhouseCutaway(resolvedSide, depthFrac, hideRoof, true, instant);
    // Warm multi-floor interior glow across Ground & Upper rooms!
    if (this._roomAnchors?.length && this.roomLights?.length) {
      this.roomLights.forEach((pl, i) => {
        const a = this._roomAnchors[i % this._roomAnchors.length];
        if (!a) { pl.intensity = 0; return; }
        const fy = this._floorBase(a.level);
        const wp = this.model.localToWorld(new THREE.Vector3(a.x, fy + 2.35, -a.y));
        pl.position.copy(wp);
        pl.color.setHex(0xffcf88);
        pl.intensity = 2.8;
      });
    }
    return res;
  }

  updateDollhouseCutaway(side = "right", depthFrac = 0.09, hideRoof = true, moveCamera = false, instant = false) {
    if (!this.model) return null;
    const box = this._houseBox();
    if (box.isEmpty()) return null;
    const size = box.getSize(new THREE.Vector3());
    const centre = box.getCenter(new THREE.Vector3());
    const f = Math.max(0.02, Math.min(0.75, Number(depthFrac) || 0.09));

    let plane;
    let cutMeters = 0;
    let camDir;
    if (side === "right") {
      // Slice from +X inward (keep x <= pos)
      const pos = box.max.x - size.x * f;
      cutMeters = size.x * f;
      plane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), pos);
      camDir = new THREE.Vector3(0.84, 0.52, 0.42).normalize();
    } else if (side === "left") {
      // Slice from -X inward (keep x >= pos)
      const pos = box.min.x + size.x * f;
      cutMeters = size.x * f;
      plane = new THREE.Plane(new THREE.Vector3(1, 0, 0), -pos);
      camDir = new THREE.Vector3(-0.84, 0.52, -0.42).normalize();
    } else if (side === "back") {
      // Slice from -Z inward (keep z >= pos)
      const pos = box.min.z + size.z * f;
      cutMeters = size.z * f;
      plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), -pos);
      camDir = new THREE.Vector3(-0.42, 0.52, -0.84).normalize();
    } else {
      // "front": Slice from +Z inward (keep z <= pos)
      const pos = box.max.z - size.z * f;
      cutMeters = size.z * f;
      plane = new THREE.Plane(new THREE.Vector3(0, 0, -1), pos);
      camDir = new THREE.Vector3(0.42, 0.52, 0.84).normalize();
    }

    this._applyBuildingClip(plane, hideRoof);
    if (!this._cutCapGroup) this._buildCutawayStencilCaps(plane, box);
    else this._updateCutawayCapTransform(plane, box);
    this._dollhouseState = { side, depthFrac: f, hideRoof: !!hideRoof, cutMeters };

    if (moveCamera) {
      // Telephoto architectural cutaway lens (27° FOV) framed generously around all floors
      this.camera.fov = 27;
      this.camera.updateProjectionMatrix();
      this.controls.minDistance = 4.0;
      this.controls.maxDistance = Math.max(this.span || 24, 14) * 3.8;
      this.controls.maxPolarAngle = Math.PI * 0.485;
      // Tighten sun shadow frustum around the house box for crisp grounded shadows
      const sc = this.sun.shadow.camera;
      const hSpan = Math.max(size.x, size.z, size.y) * 0.95;
      sc.left = -hSpan; sc.right = hSpan; sc.top = hSpan; sc.bottom = -hSpan;
      sc.updateProjectionMatrix();
      const diag = Math.hypot(size.x, size.y * 1.4, size.z);
      const fov = (this.camera.fov * Math.PI) / 180;
      const dist = (diag / (2 * Math.tan(fov / 2))) / Math.min(1, this.camera.aspect || 1) * 1.24;
      const at = new THREE.Vector3(centre.x, box.min.y + size.y * 0.42, centre.z);
      const eye = at.clone().addScaledVector(camDir, dist);
      this._glideCamera(eye, at, instant, 720);
    }
    return this._dollhouseState;
  }

  exitDollhouseCutaway() {
    if (!this._dollhouse) return;
    this._dollhouse = false;
    this._dollhouseState = null;
    this._clearCutawayStencilCaps();
    this._applyBuildingClip(null, false);
    if (this.span && this.sun?.shadow?.camera) {
      const sc = this.sun.shadow.camera;
      sc.left = -this.span; sc.right = this.span; sc.top = this.span; sc.bottom = -this.span;
      sc.updateProjectionMatrix();
    }
    this.camera.fov = 38;
    this.camera.updateProjectionMatrix();
  }

  // ── Snaptrude-style Pro CAD Tools: Season Sun, Section Cut, 3D Tape Measure, Snapshot
  setSunSeason(season) {
    this._sunSeason = season || "equinox";
    this.setTimeOfDay(this._timeHour ?? 15.0);
  }

  setSectionCut(axis, frac = 0.5, flip = false) {
    if (!axis || !this.model) {
      this._sectionCut = null;
      if (!this.orthoKind) this.renderer.clippingPlanes = [];
      return null;
    }
    const box = new THREE.Box3().setFromObject(this.model);
    if (box.isEmpty()) return null;
    const pad = 0.15;
    const min = box.min[axis] - pad;
    const max = box.max[axis] + pad;
    const f = Math.max(0.02, Math.min(0.98, Number(frac) || 0.5));
    const pos = min + (max - min) * f;
    const sign = flip ? 1 : -1;
    const n = new THREE.Vector3(
      axis === "x" ? sign : 0,
      axis === "y" ? sign : 0,
      axis === "z" ? sign : 0,
    );
    const constant = flip ? -pos : pos;
    this.renderer.localClippingEnabled = true;
    this.renderer.clippingPlanes = [new THREE.Plane(n, constant)];
    this._sectionCut = { axis, frac: f, flip: !!flip, pos, min, max };
    return this._sectionCut;
  }

  clearMeasure() {
    if (this._measureGroup) {
      this.scene.remove(this._measureGroup);
      this._measureGroup.traverse((o) => {
        o.geometry?.dispose?.();
        o.material?.dispose?.();
      });
      this._measureGroup = null;
    }
    this._measurePts = [];
    this._measureCb?.({ count: 0, distM: 0, distFt: 0, dx: 0, dy: 0, dz: 0 });
  }

  setMeasureMode(on, onUpdate) {
    this._measureCb = onUpdate || null;
    if (this._unbindMeasure) {
      this._unbindMeasure();
      this._unbindMeasure = null;
    }
    this._measureOn = !!on;
    const dom = this.renderer?.domElement;
    if (!on || !dom) {
      if (dom) dom.style.cursor = "";
      if (!on) this.clearMeasure();
      return;
    }
    dom.style.cursor = "crosshair";
    this._measurePts = this._measurePts || [];
    let downX = 0, downY = 0;
    const onDown = (e) => { downX = e.clientX; downY = e.clientY; };
    const onUp = (e) => {
      if (!this._measureOn || !this.model) return;
      if (Math.hypot(e.clientX - downX, e.clientY - downY) > 5) return; // ignore orbit drags
      const rect = dom.getBoundingClientRect();
      const ndc = new THREE.Vector2(
        ((e.clientX - rect.left) / rect.width) * 2 - 1,
        -((e.clientY - rect.top) / rect.height) * 2 + 1,
      );
      const rc = new THREE.Raycaster();
      rc.setFromCamera(ndc, this.orthoKind ? this.ortho : this.camera);
      const targets = [this.model];
      if (this.ground) targets.push(this.ground);
      const hits = rc.intersectObjects(targets, true).filter((h) => h.object.visible);
      if (!hits.length) return;
      const pt = hits[0].point.clone();
      if (this._measurePts.length >= 2) this.clearMeasure();
      this._measurePts.push(pt);
      this._rebuildMeasureVisuals();
    };
    dom.addEventListener("pointerdown", onDown);
    dom.addEventListener("pointerup", onUp);
    this._unbindMeasure = () => {
      dom.removeEventListener("pointerdown", onDown);
      dom.removeEventListener("pointerup", onUp);
      dom.style.cursor = "";
    };
  }

  _rebuildMeasureVisuals() {
    if (this._measureGroup) {
      this.scene.remove(this._measureGroup);
      this._measureGroup.traverse((o) => {
        o.geometry?.dispose?.();
        o.material?.dispose?.();
      });
    }
    const g = new THREE.Group();
    g.name = "_measure_overlay";
    const dotGeo = new THREE.SphereGeometry(0.11, 14, 14);
    const dotMat = new THREE.MeshBasicMaterial({ color: 0xf5c56b, depthTest: false });
    for (const p of this._measurePts) {
      const m = new THREE.Mesh(dotGeo, dotMat);
      m.position.copy(p);
      m.renderOrder = 999;
      g.add(m);
    }
    let info = { count: this._measurePts.length, distM: 0, distFt: 0, dx: 0, dy: 0, dz: 0 };
    if (this._measurePts.length === 2) {
      const [a, b] = this._measurePts;
      const lineGeo = new THREE.BufferGeometry().setFromPoints([a, b]);
      const lineMat = new THREE.LineBasicMaterial({ color: 0xf5c56b, depthTest: false });
      const line = new THREE.Line(lineGeo, lineMat);
      line.renderOrder = 998;
      g.add(line);
      const distM = a.distanceTo(b);
      info = {
        count: 2,
        distM,
        distFt: distM * 3.28084,
        dx: Math.abs(b.x - a.x),
        dy: Math.abs(b.y - a.y),
        dz: Math.abs(b.z - a.z),
      };
    }
    this._measureGroup = g;
    this.scene.add(g);
    this._measureCb?.(info);
  }

  snapshotPng() {
    this.renderer.render(this.scene, this.orthoKind ? this.ortho : this.camera);
    try { return this.renderer.domElement.toDataURL("image/png"); } catch { return ""; }
  }

  dispose() {
    this.physics?.dispose();
    this._clearCutawayStencilCaps();
    this._clearExteriorNightLights();
    this._unbindWalk?.();
    this._unbind360?.();
    this._unbindMeasure?.();
    this.clearMeasure();
    this._frameCbs.clear();
    this.clearVastu();
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
