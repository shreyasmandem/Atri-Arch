/* ═══════════════════════════════════════════════════════════════════════
   Interior Studio: whole-house & room-by-room interactive 3D interior
   designer — matching the Exterior Designer's lookbook, colour board,
   architectural specification sheet, 3D surface picker, furniture layout
   editor, live BOQ & natural-language Ask AI.
   ═══════════════════════════════════════════════════════════════════════ */

import { icon } from "./icons.js?v=i2";
import { swatch as texSwatch } from "./materials.js?v=m7";
import { roomThumb } from "./thumbs.js?v=p6";
import { Viewer3D } from "./viewer3d.js?v=p17";

const el = (t, c, x) => {
  const n = document.createElement(t);
  if (c) n.className = c;
  if (x != null) n.textContent = x;
  return n;
};

const inr = (n) => (n >= 1e7 ? `₹${(n / 1e7).toFixed(2)}\u00A0Cr`
  : n >= 1e5 ? `₹${(n / 1e5).toFixed(2)}\u00A0L`
  : `₹${Math.round(n || 0).toLocaleString("en-IN")}`);

const BOOKMARK = "M6 3.5h12v17l-6-4.2-6 4.2z";
const pathIcon = (d, cls) => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add(cls);
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", d);
  svg.append(p);
  return svg;
};

const KELVIN_NUM = { "2700k": 2700, "3000k": 3000, "4000k": 4000, "5000k": 5000 };

const SURFACES = [
  ["wall", "Walls"],
  ["accent", "Feature / accent wall"],
  ["ceiling_colour", "Ceiling"],
  ["joinery", "Cabinetry & woodwork"],
  ["upholstery", "Sofas & upholstery"],
  ["metal", "Metal & hardware"],
  ["curtain_colour", "Curtains & drapery"],
  ["rug_colour", "Area rug"],
  ["counter", "Countertop & vanity"],
  ["linen", "Bedding & linen"],
];

/**
 * Mount the full Interior Designer inside `pane`.
 * Returns `{ dispose() }` so switching studio views frees WebGL cleanly.
 */
export async function mountInteriorStudio(pane, { api, planId, plan, palette, onToast, onRevChange, initialScope = null }) {
  pane.innerHTML = "";
  let disposed = false;

  // Persistent UI state per plan (kept across tab switches on window.__inState)
  const store = (window.__inState ||= {});
  const ui = (store[planId] ||= {
    scope: null,           // "house" or room_id (defaults to Living Room on first open)
    tab: "designs",        // "designs" | "finishes" | "furniture" | "chat"
    finSub: "colours",     // "colours" | "materials" inside Finishes tab
    family: "",            // theme style filter
    dense: false,
    shortOnly: false,
    colourOpen: "wall",
    specOpen: null,
    camMode: "inside",     // "inside" (default eye-level!) | "dollhouse" | "floor" | "house"
    insideCorner: null,    // null = auto-pick most open corner; 0..3 when user cycles corners
    autoPan: false,        // gentle 360° room pan in Inside mode
    lightMood: "daylight", // "daylight" | "golden" | "evening" | "night"
    ceilingOn: true,
    pageMin: false,
    selUid: null,          // selected furniture item uid
    catGroup: "",          // furniture catalogue category filter
    catQuery: "",          // furniture search query
    chat: [],
    chatDraft: "",
    chatBusy: false,
    undoStack: [],         // snapshots of previous studio states for instant Undo
  });

  // ── Outer two-column shell (exact parallel to Exterior's .exw) ───────
  const wrap = el("div", "inw");
  const panelHost = el("div", "pal ex ex--page in-page");
  const side = el("aside", "inw__side");
  side.setAttribute("aria-label", "Interactive 3D interior walkthrough");

  const stage = el("div", "inw__stage");
  const cap = el("p", "model-cap", "Loading your interior studio…");
  stage.append(cap);

  // Single-row sleek floating toolbar over top of 3D stage
  const topBar = el("div", "inw__toolbar");
  const roomNavGroup = el("div", "inw__pillgrp");
  roomNavGroup.setAttribute("role", "group");
  roomNavGroup.setAttribute("aria-label", "Room navigation");
  const rightBar = el("div", "inw__tb-right");
  const camGroup = el("div", "inw__pillgrp");
  camGroup.setAttribute("role", "group");
  camGroup.setAttribute("aria-label", "Camera view");
  const lightGroup = el("div", "inw__pillgrp");
  lightGroup.setAttribute("role", "group");
  lightGroup.setAttribute("aria-label", "Lighting mood");
  const extraGroup = el("div", "inw__pillgrp");
  rightBar.append(camGroup, lightGroup, extraGroup);
  topBar.append(roomNavGroup, rightBar);

  // Live cost & actions footer below the 3D stage (never overlaps the 3D room!)
  const footer = el("div", "inw__foot");

  side.append(stage, footer);
  wrap.append(panelHost, side);
  pane.append(wrap);

  // Fetch initial studio snapshot
  let studio = null;
  try {
    const r = await fetch(`${api}/plans/${planId}/interiors`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    studio = await r.json();
  } catch (err) {
    cap.textContent = `Could not load Interior Studio (${err.message}).`;
    return { dispose() {} };
  }
  if (disposed) return { dispose() {} };

  // Respect requested room scope (e.g. from 3D Showcase 360° Room Modal) or default to Living Room
  if (initialScope && (initialScope === "house" || studio.rooms.some((r) => r.room_id === initialScope))) {
    ui.scope = initialScope;
    ui.camMode = initialScope === "house" ? "floor" : "dollhouse";
  } else if (!ui.scope || (ui.scope !== "house" && !studio.rooms.some((r) => r.room_id === ui.scope))) {
    const living = studio.rooms.find((r) => r.type === "living") || studio.rooms[0];
    ui.scope = living ? living.room_id : "house";
  }

  const activeRoom = () => (ui.scope === "house" ? null : studio.rooms.find((r) => r.room_id === ui.scope) || null);
  const activeSpec = () => activeRoom()?.spec || studio.global_spec;
  const roomBox = (rm) => rm && ({ x0: rm.bbox.min_x, x1: rm.bbox.max_x, y0: rm.bbox.min_y, y1: rm.bbox.max_y });

  // Effortless auto-zoom helper: whenever the user opens a room, surface accordion,
  // flooring/ceiling/lighting section, or furniture piece, glide straight into that
  // room and aim the camera right at what they are customising!
  const PART_KEY_FOR_FIELD = {
    wall: "int_wall",
    accent: "int_accent",
    ceiling_colour: "int_ceiling",
    ceiling: "int_ceiling",
    cove: "int_light",
    lighting: "int_light",
    light_mood: "int_light",
    fixture: "int_light",
    floor: "int_floor",
    wall_treatment: "int_accent",
    joinery: "int_joinery",
    upholstery: "int_uph",
    metal: "int_metal",
    curtains: "int_curtain",
    curtain_colour: "int_curtain",
    rug_style: "int_rug",
    rug_colour: "int_rug",
    wall_art: "int_art",
    counter: "int_counter",
    linen: "int_linen",
  };

  const focusAndZoom = (targetKind = "room", itemPos = null) => {
    let rm = activeRoom();
    let switched = false;
    if (!rm) {
      rm = studio.rooms.find((r) => r.type === "living") || studio.rooms[0];
      if (!rm) return;
      ui.scope = rm.room_id;
      switched = true;
    }
    const isCeiling = /^(ceiling|cove|lighting|light_mood|fixture|ceiling_colour)/.test(targetKind);
    ui.camMode = "inside";
    if (isCeiling && !ui.ceilingOn) ui.ceilingOn = true;
    if (viewer?.model) {
      viewer.focusRoomSurface(roomBox(rm), targetKind, rm.level, itemPos);
      const spec = rm.spec || studio.global_spec;
      const kelvin = KELVIN_NUM[spec?.lighting] || 3000;
      const mood = isCeiling && (!ui.lightMood || ui.lightMood === "daylight") ? "evening" : (ui.lightMood || spec?.light_mood || "daylight");
      viewer.setLightMood(mood, kelvin);
      const rIdx = studio.rooms.findIndex((r) => r.room_id === rm.room_id);
      const pKey = PART_KEY_FOR_FIELD[targetKind];
      if (pKey && rIdx >= 0) viewer.highlight(`${pKey}_r${rIdx}`);
    }
    if (switched) { draw(); drawFooter(); }
    else {
      const qBtns = panelHost.querySelectorAll(".in-qview__btn");
      qBtns.forEach((b, idx) => b.setAttribute("aria-pressed", String(idx === 0)));
    }
    drawToolbar();
  };

  const modelUrl = ({ themeOverride = null } = {}) => {
    const q = new URLSearchParams();
    q.set("interior_mode", "true");
    if (palette?.id) q.set("palette", palette.id);
    if (palette?.text) q.set("colours", palette.text);
    if (palette?.design) q.set("design", palette.design);
    if (themeOverride) {
      q.set("interior_theme", themeOverride);
      q.set("ground", "false");
    } else {
      q.set("irev", `${studio.rev}-${studio.hash}`);
    }
    return `${api}/plans/${planId}/model.glb?${q}`;
  };

  // Mount Three.js Viewer3D
  let viewer = null;
  let liveLoads = 0;
  let picker = null;
  const roadDir = { N: [0, 1], NE: [0.7, 0.7], E: [1, 0], SE: [0.7, -0.7], S: [0, -1], SW: [-0.7, -0.7], W: [-1, 0], NW: [-0.7, 0.7] }[
    (plan?.site?.road_directions || ["N"])[0]
  ];

  const applyCamera = (instant = false) => {
    if (!viewer?.model) return;
    const rm = activeRoom();
    const spec = activeSpec();
    const kelvin = KELVIN_NUM[spec?.lighting] || 3000;
    const mood = ui.lightMood || spec?.light_mood || "daylight";

    if (ui.camMode === "house") {
      viewer.ceilingVisible = true;
      viewer.setMode("exterior", 0);
      viewer.setLightMood(mood, kelvin);
      return;
    }
    if (ui.camMode === "floor" || !rm) {
      const lv = rm ? rm.level : 0;
      viewer.setCeilingVisible(ui.ceilingOn);
      viewer.focusFloor(lv, instant);
      viewer.setLightMood(mood, kelvin);
      return;
    }
    if (ui.camMode === "inside") {
      viewer.setCeilingVisible(true);
      const avoid = (rm.items || []).filter((it) => (it.h || 0) >= 1.05 || /plant|wardrobe|tall|fridge|refrigerator/.test(it.item_id || ""));
      const hero = (rm.items || []).find((it) => /counter_run|sofa|king_bed|queen_bed|single_bed|dining_table|vanity|mandap|altar/.test(it.item_id || "")) || null;
      viewer.focusRoomEyeLevel(roomBox(rm), rm.level, instant, ui.insideCorner, avoid, hero);
      viewer.setLightMood(mood, kelvin);
      return;
    }
    // Dollhouse view of active room
    viewer.setCeilingVisible(ui.ceilingOn);
    viewer.focusRoom(roomBox(rm), rm.level, instant);
    viewer.setLightMood(mood, kelvin);
  };

  const rebuildModel = async (keepCam = true) => {
    if (!viewer || disposed) return;
    liveLoads++;
    panelHost.classList.add("is-live");
    try {
      await viewer.load(modelUrl(), { keepView: keepCam, front: roadDir });
      if (disposed) return;
      if (!keepCam) {
        applyCamera(true);
      } else {
        // Re-apply ceiling visibility & lighting mood on the fresh model
        const spec = activeSpec();
        const kelvin = KELVIN_NUM[spec?.lighting] || 3000;
        viewer.setCeilingVisible(ui.camMode === "inside" ? true : ui.ceilingOn);
        viewer.setLightMood(ui.lightMood || spec?.light_mood || "daylight", kelvin);
      }
      picker?.refresh();
    } catch (err) {
      onToast?.(`Could not rebuild 3D interior (${err.message}).`);
    } finally {
      if (--liveLoads === 0) panelHost.classList.remove("is-live");
    }
  };

  // ── Apply mutation to backend + push undo snapshot + instant live 3D update ──
  const COLOR_ONLY_KEYS = new Set(["wall", "accent", "ceiling_colour", "joinery", "upholstery", "metal", "curtain_colour", "rug_colour", "counter", "linen"]);
  const applyPatch = async (patch, { recordUndo = true, keepCam = true, silent = false } = {}) => {
    const prevSnapshot = recordUndo ? captureUndoState() : null;
    const finKeys = patch.finishes ? Object.keys(patch.finishes) : [];
    const isColorOnly = finKeys.length > 0
      && finKeys.every((k) => COLOR_ONLY_KEYS.has(k))
      && Object.keys(patch).every((k) => k === "scope" || k === "finishes");
    // Instant 0-ms live colour preview right on the 3D meshes before the backend responds!
    let livePainted = false;
    if (isColorOnly && viewer?.updateStudioColor) {
      const targetScope = patch.scope || ui.scope;
      const rmIdx = targetScope === "house" ? -1 : studio.rooms.findIndex((r) => r.room_id === targetScope);
      const rTag = rmIdx >= 0 ? `r${rmIdx}` : null;
      for (const k of finKeys) {
        if (viewer.updateStudioColor(rTag, k, patch.finishes[k])) livePainted = true;
      }
    }
    try {
      const r = await fetch(`${api}/plans/${planId}/interiors/apply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scope: ui.scope, ...patch }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const res = await r.json();
      if (disposed) return;
      if (prevSnapshot && res.changed?.length) {
        ui.undoStack.push(prevSnapshot);
        if (ui.undoStack.length > 20) ui.undoStack.shift();
      }
      studio = res.studio;
      if (patch.finishes?.light_mood) ui.lightMood = patch.finishes.light_mood;
      onRevChange?.(`${studio.rev}-${studio.hash}`);
      if (!silent && res.notes?.length) onToast?.(res.notes[0]);
      draw();
      drawFooter();
      drawToolbar();
      // Skip full 880 KB GLB reload for pure colour tweaks — zero flicker!
      if (!livePainted) await rebuildModel(keepCam);
      return res;
    } catch (err) {
      onToast?.(`Could not update interior (${err.message}).`);
      return null;
    }
  };

  const captureUndoState = () => {
    const rm = activeRoom();
    return {
      scope: ui.scope,
      theme_id: studio.active_theme.id,
      global_spec: { ...studio.global_spec },
      room_spec: rm ? { ...rm.spec } : null,
      room_items: rm ? rm.items.map((x) => ({ ...x })) : null,
    };
  };

  const performUndo = async () => {
    const prev = ui.undoStack.pop();
    if (!prev) return;
    if (prev.scope === "house") {
      await applyPatch({ scope: "house", theme_id: prev.theme_id, finishes: prev.global_spec }, { recordUndo: false });
    } else {
      await applyPatch({ scope: prev.scope, finishes: prev.room_spec, items: prev.room_items }, { recordUndo: false });
    }
    onToast?.("Undid last interior change.");
  };

  // ── 3D Surface Picker (hover highlights + click opens inline paint/finish popover) ──
  const partMeta = (rawKey) => {
    if (!rawKey) return null;
    // Keys built by arch3d look like `int_wall_r0`, `int_accent_r2`, `int_floor_r0`, etc.
    const m = /^(int_[a-z_]+?)(?:_r(\d+))?$/.exec(rawKey);
    if (!m) return null;
    const baseKey = m[1];
    const rIdx = m[2] != null ? +m[2] : null;
    const info = studio.grammar.parts.find((p) => p.key === baseKey);
    if (!info) return null;
    const room = rIdx != null ? studio.rooms[rIdx] || null : null;
    return { ...info, rawKey, baseKey, room };
  };

  const setupPicker = () => {
    if (!viewer || picker) return;
    const host = viewer.host;
    const canvas = viewer.renderer.domElement;
    const tip = el("div", "exw-tip"); tip.hidden = true; tip.setAttribute("role", "status");
    const editor = el("div", "exw-edit in-edit"); editor.hidden = true;
    const tags = el("div", "exw-tags"); tags.hidden = true; tags.setAttribute("aria-hidden", "true");
    const list = el("div", "exw-list"); list.hidden = true;
    const hint = el("p", "exw-hint", "Hover any wall, floor or piece to inspect · click to recolour or change finish");
    host.append(tags, tip, editor, list, hint);

    let editing = null, down = null, raf = 0;
    const light = (k) => viewer.highlight(k || editing);

    const syncPopoverBounds = () => {
      const tb = stage.querySelector(".inw__toolbar");
      const topPx = tb ? Math.ceil(tb.offsetTop + tb.offsetHeight + 8) : 132;
      const maxH = Math.max(160, stage.clientHeight - topPx - 56);
      list.style.top = `${topPx}px`;
      list.style.maxHeight = `${maxH}px`;
      editor.style.top = `${topPx}px`;
      editor.style.maxHeight = `${maxH}px`;
    };

    const openEditor = (rawKey) => {
      const info = partMeta(rawKey);
      if (!info) return;
      editing = rawKey;
      light(rawKey);
      syncPopoverBounds();
      // If user clicked a surface inside a specific room, target that room!
      const targetScope = info.room ? info.room.room_id : ui.scope;
      const spec = (info.room ? studio.rooms.find((r) => r.room_id === info.room.room_id)?.spec : null) || activeSpec();

      editor.hidden = false;
      editor.innerHTML = "";
      const head = el("div", "exw-edit__head");
      const name = el("div");
      name.append(
        el("b", null, info.label),
        el("span", null, info.room ? `${info.room.label} · ${info.group}` : info.group),
      );
      const x = el("button", "exw-edit__x"); x.type = "button"; x.setAttribute("aria-label", "Close"); x.append(icon("close"));
      x.addEventListener("click", closeEditor);
      head.append(name, x);
      editor.append(head);

      // If floor clicked -> show Flooring Material picker!
      if (info.baseKey === "int_floor") {
        const curFl = studio.grammar.floors.find((f) => f.id === spec.floor);
        const now = el("div", "exw-edit__now");
        const sw = el("i"); sw.style.background = curFl?.hex || "#d8d3ca";
        now.append(sw, el("span", null, curFl ? `${curFl.name} (${inr(curFl.rate_m2)}/m²)` : spec.floor));
        const grid = el("div", "in-edit__chips");
        for (const f of studio.grammar.floors) {
          const b = el("button", "in-edit__chip"); b.type = "button";
          b.setAttribute("aria-pressed", String(f.id === spec.floor));
          const c = texSwatch(f.tex || "tile_grid", f.hex, 22); c.className = "in-edit__sw";
          b.append(c, el("span", null, f.name));
          b.addEventListener("click", () => applyPatch({ scope: targetScope, finishes: { floor: f.id } }));
          grid.append(b);
        }
        editor.append(now, grid);
        return;
      }

      // Colour swatches for this interior part
      const field = info.field;
      const curHex = spec[field] || "#cccccc";
      const now = el("div", "exw-edit__now");
      const sw = el("i"); sw.style.background = curHex;
      const named = (studio.grammar.paints[field] || []).find((p) => p.hex.toLowerCase() === String(curHex).toLowerCase());
      now.append(sw, el("span", null, named ? named.name : curHex));

      const grid = el("div", "exw-edit__grid");
      grid.setAttribute("role", "listbox");
      for (const c of studio.grammar.paints[field] || studio.grammar.paints.wall) {
        const b = el("button", "exw-sw"); b.type = "button";
        b.style.background = c.hex;
        b.title = c.name;
        b.setAttribute("role", "option");
        b.setAttribute("aria-label", c.name);
        b.setAttribute("aria-selected", String(c.hex.toLowerCase() === String(curHex).toLowerCase()));
        b.addEventListener("click", () => applyPatch({ scope: targetScope, finishes: { [field]: c.hex } }));
        grid.append(b);
      }
      editor.append(now, grid);

      // Extra material toggle right inside popover for Accent Wall / Curtains / Ceiling!
      if (info.baseKey === "int_accent") {
        const sub = el("div", "in-edit__chips");
        for (const wt of studio.grammar.wall_treatments) {
          const b = el("button", "in-edit__chip", wt.name); b.type = "button";
          b.setAttribute("aria-pressed", String(wt.id === spec.wall_treatment));
          b.addEventListener("click", () => applyPatch({ scope: targetScope, finishes: { wall_treatment: wt.id } }));
          sub.append(b);
        }
        editor.append(sub);
      } else if (info.baseKey === "int_curtain") {
        const sub = el("div", "in-edit__chips");
        for (const ct of studio.grammar.curtains) {
          const b = el("button", "in-edit__chip", ct.name); b.type = "button";
          b.setAttribute("aria-pressed", String(ct.id === spec.curtains));
          b.addEventListener("click", () => applyPatch({ scope: targetScope, finishes: { curtains: ct.id } }));
          sub.append(b);
        }
        editor.append(sub);
      } else if (info.baseKey === "int_ceiling") {
        const sub = el("div", "in-edit__chips");
        for (const cl of studio.grammar.ceilings) {
          const b = el("button", "in-edit__chip", cl.name); b.type = "button";
          b.setAttribute("aria-pressed", String(cl.id === spec.ceiling));
          b.addEventListener("click", () => applyPatch({ scope: targetScope, finishes: { ceiling: cl.id } }));
          sub.append(b);
        }
        editor.append(sub);
      }

      const foot = el("div", "exw-edit__foot");
      const any = el("label", "exw-edit__any");
      const inp = el("input"); inp.type = "color"; inp.value = /^#[0-9a-f]{6}$/i.test(curHex) ? curHex : "#cccccc";
      inp.addEventListener("change", () => applyPatch({ scope: targetScope, finishes: { [field]: inp.value } }));
      any.append(inp, el("span", null, "Any colour"));
      foot.append(any);
      editor.append(foot);
    };

    const closeEditor = () => { editing = null; editor.hidden = true; light(null); };

    const placeTags = () => {
      if (tags.hidden || !viewer.model) return;
      const r = host.getBoundingClientRect(), placed = [];
      for (const t of tags.children) {
        const p = t._at.clone().project(viewer.camera);
        const w = t.offsetWidth || 96, h = 24;
        let x = (p.x + 1) / 2 * r.width, y = (1 - p.y) / 2 * r.height;
        const off = p.z > 1 || x < 8 || y < 86 || x > r.width - 8 || y > r.height - 28;
        // Clamp horizontally inside the stage so outer labels never clip past the right/left border!
        x = Math.max(w / 2 + 12, Math.min(r.width - w / 2 - 12, x));
        y = Math.max(92, Math.min(r.height - 32, y));
        const clash = off || placed.some(([a, b, aw]) => Math.abs(a - x) < (w + aw) / 2 + 8 && Math.abs(b - y) < h + 4);
        t.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -50%)`;
        t.hidden = clash;
        if (!clash) placed.push([x, y, w]);
      }
    };

    const buildTags = () => {
      tags.innerHTML = "";
      if (tags.hidden || !viewer.model) return;
      const rm = activeRoom();
      const rmIdx = rm ? studio.rooms.findIndex((r) => r.room_id === rm.room_id) : -1;
      const best = new Map();
      viewer.model.traverse((o) => {
        if (!o.isMesh || !o.visible) return;
        const rawKey = o.name.split("__").pop();
        const info = partMeta(rawKey);
        if (!info) return;
        if (rmIdx >= 0 && info.room && info.room.room_id !== rm.room_id) return;
        const box = new viewer.THREE.Box3().setFromObject(o);
        const size = box.getSize(new viewer.THREE.Vector3()).length();
        if (!best.has(info.baseKey) || best.get(info.baseKey).size < size) {
          best.set(info.baseKey, { rawKey, info, size, at: box.getCenter(new viewer.THREE.Vector3()) });
        }
      });
      for (const { rawKey, info, at } of [...best.values()].sort((a, b) => b.size - a.size)) {
        const t = el("button", "exw-tag", info.label); t.type = "button"; t._at = at; t.tabIndex = -1;
        t.addEventListener("click", () => openEditor(rawKey));
        t.addEventListener("pointerenter", () => light(rawKey));
        t.addEventListener("pointerleave", () => light(null));
        tags.append(t);
      }
      requestAnimationFrame(placeTags);
    };

    const buildList = () => {
      list.innerHTML = "";
      const rm = activeRoom();
      const rmIdx = rm ? studio.rooms.findIndex((r) => r.room_id === rm.room_id) : 0;
      const spec = activeSpec();
      const byGroup = new Map();
      for (const p of studio.grammar.parts) {
        if (p.key === "int_tile_bath" && !rm?.is_wet) continue;
        if (p.key === "int_tile_kitchen" && rm?.type !== "kitchen") continue;
        (byGroup.get(p.group) || byGroup.set(p.group, []).get(p.group)).push(p);
      }
      for (const [g, ps] of byGroup) {
        list.append(el("span", "exw-list__g", g));
        for (const p of ps) {
          const rawKey = rmIdx >= 0 ? `${p.key}_r${rmIdx}` : p.key;
          const row = el("button", "exw-list__row"); row.type = "button";
          const sw = el("i");
          const fl = p.key === "int_floor" ? studio.grammar.floors.find((f) => f.id === spec.floor) : null;
          sw.style.background = fl ? fl.hex : (spec[p.field] || "#cccccc");
          row.append(sw, el("span", null, p.label));
          row.addEventListener("pointerenter", () => light(rawKey));
          row.addEventListener("pointerleave", () => light(null));
          row.addEventListener("click", () => openEditor(rawKey));
          list.append(row);
        }
      }
    };

    viewer.controls.addEventListener("change", () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(placeTags); });
    canvas.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
    canvas.addEventListener("pointermove", (e) => {
      if (e.buttons) { tip.hidden = true; return; }
      const hit = viewer.partAt(e.clientX, e.clientY);
      const info = hit && partMeta(hit.key);
      canvas.style.cursor = info ? "pointer" : "";
      if (!info) { tip.hidden = true; light(null); return; }
      const r = host.getBoundingClientRect();
      tip.hidden = false;
      tip.textContent = `${info.label}${info.room ? ` (${info.room.label})` : ""} · click to edit`;
      tip.style.left = `${Math.min(e.clientX - r.left + 14, r.width - 230)}px`;
      tip.style.top = `${e.clientY - r.top + 16}px`;
      light(hit.key);
    });
    canvas.addEventListener("pointerleave", () => { tip.hidden = true; light(null); });
    canvas.addEventListener("click", (e) => {
      if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
      const hit = viewer.partAt(e.clientX, e.clientY);
      const meta = hit && partMeta(hit.key);
      if (meta) {
        // Clicking any room in Whole House / Floor mode zooms straight into that room!
        if (meta.room && ui.scope !== meta.room.room_id) {
          ui.scope = meta.room.room_id;
          ui.camMode = "inside";
          draw(); drawFooter(); drawToolbar();
          viewer.focusRoomSurface(roomBox(meta.room), meta.field || "room", meta.room.level);
        }
        openEditor(hit.key);
      } else {
        closeEditor();
      }
    });

    picker = {
      toggleLabels(btn) {
        tags.hidden = !tags.hidden;
        btn.setAttribute("aria-pressed", String(!tags.hidden));
        btn.textContent = tags.hidden ? "Label parts" : "Hide labels";
        buildTags();
      },
      toggleList(btn) {
        list.hidden = !list.hidden;
        btn.setAttribute("aria-expanded", String(!list.hidden));
        if (!list.hidden) { syncPopoverBounds(); buildList(); }
      },
      refresh() {
        viewer._lit = undefined;
        light(null);
        if (editing) openEditor(editing);
        if (!tags.hidden) buildTags();
        if (!list.hidden) { syncPopoverBounds(); buildList(); }
      },
    };
  };

  // ── Single-Row Floating 3D Toolbar (Room Stepper + Camera + Lighting + Tools) ──
  const drawToolbar = () => {
    const rm = activeRoom();
    roomNavGroup.innerHTML = "";
    const stepRoom = (dir) => {
      if (!studio.rooms.length) return;
      const idx = rm ? studio.rooms.findIndex((r) => r.room_id === rm.room_id) : -1;
      const nxt = studio.rooms[(idx + dir + studio.rooms.length) % studio.rooms.length];
      if (!nxt) return;
      ui.scope = nxt.room_id;
      ui.selUid = null;
      ui.insideCorner = null;
      ui.autoPan = false;
      viewer?.setInsideAutoPan?.(false);
      draw(); drawFooter(); drawToolbar();
      applyCamera(false);
    };
    const prevBtn = el("button", "inw__pill", "‹"); prevBtn.type = "button";
    prevBtn.title = "Previous room"; prevBtn.addEventListener("click", () => stepRoom(-1));
    const chip = el("span", "inw__roomchip");
    chip.append(
      document.createTextNode(rm ? rm.label : "Whole house"),
      el("small", null, rm ? `${rm.area_m2.toFixed(0)} m²` : `${studio.rooms.length} rooms`),
    );
    const nextBtn = el("button", "inw__pill", "›"); nextBtn.type = "button";
    nextBtn.title = "Next room"; nextBtn.addEventListener("click", () => stepRoom(1));
    roomNavGroup.append(prevBtn, chip, nextBtn);

    camGroup.innerHTML = "";
    for (const [k, label, disabled] of [
      ["inside", "Inside", !rm],
      ["dollhouse", "Cutaway", !rm],
      ["floor", "Floor", false],
    ]) {
      const b = el("button", "inw__pill", label); b.type = "button";
      b.disabled = disabled;
      b.setAttribute("aria-pressed", String(ui.camMode === k));
      b.addEventListener("click", () => {
        ui.camMode = k;
        if (k === "inside") ui.ceilingOn = true;
        drawToolbar();
        applyCamera(false);
      });
      camGroup.append(b);
    }
    if (ui.camMode === "inside" && rm) {
      const rotBtn = el("button", "inw__pill", "Corner ↻");
      rotBtn.type = "button";
      rotBtn.title = "Step to the next corner inside this room";
      rotBtn.addEventListener("click", () => {
        ui.insideCorner = ((ui.insideCorner ?? 0) + 1) % 4;
        ui.autoPan = false;
        viewer?.setInsideAutoPan?.(false);
        drawToolbar();
        applyCamera(false);
      });
      const panBtn = el("button", "inw__pill", ui.autoPan ? "Stop" : "360°");
      panBtn.type = "button";
      panBtn.setAttribute("aria-pressed", String(!!ui.autoPan));
      panBtn.title = "Gently pan around the room";
      panBtn.addEventListener("click", () => {
        ui.autoPan = !ui.autoPan;
        viewer?.setInsideAutoPan?.(ui.autoPan);
        drawToolbar();
      });
      camGroup.append(rotBtn, panBtn);
    }

    lightGroup.innerHTML = "";
    for (const [k, label] of [["daylight", "Day"], ["golden", "Golden"], ["evening", "Eve"]]) {
      const b = el("button", "inw__pill", label); b.type = "button";
      b.setAttribute("aria-pressed", String(ui.lightMood === k));
      b.addEventListener("click", () => {
        ui.lightMood = k;
        drawToolbar();
        const kelvin = KELVIN_NUM[activeSpec()?.lighting] || 3000;
        viewer?.setLightMood(k, kelvin);
      });
      lightGroup.append(b);
    }

    extraGroup.innerHTML = "";
    const ceilBtn = el("button", "inw__pill", ui.ceilingOn ? "Ceiling" : "No ceiling");
    ceilBtn.type = "button";
    ceilBtn.setAttribute("aria-pressed", String(ui.ceilingOn));
    ceilBtn.title = "Show or hide false ceiling";
    ceilBtn.addEventListener("click", () => {
      ui.ceilingOn = !ui.ceilingOn;
      drawToolbar();
      viewer?.setCeilingVisible(ui.ceilingOn);
    });
    const partsBtn = el("button", "inw__pill", "Parts");
    partsBtn.type = "button";
    partsBtn.setAttribute("aria-expanded", "false");
    partsBtn.addEventListener("click", () => picker?.toggleList(partsBtn));
    extraGroup.append(ceilBtn, partsBtn);
  };

  // ── BOQ Schedule Modal ───────────────────────────────────────────────
  const openBoqDialog = () => {
    const dlg = el("dialog", "lb-cmp in-boq");
    dlg.setAttribute("aria-label", "Interior specification & cost schedule");
    const top = el("div", "lb-cmp__top");
    top.append(el("h3", "lb-cmp__title", `Interior Schedule & BOQ — ${inr(studio.totals.total_cost)}`));
    const acts = el("div", "in-boq__acts");
    const exp = el("a", "ghost-btn dl-btn");
    exp.href = `${api}/plans/${planId}/interiors/export`;
    exp.download = "";
    exp.append(icon("download"), document.createTextNode("Export JSON"));
    const x = el("button", "ghost-btn", "Close"); x.type = "button";
    x.addEventListener("click", () => dlg.close());
    acts.append(exp, x);
    top.append(acts);
    dlg.append(top);

    const body = el("div", "in-boq__body");
    // Summary cards
    const sums = el("div", "in-boq__sums");
    for (const [k, v] of [
      ["Whole-house interior", inr(studio.totals.total_cost)],
      ["Architectural finishes", inr(studio.totals.finishes_cost)],
      ["Furniture & millwork", inr(studio.totals.furniture_cost)],
      ["Rooms designed", String(studio.rooms.length)],
    ]) {
      const box = el("div", "in-boq__stat");
      box.append(el("span", null, k), el("b", null, v));
      sums.append(box);
    }
    body.append(sums);

    // Category summary
    const catTbl = el("table", "led");
    catTbl.innerHTML = "<thead><tr><th>Category</th><th class='n'>Estimate (INR)</th></tr></thead>";
    const ctb = el("tbody");
    for (const c of studio.totals.by_category || []) {
      const tr = el("tr");
      tr.append(el("td", null, c.category), el("td", "n", inr(c.amount)));
      ctb.append(tr);
    }
    catTbl.append(ctb);
    body.append(el("h4", "sp-group__t", "Whole-house summary by trade"), catTbl);

    // Room-by-room table
    const rmTbl = el("table", "led");
    rmTbl.innerHTML = "<thead><tr><th>Room</th><th>Theme & Finishes</th><th class='n'>Pieces</th><th class='n'>Finishes</th><th class='n'>Furniture</th><th class='n'>Total</th></tr></thead>";
    const rtb = el("tbody");
    for (const r of studio.rooms) {
      const fl = studio.grammar.floors.find((f) => f.id === r.spec.floor)?.name || r.spec.floor;
      const wt = studio.grammar.wall_treatments.find((w) => w.id === r.spec.wall_treatment)?.name || r.spec.wall_treatment;
      const tr = el("tr");
      tr.append(
        el("td", null, `${r.label} (${r.level_name})`),
        el("td", null, `${r.spec.theme_name} · ${fl} · ${wt}`),
        el("td", "n", String(r.items.length)),
        el("td", "n", inr(r.boq.finishes_cost)),
        el("td", "n", inr(r.boq.furniture_cost)),
        el("td", "n", inr(r.boq.total_cost)),
      );
      rtb.append(tr);
    }
    rmTbl.append(rtb);
    body.append(el("h4", "sp-group__t", "Room-by-room schedule"), rmTbl);

    dlg.append(body);
    dlg.addEventListener("close", () => dlg.remove());
    document.body.append(dlg);
    dlg.showModal();
  };

  // ── Right Footer (Live Room + Whole-House Cost & Exports) ────────────
  const drawFooter = () => {
    footer.innerHTML = "";
    const rm = activeRoom();
    const spec = activeSpec();
    const left = el("div", "inw__summary");
    if (rm) {
      left.append(
        el("b", null, `${rm.label} · ${inr(rm.boq.total_cost)}`),
        el("span", null, `${rm.area_m2.toFixed(1)} m² · ${rm.items.length} pieces (${inr(rm.boq.furniture_cost)}) + finishes (${inr(rm.boq.finishes_cost)}) · Whole house ${inr(studio.totals.total_cost)}`),
      );
    } else {
      left.append(
        el("b", null, `Whole House Interior · ${inr(studio.totals.total_cost)}`),
        el("span", null, `${studio.rooms.length} rooms · Finishes ${inr(studio.totals.finishes_cost)} + Furniture ${inr(studio.totals.furniture_cost)} · ${spec.theme_name}`),
      );
    }
    const right = el("div", "inw__actions");
    const boqBtn = el("button", "ghost-btn", "BOQ & Schedule");
    boqBtn.type = "button";
    boqBtn.addEventListener("click", openBoqDialog);

    const dlGlb = el("a", "ghost-btn dl-btn");
    dlGlb.href = modelUrl();
    dlGlb.download = `${planId}_interior.glb`;
    dlGlb.append(icon("download"), document.createTextNode("GLB"));
    dlGlb.title = "Download 3D model with your custom interior design";

    const dlSpec = el("a", "ghost-btn dl-btn");
    dlSpec.href = `${api}/plans/${planId}/interiors/export`;
    dlSpec.download = "";
    dlSpec.append(icon("download"), document.createTextNode("Spec"));
    dlSpec.title = "Download full interior specification & BOQ as JSON";

    right.append(boqBtn, dlGlb, dlSpec);
    footer.append(left, right);
  };

  // ── Shared Material Board widget (real procedural texture swatches!) ─
  const themeBoard = (th, size = 40) => {
    const fl = studio.grammar.floors.find((f) => f.id === th.floor) || studio.grammar.floors[0];
    const wt = studio.grammar.wall_treatments.find((w) => w.id === th.wall_treatment) || studio.grammar.wall_treatments[0];
    const rows = [
      ["Floor", fl.tex || "tile_grid", fl.hex, fl.name],
      ["Feature", wt.tex || "plaster", th.accent, wt.name],
      ["Wood", "timber", th.joinery, "Joinery"],
      ["Fabric", "fabric", th.upholstery, "Upholstery"],
    ];
    const ul = el("ul", "lb-board");
    ul.setAttribute("aria-label", `${th.name} materials`);
    for (const [where, kind, hex, name] of rows) {
      const li = el("li", "lb-board__chip");
      const c = texSwatch(kind, hex || "#cccccc", size); c.setAttribute("aria-hidden", "true");
      const capEl = el("span", "lb-board__name", name);
      capEl.append(el("small", null, where.toLowerCase()));
      li.append(c, capEl);
      li.title = `${where}: ${name}`;
      ul.append(li);
    }
    return ul;
  };

  // ── IntersectionObserver for lazy 3D room thumbnails ─────────────────
  const thumbIo = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) {
        thumbIo.unobserve(e.target);
        e.target._load?.();
      }
    }
  }, { rootMargin: "420px" });

  // ── Compare Shortlist Modal ──────────────────────────────────────────
  const openCompare = () => {
    const list = studio.themes.filter((t) => studio.shortlist.includes(t.id)).slice(0, 4);
    if (list.length < 2) return;
    const dlg = el("dialog", "lb-cmp");
    dlg.setAttribute("aria-label", "Compare shortlisted interior themes");
    const top = el("div", "lb-cmp__top");
    top.append(el("h3", "lb-cmp__title", "Your interior shortlist, side by side"));
    const x = el("button", "ghost-btn", "Close"); x.type = "button";
    x.addEventListener("click", () => dlg.close());
    top.append(x);
    dlg.append(top);

    const grid = el("div", "lb-cmp__grid");
    grid.style.setProperty("--n", String(list.length));
    const refRm = activeRoom() || studio.rooms.find((r) => r.type === "living") || studio.rooms[0];
    const lookup = (arr, id) => arr.find((z) => z.id === id)?.name || id;
    const ROWS = [
      ["Flooring", (t) => lookup(studio.grammar.floors, t.floor)],
      ["Feature wall", (t) => lookup(studio.grammar.wall_treatments, t.wall_treatment)],
      ["Ceiling", (t) => lookup(studio.grammar.ceilings, t.ceiling)],
      ["Lighting", (t) => `${t.lighting.toUpperCase()} · ${lookup(studio.grammar.fixtures, t.fixture)}`],
      ["Curtains", (t) => lookup(studio.grammar.curtains, t.curtains)],
      ["Area rug", (t) => lookup(studio.grammar.rug_styles, t.rug_style)],
      ["Wall art", (t) => lookup(studio.grammar.wall_arts, t.wall_art)],
    ];
    for (const t of list) {
      const col = el("section", "lb-cmp__col");
      const ph = el("div", "lb-cmp__photo is-loading");
      const im = el("img"); im.alt = t.name;
      im.addEventListener("load", () => ph.classList.remove("is-loading"));
      ph.append(im);
      roomThumb(modelUrl({ themeOverride: t.id }), roomBox(refRm), refRm?.level || 0).then((src) => { if (src) im.src = src; });
      col.append(ph, el("h4", "lb-card__name", t.name), themeBoard(t, 36));
      const dl = el("dl", "lb-cmp__facts");
      for (const [k, fn] of ROWS) dl.append(el("dt", null, k), el("dd", null, fn(t)));
      col.append(dl);
      const isOn = activeSpec().theme_id === t.id;
      const use = el("button", "btn lb-cmp__use", isOn ? "Active now" : `Apply to ${activeRoom()?.label || "whole house"}`);
      use.type = "button";
      use.disabled = isOn;
      use.addEventListener("click", () => { dlg.close(); applyPatch({ theme_id: t.id }); });
      col.append(use);
      grid.append(col);
    }
    dlg.append(grid);
    dlg.addEventListener("close", () => dlg.remove());
    document.body.append(dlg);
    dlg.showModal();
  };

  // ── TAB 1: DESIGNS (Lookbook Gallery) ────────────────────────────────
  const renderDesignsTab = (panel) => {
    const rm = activeRoom();
    const spec = activeSpec();
    const refRm = rm || studio.rooms.find((r) => r.type === "living") || studio.rooms[0];

    // Style family filter strip
    const famBox = el("div", "ex-group");
    famBox.append(el("span", "pal__rk", "Style"));
    const famRow = el("div", "ex-chips ex-chips--scroll");
    for (const f of studio.grammar.families) {
      const b = el("button", "ex-chip", f.name); b.type = "button";
      b.setAttribute("aria-pressed", String(ui.family === f.id));
      b.addEventListener("click", () => { ui.family = f.id; draw(); });
      famRow.append(b);
    }
    famBox.append(famRow);
    panel.append(famBox);

    // Shortlist / Compare / Density toolbar
    const bar = el("div", "lb-bar");
    const shortBtn = el("button", "lb-tool", `Shortlist ${studio.shortlist.length}`);
    shortBtn.type = "button";
    shortBtn.prepend(pathIcon(BOOKMARK, "lb-tool__icon"));
    shortBtn.setAttribute("aria-pressed", String(ui.shortOnly));
    shortBtn.disabled = !studio.shortlist.length && !ui.shortOnly;
    shortBtn.addEventListener("click", () => { ui.shortOnly = !ui.shortOnly; draw(); });

    const cmpBtn = el("button", "lb-tool", "Compare");
    cmpBtn.type = "button";
    cmpBtn.disabled = studio.shortlist.length < 2;
    cmpBtn.addEventListener("click", openCompare);

    const viewGrp = el("div", "lb-view");
    for (const [dval, label] of [[false, "Large"], [true, "Compact"]]) {
      const b = el("button", null, label); b.type = "button";
      b.setAttribute("aria-pressed", String(ui.dense === dval));
      b.addEventListener("click", () => { ui.dense = dval; draw(); });
      viewGrp.append(b);
    }
    bar.append(shortBtn, cmpBtn, viewGrp);
    panel.append(bar);

    const shown = studio.themes.filter((t) => (
      (!ui.family || t.family === ui.family)
      && (!ui.shortOnly || studio.shortlist.includes(t.id))
    ));
    const targetName = rm ? rm.label : "the whole house";
    panel.append(el("p", "lb-count", `${shown.length} interior themes · click any card to apply to ${targetName}`));

    if (!shown.length) {
      const emp = el("div", "lb-empty");
      emp.append(el("p", null, "No themes match this filter. Clear the filter or bookmark themes to shortlist them."));
      panel.append(emp);
      return;
    }

    const grid = el("div", `lb-grid${ui.dense ? " lb-grid--dense" : ""}`);
    const leadOne = !ui.dense && !ui.family && !ui.shortOnly;

    shown.forEach((th, i) => {
      const on = spec.theme_id === th.id;
      const isSaved = studio.shortlist.includes(th.id);
      const isLead = leadOne && i === 0;
      const card = el("article", `lb-card${isLead ? " lb-card--lead" : ""}${on ? " is-on" : ""}`);

      const photo = el("button", "lb-card__photo is-loading");
      photo.type = "button";
      photo.setAttribute("aria-pressed", String(on));
      photo.setAttribute("aria-label", on ? `${th.name}, active` : `Apply ${th.name} to ${targetName}`);
      // Instant rich warm gradient backdrop matching the theme's palette while the 3D photo develops
      photo.style.background = `linear-gradient(135deg, ${th.wall} 0%, ${th.accent} 58%, ${th.joinery} 100%)`;
      const img = el("img"); img.alt = ""; img.decoding = "async";
      img.addEventListener("load", () => photo.classList.remove("is-loading"));
      photo.append(img);
      if (on) photo.append(el("span", "lb-card__on", rm ? `On ${rm.label}` : "On your house"));
      else if (isLead) photo.append(el("span", "lb-card__on lb-card__on--pick", "Recommended for this house"));
      photo._load = () => roomThumb(modelUrl({ themeOverride: th.id }), roomBox(refRm), refRm?.level || 0, isLead ? "wide" : "card")
        .then((src) => { if (src) img.src = src; else photo.classList.remove("is-loading"); });
      if (i < 4) {
        // Eagerly kick off the first 4 visible cards so cards below #1 never stay blank!
        setTimeout(() => { if (!disposed && !img.src) photo._load(); }, 180 + i * 240);
      } else {
        thumbIo.observe(photo);
      }
      photo.addEventListener("click", () => applyPatch({ theme_id: th.id }));

      const body = el("div", "lb-card__body");
      const head = el("div", "lb-card__head");
      const nm = el("h4", "lb-card__name", th.name);
      const keep = el("button", "lb-card__keep"); keep.type = "button";
      keep.setAttribute("aria-pressed", String(isSaved));
      keep.setAttribute("aria-label", isSaved ? `Remove ${th.name} from shortlist` : `Shortlist ${th.name}`);
      keep.append(pathIcon(BOOKMARK, "lb-card__keepicon"));
      keep.addEventListener("click", () => applyPatch({ toggle_shortlist: th.id }, { recordUndo: false, silent: true }));
      head.append(nm, keep);

      body.append(head, el("p", "lb-card__spec", th.story), themeBoard(th, isLead ? 48 : 38));

      // Quick colourway chips right on each theme card
      const ways = el("div", "lb-ways");
      ways.setAttribute("role", "group");
      ways.setAttribute("aria-label", `${th.name} colourways`);
      for (const cw of studio.grammar.colourways.slice(0, 6)) {
        const b = el("button", "lb-ways__chip"); b.type = "button";
        b.title = cw.name;
        b.setAttribute("aria-label", `${th.name} in ${cw.name}`);
        b.style.background = `linear-gradient(90deg, ${cw.wall} 0 46%, ${cw.accent} 46% 74%, ${cw.joinery} 74%)`;
        b.addEventListener("click", () => applyPatch({ theme_id: th.id, colourway_id: cw.id }));
        ways.append(b);
      }
      body.append(ways);
      card.append(photo, body);
      grid.append(card);
    });
    panel.append(grid);
  };

  // ── TAB 2: COLOURS & MATERIALS ───────────────────────────────────────
  const renderColoursTab = (panel) => {
    const spec = activeSpec();
    const rm = activeRoom();
    panel.append(el("p", "lb-count",
      `Coordinated interior palettes for ${rm ? rm.label : "the whole house"}. Pick a palette, then fine-tune any surface below — or click any wall or piece directly in 3D.`));

    // Curated colourways grid
    const cwGrid = el("div", "in-cw-grid");
    for (const cw of studio.grammar.colourways) {
      const b = el("button", "in-cw"); b.type = "button";
      const strip = el("span", "in-cw__strip");
      for (const hex of [cw.wall, cw.accent, cw.joinery, cw.upholstery, cw.metal]) {
        const i = el("i"); i.style.background = hex; strip.append(i);
      }
      const active = spec.wall?.toLowerCase() === cw.wall.toLowerCase() && spec.accent?.toLowerCase() === cw.accent.toLowerCase();
      b.setAttribute("aria-pressed", String(active));
      b.append(strip, el("span", "in-cw__name", cw.name));
      b.addEventListener("click", () => applyPatch({ colourway_id: cw.id }));
      cwGrid.append(b);
    }
    panel.append(cwGrid);

    // Every interior surface accordion
    const fine = el("section", "sp-group cs-surfaces");
    fine.append(el("h4", "sp-group__t", "Every surface, one by one"));
    for (const [field, title] of SURFACES) {
      const curHex = spec[field] || "#cccccc";
      const paints = studio.grammar.paints[field] || [];
      const named = paints.find((p) => p.hex.toLowerCase() === String(curHex).toLowerCase());
      const open = ui.colourOpen === field;

      const row = el("div", `sp-row${open ? " is-open" : ""}`);
      const head = el("button", "sp-row__head"); head.type = "button";
      head.id = `incs-${field}`;
      head.setAttribute("aria-expanded", String(open));
      const cur = el("span", "sp-row__now");
      const chip = el("i", "sp-pic cs-chip"); chip.style.background = curHex;
      cur.append(chip, el("span", null, named ? named.name : curHex));
      head.append(el("span", "sp-row__name", title), cur, el("span", "sp-row__chev"));
      head.addEventListener("click", () => {
        const opening = !open;
        ui.colourOpen = opening ? field : null;
        draw();
        if (opening) focusAndZoom(field);
        else viewer?.highlight(null);
      });
      row.append(head);

      if (open) {
        const opts = el("div", "sp-opts cs-paints");
        opts.setAttribute("role", "radiogroup");
        for (const p of paints) {
          const b = el("button", "cs-paint"); b.type = "button";
          b.setAttribute("role", "radio");
          b.setAttribute("aria-checked", String(p.hex.toLowerCase() === String(curHex).toLowerCase()));
          const sw = el("i", "cs-paint__sw"); sw.style.background = p.hex;
          b.append(sw, el("span", "cs-paint__name", p.name));
          b.addEventListener("click", () => applyPatch({ finishes: { [field]: p.hex } }));
          opts.append(b);
        }
        const anyB = el("label", "cs-paint cs-paint--any");
        const inp = el("input"); inp.type = "color";
        inp.value = /^#[0-9a-f]{6}$/i.test(curHex) ? curHex : "#cccccc";
        inp.setAttribute("aria-label", `Custom ${title.toLowerCase()} colour`);
        inp.addEventListener("change", () => applyPatch({ finishes: { [field]: inp.value } }));
        anyB.append(inp, el("span", "cs-paint__name", "Any colour"));
        opts.append(anyB);
        row.append(opts);
      }
      fine.append(row);
    }
    panel.append(fine);
  };

  // ── TAB 3: CUSTOMISE (Architectural Finishes, Lighting & Decor) ──────
  const renderCustomiseTab = (panel) => {
    const spec = activeSpec();
    const rm = activeRoom();
    const G = studio.grammar;

    const groups = [
      ["Flooring & Walls", [
        {
          key: "floor", title: "Flooring material", visual: true,
          options: G.floors.map((f) => ({ id: f.id, name: f.name, sub: `${inr(f.rate_m2)}/m²`, tex: f.tex, hex: f.hex })),
        },
        {
          key: "wall_treatment", title: "Feature wall treatment", visual: true,
          options: G.wall_treatments.map((w) => ({ id: w.id, name: w.name, sub: `${inr(w.rate_m2)}/m²`, tex: w.tex, hex: spec.accent })),
        },
      ]],
      ["Ceiling & Lighting", [
        {
          key: "ceiling", title: "False ceiling profile",
          options: G.ceilings.map((c) => ({ id: c.id, name: c.name, sub: c.desc })),
        },
        {
          key: "cove", title: "Perimeter cove LED glow", bool: true,
          options: [{ id: true, name: "Warm cove glow on", sub: "Indirect perimeter lighting" },
                    { id: false, name: "Cove glow off", sub: "Clean unlit soffit" }],
        },
        {
          key: "lighting", title: "Colour temperature", dot: true,
          options: G.lightings.map((l) => ({ id: l.id, name: l.name, sub: l.desc, hex: l.hex })),
        },
        {
          key: "light_mood", title: "Scene lighting mood",
          options: G.light_moods.map((m) => ({ id: m.id, name: m.name, sub: m.desc })),
        },
        {
          key: "fixture", title: "Statement light fixture",
          options: G.fixtures.map((f) => ({ id: f.id, name: f.name, sub: `${inr(f.cost)} · ${f.desc}` })),
        },
      ]],
      ["Windows & Soft Styling", [
        {
          key: "curtains", title: "Window treatment",
          options: G.curtains.map((c) => ({ id: c.id, name: c.name, sub: c.desc })),
        },
        {
          key: "rug_style", title: "Area rug",
          options: G.rug_styles.map((r) => ({ id: r.id, name: r.name, sub: r.cost ? `${inr(r.cost)} · ${r.desc}` : r.desc })),
        },
        {
          key: "wall_art", title: "Wall art",
          options: G.wall_arts.map((a) => ({ id: a.id, name: a.name, sub: a.cost ? `${inr(a.cost)} · ${a.desc}` : a.desc })),
        },
        {
          key: "greenery", title: "Indoor plants & greenery",
          options: G.greenery_levels.map((g) => ({ id: g.id, name: g.name, sub: g.desc })),
        },
      ]],
    ];

    const sheet = el("div", "sp");
    for (const [grpTitle, rows] of groups) {
      const grp = el("section", "sp-group");
      grp.append(el("h4", "sp-group__t", grpTitle));
      for (const cfg of rows) {
        const val = spec[cfg.key];
        const curOpt = cfg.options.find((o) => o.id === val) || cfg.options[0];
        // Open Flooring, Feature Wall & Lighting by default so changing finishes is 1-click!
        const defaultOpen = cfg.key === "floor" || cfg.key === "wall_treatment" || cfg.key === "ceiling";
        const open = ui.specOpen === cfg.key || (ui.specOpen == null && defaultOpen);
        const row = el("div", `sp-row${open ? " is-open" : ""}`);
        const head = el("button", "sp-row__head"); head.type = "button";
        head.setAttribute("aria-expanded", String(open));
        const cur = el("span", "sp-row__now");
        if (cfg.visual && curOpt) {
          const sw = texSwatch(curOpt.tex || "plaster", curOpt.hex || "#cccccc", 26);
          sw.className = "sp-pic"; sw.setAttribute("aria-hidden", "true");
          cur.append(sw);
        } else if (cfg.dot && curOpt) {
          const d = el("i", "sp-pic sp-pic--dot"); d.style.background = curOpt.hex; cur.append(d);
        }
        cur.append(el("span", null, curOpt?.name || String(val)));
        head.append(el("span", "sp-row__name", cfg.title), cur, el("span", "sp-row__chev"));
        head.addEventListener("click", () => {
          const opening = !open;
          ui.specOpen = opening ? cfg.key : "__none__";
          draw();
          if (opening) focusAndZoom(cfg.key);
          else viewer?.highlight(null);
        });
        row.append(head);

        if (open) {
          const opts = el("div", `sp-opts${cfg.visual ? " sp-opts--tiles" : ""}`);
          opts.setAttribute("role", "radiogroup");
          for (const opt of cfg.options) {
            const b = el("button", cfg.visual ? "sp-tile" : "sp-opt"); b.type = "button";
            b.setAttribute("role", "radio");
            b.setAttribute("aria-checked", String(opt.id === val));
            if (cfg.visual) {
              const sw = texSwatch(opt.tex || "plaster", opt.hex || "#cccccc", 64);
              sw.className = "sp-pic"; sw.setAttribute("aria-hidden", "true");
              b.append(sw);
            } else if (cfg.dot) {
              const d = el("i", "sp-pic sp-pic--dot"); d.style.background = opt.hex; b.append(d);
            }
            b.append(el("span", "sp-opt__name", opt.name));
            if (opt.sub) b.append(el("small", "sp-opt__why", opt.sub));
            b.addEventListener("click", () => {
              if (opt.id === val) return;
              // Auto-show ceiling in 3D when the user explicitly picks a ceiling style!
              if (cfg.key === "ceiling" && opt.id !== "plain") {
                ui.ceilingOn = true;
                drawToolbar();
              }
              applyPatch({ finishes: { [cfg.key]: opt.id } });
            });
            opts.append(b);
          }
          row.append(opts);
        }
        grp.append(row);
      }
      sheet.append(grp);
    }
    panel.append(sheet);

    // Quick room-level sync actions
    const acts = el("div", "in-sync-row");
    if (rm) {
      const toAll = el("button", "ghost-btn", "Apply this room's finishes to whole house");
      toAll.type = "button";
      toAll.addEventListener("click", () => applyPatch({ apply_room_to_house: true }));
      const rst = el("button", "ghost-btn", `Reset ${rm.label}`);
      rst.type = "button";
      rst.addEventListener("click", () => applyPatch({ reset_room: true }));
      acts.append(toAll, rst);
    } else {
      const rst = el("button", "ghost-btn", "Reset whole house to theme defaults");
      rst.type = "button";
      rst.addEventListener("click", () => applyPatch({ reset_house: true }));
      acts.append(rst);
    }
    panel.append(acts);
  };

  // ── 2D Interactive Room Floorplan SVG for Furniture Tab ──────────────
  const buildMiniPlan = (rm) => {
    const NS = "http://www.w3.org/2000/svg";
    const sEl = (tag, attrs = {}) => {
      const n = document.createElementNS(NS, tag);
      for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
      return n;
    };
    const b = rm.bbox;
    const pad = 0.45;
    const vw = b.width + pad * 2, vh = b.height + pad * 2;
    const svg = sEl("svg", {
      class: "in-plan2d",
      viewBox: `${b.min_x - pad} ${-(b.max_y + pad)} ${vw} ${vh}`,
      role: "img",
      "aria-label": `${rm.label} 2D furniture layout`,
    });

    // Room floor polygon
    const pts = rm.polygon.map(([x, y]) => `${x},${-y}`).join(" ");
    svg.append(sEl("polygon", { points: pts, class: "in-plan2d__floor" }));

    // Subtle 0.5m grid lines
    for (let gx = Math.ceil(b.min_x * 2) / 2; gx < b.max_x; gx += 0.5) {
      svg.append(sEl("line", { x1: gx, y1: -b.min_y, x2: gx, y2: -b.max_y, class: "in-plan2d__grid" }));
    }
    for (let gy = Math.ceil(b.min_y * 2) / 2; gy < b.max_y; gy += 0.5) {
      svg.append(sEl("line", { x1: b.min_x, y1: -gy, x2: b.max_x, y2: -gy, class: "in-plan2d__grid" }));
    }

    // Doors & Windows
    for (const w of rm.windows || []) {
      svg.append(sEl("line", { x1: w.x0, y1: -w.y0, x2: w.x1, y2: -w.y1, class: "in-plan2d__win" }));
    }
    for (const d of rm.doors || []) {
      svg.append(sEl("line", { x1: d.x0, y1: -d.y0, x2: d.x1, y2: -d.y1, class: "in-plan2d__door" }));
    }

    // Furniture footprints (rugs first, then solid pieces; collision-free CAD labels)
    const sorted = [...rm.items].sort((a, z) => (a.mount === "floor_flat" ? -1 : 1) - (z.mount === "floor_flat" ? -1 : 1));
    const placedLabels = [];
    for (const it of sorted) {
      const sw = Math.abs(Math.sin((it.rotation * Math.PI) / 180)) > 0.5;
      const rw = sw ? it.d : it.w, rd = sw ? it.w : it.d;
      const sel = ui.selUid === it.uid;
      const isRug = it.mount === "floor_flat" || it.item_id?.startsWith("rug");
      const isSlimWall = it.item_id?.startsWith("wall_art") || it.item_id?.startsWith("mirror") || it.item_id?.startsWith("ac_");
      const g = sEl("g", { class: `in-plan2d__item${sel ? " is-sel" : ""}${isRug ? " is-rug" : ""}` });
      g.append(sEl("rect", {
        x: it.x - rw / 2, y: -(it.y + rd / 2), width: rw, height: rd, rx: 0.04,
      }));
      // Front-facing indicator tick (skip on flat rugs/wall art)
      if (!isRug && !isSlimWall) {
        const rad = (it.rotation * Math.PI) / 180;
        const fx = -Math.sin(rad) * (rd * 0.32), fy = Math.cos(rad) * (rd * 0.32);
        g.append(sEl("circle", { cx: it.x + fx, cy: -(it.y + fy), r: 0.05, class: "in-plan2d__dir" }));
      }
      // Show clean non-overlapping labels strictly clamped inside room wall bounds
      if (sel || (!isRug && !isSlimWall && rw >= 0.36 && rd >= 0.32)) {
        const fs = Math.min(0.24, Math.max(0.16, Math.min(rw, rd) * 0.25));
        const shortName = (n) => {
          const low = n.toLowerCase();
          if (low.includes("nightstand (left)")) return "Stand L";
          if (low.includes("nightstand (right)")) return "Stand R";
          if (low.includes("nightstand")) return "Stand";
          if (low.includes("dresser")) return "Dresser";
          if (low.includes("reading chair") || low.includes("accent chair") || low.includes("wing chair")) return "Chair";
          return n.split(" ").slice(0, 2).join(" ");
        };
        const text = shortName(it.name);
        const estW = text.length * fs * 0.54, estH = fs * 1.18;
        const margin = 0.06;
        const minLx = b.min_x + estW / 2 + margin;
        const maxLx = b.max_x - estW / 2 - margin;
        const lx = minLx <= maxLx ? Math.max(minLx, Math.min(maxLx, it.x)) : (b.min_x + b.max_x) / 2;
        const minLy = -(b.max_y - estH / 2 - margin);
        const maxLy = -(b.min_y + estH / 2 + margin);
        const ly = minLy <= maxLy ? Math.max(minLy, Math.min(maxLy, -it.y)) : -(b.min_y + b.max_y) / 2;
        const hits = !sel && placedLabels.some(([px, py, pw, ph]) => (
          Math.abs(px - lx) < (pw + estW) / 2 + 0.03 && Math.abs(py - ly) < (ph + estH) / 2 + 0.02
        ));
        if (!hits || sel || text === "Chair") {
          const lbl = sEl("text", { x: lx, y: ly, "font-size": fs });
          lbl.textContent = text;
          g.append(lbl);
          placedLabels.push([lx, ly, estW, estH]);
        }
      }
      let dragging = false, moved = false, startPt = null;
      const toSvgPt = (ev) => {
        const pt = svg.createSVGPoint();
        pt.x = ev.clientX; pt.y = ev.clientY;
        const ctm = svg.getScreenCTM()?.inverse();
        return ctm ? pt.matrixTransform(ctm) : { x: it.x, y: -it.y };
      };
      g.style.cursor = "grab";
      g.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0) return;
        ev.stopPropagation();
        dragging = true; moved = false;
        startPt = toSvgPt(ev);
        g.setPointerCapture?.(ev.pointerId);
        g.style.cursor = "grabbing";
      });
      const hasCollision = (nx, ny) => {
        if (isRug || isSlimWall) return false;
        const minX = nx - rw / 2 + 0.02, maxX = nx + rw / 2 - 0.02;
        const minY = ny - rd / 2 + 0.02, maxY = ny + rd / 2 - 0.02;
        return rm.items.some((other) => {
          if (other.uid === it.uid || other.mount === "floor_flat" || other.item_id?.startsWith("rug")
              || other.item_id?.startsWith("wall_art") || other.item_id?.startsWith("mirror")
              || other.item_id?.startsWith("ac_") || other.mount === "ceiling") return false;
          const osw = Math.abs(Math.sin((other.rotation * Math.PI) / 180)) > 0.5;
          const orw = osw ? other.d : other.w, ord = osw ? other.w : other.d;
          return !(maxX <= other.x - orw / 2 || minX >= other.x + orw / 2
                   || maxY <= other.y - ord / 2 || minY >= other.y + ord / 2);
        });
      };
      g.addEventListener("pointermove", (ev) => {
        if (!dragging || !startPt) return;
        const cur = toSvgPt(ev);
        const dx = cur.x - startPt.x;
        const dy = -(cur.y - startPt.y);
        if (Math.hypot(dx, dy) > 0.04) moved = true;
        if (!moved) return;
        const nx = Math.max(b.min_x + rw / 2 + 0.03, Math.min(b.max_x - rw / 2 - 0.03, it.x + dx));
        const ny = Math.max(b.min_y + rd / 2 + 0.03, Math.min(b.max_y - rd / 2 - 0.03, it.y + dy));
        g.classList.toggle("is-clash", hasCollision(nx, ny));
        g.setAttribute("transform", `translate(${(nx - it.x).toFixed(3)}, ${-(ny - it.y).toFixed(3)})`);
        g.dataset.nx = nx.toFixed(3);
        g.dataset.ny = ny.toFixed(3);
      });
      g.addEventListener("pointerup", (ev) => {
        if (!dragging) return;
        dragging = false;
        g.style.cursor = "grab";
        g.releasePointerCapture?.(ev.pointerId);
        if (moved && g.dataset.nx != null) {
          const nx = parseFloat(g.dataset.nx), ny = parseFloat(g.dataset.ny);
          if (hasCollision(nx, ny)) {
            g.classList.remove("is-clash");
            g.removeAttribute("transform");
            delete g.dataset.nx; delete g.dataset.ny;
            toast("Can't drop there — overlaps another piece.");
            return;
          }
          ui.selUid = it.uid;
          const nextItems = rm.items.map((x) => (x.uid === it.uid ? { ...x, x: nx, y: ny } : x));
          applyPatch({ items: nextItems });
        } else {
          ui.selUid = sel ? null : it.uid;
          draw();
          if (!sel) focusAndZoom("furniture", { x: it.x, y: it.y });
        }
      });
      svg.append(g);
    }

    // Dimensions label
    const dim = sEl("text", { x: (b.min_x + b.max_x) / 2, y: -(b.min_y - 0.26), class: "in-plan2d__dim", "font-size": 0.2 });
    dim.textContent = `${b.width.toFixed(2)} m × ${b.height.toFixed(2)} m (${(b.width * 3.281).toFixed(1)} × ${(b.height * 3.281).toFixed(1)} ft)`;
    svg.append(dim);
    return svg;
  };

  // ── TAB 4: FURNITURE & LAYOUT EDITOR ─────────────────────────────────
  const renderFurnitureTab = (panel) => {
    const rm = activeRoom();
    if (!rm) {
      panel.append(el("p", "lb-count", "Select a room below to rearrange furniture, resize pieces, change wood/fabric finishes, or add items from the catalogue."));
      const grid = el("div", "in-rm-cards");
      for (const r of studio.rooms) {
        const b = el("button", "in-rm-card"); b.type = "button";
        b.append(
          el("b", null, r.label),
          el("span", null, `${r.level_name} · ${r.area_m2.toFixed(1)} m² · ${r.items.length} pieces`),
          el("small", null, `Furniture ${inr(r.boq.furniture_cost)} · ${Math.round(r.boq.utilisation * 100)}% floor`),
        );
        b.addEventListener("click", () => {
          ui.scope = r.room_id;
          ui.camMode = "inside";
          ui.insideCorner = 0;
          draw(); drawFooter(); drawToolbar();
          applyCamera(false);
        });
        grid.append(b);
      }
      panel.append(grid);
      return;
    }

    // 2D Interactive mini-plan + utilisation badge
    const planWrap = el("div", "in-planwrap");
    const utilPct = Math.round((rm.boq.utilisation || 0) * 100);
    const utilWord = utilPct > 58 ? "tight" : utilPct < 15 ? "open" : "balanced";
    const head = el("div", "in-planwrap__head");
    head.append(
      el("span", "pal__rk", `${rm.label} layout · drag pieces or tap to edit`),
      el("span", `in-util${utilPct > 58 ? " is-tight" : ""}`, `${utilPct}% floor · ${utilWord}`),
    );
    planWrap.append(head, buildMiniPlan(rm));
    panel.append(planWrap);

    // Pinned Selected-Piece Quick Editor right under the 2D plan (zero scrolling!)
    const selItem = ui.selUid ? rm.items.find((x) => x.uid === ui.selUid) : null;
    if (selItem) {
      const quick = el("div", "in-quickedit");
      const qHead = el("div", "in-quickedit__head");
      qHead.append(
        el("b", null, selItem.name),
        el("small", null, `${selItem.w.toFixed(2)}×${selItem.d.toFixed(2)} m · ${inr(selItem.cost)}`),
      );
      const qDone = el("button", "in-mini", "Done"); qDone.type = "button";
      qDone.addEventListener("click", () => { ui.selUid = null; draw(); });
      qHead.append(qDone);
      quick.append(qHead);
      const qActs = el("div", "in-item__acts");
      const qRot = el("button", "ghost-btn", "Rotate 90°"); qRot.type = "button";
      qRot.addEventListener("click", () => applyPatch({ update_item: { uid: selItem.uid, rotate_by: 90 } }));
      qActs.append(qRot);
      for (const [lbl, dx, dy] of [["←", -0.25, 0], ["↑", 0, 0.25], ["↓", 0, -0.25], ["→", 0.25, 0]]) {
        const b = el("button", "ghost-btn in-nudge", lbl); b.type = "button";
        b.title = `Move ${lbl} 25 cm`;
        b.addEventListener("click", () => applyPatch({ update_item: { uid: selItem.uid, dx, dy } }));
        qActs.append(b);
      }
      const qRm = el("button", "ghost-btn in-danger", "Delete"); qRm.type = "button";
      qRm.addEventListener("click", () => { ui.selUid = null; applyPatch({ remove_item: selItem.uid }); });
      qActs.append(qRm);
      quick.append(qActs);
      const qSnap = el("div", "in-item__sub");
      qSnap.append(el("span", "pal__rk", "Snap"));
      for (const [k, l] of [["north", "North"], ["east", "East"], ["south", "South"], ["west", "West"], ["centre", "Centre"]]) {
        const b = el("button", "in-mini", l); b.type = "button";
        b.addEventListener("click", () => applyPatch({ update_item: { uid: selItem.uid, snap: k } }));
        qSnap.append(b);
      }
      quick.append(qSnap);
      panel.append(quick);
    }

    // One-click Layout Presets + Quick-Add Decor Chips right above the list!
    const presBox = el("div", "ex-group");
    presBox.append(el("span", "pal__rk", "One-click layout preset"));
    const presRow = el("div", "ex-chips");
    for (const pr of studio.grammar.layout_presets) {
      const b = el("button", "ex-chip", pr.name); b.type = "button";
      b.title = pr.desc;
      b.setAttribute("aria-pressed", String(rm.layout_preset === pr.id));
      b.addEventListener("click", () => applyPatch({ layout_preset: pr.id }));
      presRow.append(b);
    }
    presBox.append(presRow);
    panel.append(presBox);

    const haveIds = new Set(rm.items.map((x) => x.item_id));
    const availMap = new Map(rm.catalogue.flatMap((g) => g.items).map((x) => [x.id, x]));
    const quickAdds = [["rug_dhurrie", "+ Rug"], ["floor_lamp", "+ Floor lamp"], ["plant_tall", "+ Tall plant"], ["wall_art", "+ Wall art"], ["accent_chair_x", "+ Chair"]]
      .filter(([id]) => availMap.has(id) && !haveIds.has(id));
    if (quickAdds.length) {
      const qAddBox = el("div", "ex-group");
      qAddBox.append(el("span", "pal__rk", "Quick style this room"));
      const qAddRow = el("div", "ex-chips");
      for (const [qid, qlbl] of quickAdds) {
        const qb = el("button", "ex-chip", qlbl); qb.type = "button";
        qb.addEventListener("click", () => applyPatch({ add_item: { item_id: qid } }));
        qAddRow.append(qb);
      }
      qAddBox.append(qAddRow);
      panel.append(qAddBox);
    }

    // Placed pieces list with inline Move / Rotate / Snap / Resize / Colour / Remove
    const placedSec = el("section", "sp-group");
    placedSec.append(el("h4", "sp-group__t", `In this room (${rm.items.length} pieces · ${inr(rm.boq.furniture_cost)})`));
    if (!rm.items.length) {
      placedSec.append(el("p", "ex__hint", "No loose pieces placed yet — add furniture from the catalogue below."));
    }
    for (const it of rm.items) {
      const open = ui.selUid === it.uid;
      const row = el("div", `sp-row in-item${open ? " is-open" : ""}`);
      const hbtn = el("button", "sp-row__head"); hbtn.type = "button";
      hbtn.setAttribute("aria-expanded", String(open));
      const meta = el("span", "sp-row__now");
      if (it.colour) {
        const sw = el("i", "sp-pic cs-chip"); sw.style.background = it.colour; meta.append(sw);
      }
      meta.append(el("span", null, `${it.w.toFixed(2)}×${it.d.toFixed(2)}m · ${inr(it.cost)}`));
      hbtn.append(el("span", "sp-row__name", it.name), meta, el("span", "sp-row__chev"));
      hbtn.addEventListener("click", () => {
        const opening = !open;
        ui.selUid = opening ? it.uid : null;
        draw();
        if (opening) focusAndZoom("furniture", { x: it.x, y: it.y });
      });
      row.append(hbtn);

      if (open) {
        const ctrl = el("div", "in-item__ctrl");
        // Rotate + Nudge + Snap row
        const moveRow = el("div", "in-item__acts");
        const rotBtn = el("button", "ghost-btn", "Rotate 90°"); rotBtn.type = "button";
        rotBtn.addEventListener("click", () => applyPatch({ update_item: { uid: it.uid, rotate_by: 90 } }));
        moveRow.append(rotBtn);
        for (const [lbl, dx, dy] of [["←", -0.25, 0], ["↑", 0, 0.25], ["↓", 0, -0.25], ["→", 0.25, 0]]) {
          const b = el("button", "ghost-btn in-nudge", lbl); b.type = "button";
          b.title = `Nudge ${lbl} 25 cm`;
          b.addEventListener("click", () => applyPatch({ update_item: { uid: it.uid, dx, dy } }));
          moveRow.append(b);
        }
        const rmBtn = el("button", "ghost-btn in-danger", "Remove"); rmBtn.type = "button";
        rmBtn.addEventListener("click", () => { ui.selUid = null; applyPatch({ remove_item: it.uid }); });
        moveRow.append(rmBtn);
        ctrl.append(moveRow);

        // Snap to wall
        const snapRow = el("div", "in-item__sub");
        snapRow.append(el("span", "pal__rk", "Snap to"));
        for (const [k, l] of [["north", "North"], ["east", "East"], ["south", "South"], ["west", "West"], ["centre", "Centre"]]) {
          const b = el("button", "in-mini", l); b.type = "button";
          b.addEventListener("click", () => applyPatch({ update_item: { uid: it.uid, snap: k } }));
          snapRow.append(b);
        }
        ctrl.append(snapRow);

        // Market Sizes if available in catalogue
        const catMatch = rm.catalogue.flatMap((g) => g.items).find((c) => c.id === it.item_id);
        if (catMatch?.sizes?.length) {
          const szRow = el("div", "in-item__sub");
          szRow.append(el("span", "pal__rk", "Size"));
          for (const sz of catMatch.sizes) {
            const b = el("button", "in-mini", sz.name); b.type = "button";
            const same = Math.abs(it.w - sz.w) < 0.05 && Math.abs(it.d - sz.d) < 0.05;
            b.setAttribute("aria-pressed", String(same));
            b.title = `${sz.ft} (${sz.m})`;
            b.addEventListener("click", () => applyPatch({ update_item: { uid: it.uid, w: sz.w, d: sz.d, size: sz.name } }));
            szRow.append(b);
          }
          ctrl.append(szRow);
        }

        // Individual piece finish/colour override
        const cg = catMatch?.colour_group || "wood";
        if (cg !== "none") {
          const paintKey = cg === "fabric" ? "upholstery" : cg === "metal" ? "metal" : "joinery";
          const swRow = el("div", "in-item__sub");
          swRow.append(el("span", "pal__rk", "Finish"));
          const dots = el("div", "ex-paint__sws");
          const resetDot = el("button", "in-mini", "Room"); resetDot.type = "button";
          resetDot.setAttribute("aria-pressed", String(!it.colour));
          resetDot.addEventListener("click", () => applyPatch({ update_item: { uid: it.uid, colour: "" } }));
          dots.append(resetDot);
          for (const p of (studio.grammar.paints[paintKey] || []).slice(0, 10)) {
            const d = el("button", "ex-dot"); d.type = "button";
            d.style.background = p.hex; d.title = p.name;
            d.setAttribute("aria-pressed", String(it.colour?.toLowerCase() === p.hex.toLowerCase()));
            d.addEventListener("click", () => applyPatch({ update_item: { uid: it.uid, colour: p.hex } }));
            dots.append(d);
          }
          const any = el("label", "ex-dot ex-dot--any");
          const inp = el("input"); inp.type = "color"; inp.value = it.colour || "#7a4b2a";
          inp.addEventListener("change", () => applyPatch({ update_item: { uid: it.uid, colour: inp.value } }));
          any.append(inp);
          dots.append(any);
          swRow.append(dots);
          ctrl.append(swRow);
        }
        row.append(ctrl);
      }
      placedSec.append(row);
    }
    panel.append(placedSec);

    // Add Furniture & Decor Catalogue
    const catSec = el("section", "sp-group in-cat");
    catSec.append(el("h4", "sp-group__t", `Add furniture & decor to ${rm.label}`));
    const search = el("input", "in-cat__search");
    search.type = "search";
    search.placeholder = "Search sofa, bed, rug, plant, mandir, desk…";
    search.value = ui.catQuery || "";
    search.addEventListener("input", () => {
      ui.catQuery = search.value;
      renderCatItems();
    });
    catSec.append(search);

    const groupsRow = el("div", "ex-chips");
    for (const g of [{ name: "" }, ...rm.catalogue]) {
      const b = el("button", "ex-chip", g.name || "All"); b.type = "button";
      b.setAttribute("aria-pressed", String(ui.catGroup === g.name));
      b.addEventListener("click", () => { ui.catGroup = g.name; draw(); });
      groupsRow.append(b);
    }
    catSec.append(groupsRow);

    const listBox = el("div", "in-cat__list");
    const renderCatItems = () => {
      listBox.innerHTML = "";
      const q = (ui.catQuery || "").trim().toLowerCase();
      for (const grp of rm.catalogue) {
        if (ui.catGroup && grp.name !== ui.catGroup) continue;
        const hits = grp.items.filter((x) => !q || x.name.toLowerCase().includes(q) || grp.name.toLowerCase().includes(q));
        if (!hits.length) continue;
        if (!ui.catGroup) listBox.append(el("span", "in-cat__grp", grp.name));
        for (const it of hits) {
          const row = el("div", "in-cat__row");
          const info = el("div", "in-cat__info");
          info.append(
            el("b", null, it.name),
            el("small", null, `${it.width.toFixed(2)} × ${it.depth.toFixed(2)} m · ${it.cost ? inr(it.cost) : "Included"}`),
          );
          const add = el("button", "ghost-btn in-cat__add", "+ Add"); add.type = "button";
          add.addEventListener("click", async () => {
            add.disabled = true;
            const res = await applyPatch({ add_item: { item_id: it.id } });
            if (res?.studio) {
              const updatedRm = res.studio.rooms.find((r) => r.room_id === rm.room_id);
              const last = updatedRm?.items?.[updatedRm.items.length - 1];
              if (last) ui.selUid = last.uid;
            }
          });
          row.append(info, add);
          listBox.append(row);
        }
      }
      if (!listBox.children.length) listBox.append(el("p", "ex__hint", "No catalogue pieces match that search."));
    };
    renderCatItems();
    catSec.append(listBox);
    panel.append(catSec);
  };

  // ── TAB 5: ASK AI (Natural-Language Interior Designer) ───────────────
  const renderChatTab = (panel) => {
    const rm = activeRoom();
    const targetName = rm ? rm.label : "the whole house";
    panel.append(el("p", "ex__hint",
      `Describe any interior change for ${targetName} (or name any other room). Themes, wall treatments, flooring, paints, lighting moods, curtains, and furniture all update live in 3D.`));

    const logBox = el("div", "exc-log");
    logBox.setAttribute("role", "log");
    logBox.setAttribute("aria-live", "polite");
    if (!ui.chat.length) logBox.append(el("p", "exc-empty", "Try asking:"));
    for (const m of ui.chat) {
      const b = el("div", `exc-msg exc-msg--${m.role}`);
      b.append(el("p", null, m.text));
      if (m.changed?.length) {
        const ul = el("ul", "exc-changes");
        for (const c of m.changed) ul.append(el("li", null, c));
        b.append(ul);
      }
      if (m.by) b.append(el("small", null, m.by === "rules" ? "answered offline (instant rules)" : `answered by ${m.by}`));
      logBox.append(b);
    }
    if (ui.chatBusy) logBox.append(el("div", "exc-msg exc-msg--assistant is-busy", "Redesigning your interior…"));
    panel.append(logBox);

    const ideas = rm?.type === "living" ? [
      "Make this room Japandi with fluted wood wall and warm 2700K cove lighting",
      "Swap the sofa to an L-shaped sectional and add a dhurrie rug",
      "Switch floor to herringbone oak parquet and add a tall plant",
      "Paint the accent wall sage green with sheer linen curtains",
      "Switch to cozy evening lighting",
    ] : rm?.type?.includes("bedroom") ? [
      "Quiet Luxury Travertine with Italian marble and wainscoting",
      "Paint the accent wall sage green and add blackout velvet drapes",
      "Add a floor lamp and reading chair",
      "Switch to warm 2700K evening mood with cove lighting",
      "Reset this room",
    ] : [
      "Apply Kerala Teak & Lime to the whole house",
      "Make the living room Japandi with fluted wood wall",
      "Paint the master bedroom accent wall olive green",
      "Switch floor to Italian Statuario marble",
      "Warm evening lighting with cove glow across the house",
    ];

    if (ui.chat.length < 3) {
      const chipWrap = el("div", "ex-chips exc-ideas");
      for (const txt of ideas) {
        const c = el("button", "chip", txt); c.type = "button";
        c.addEventListener("click", () => sendChat(txt));
        chipWrap.append(c);
      }
      panel.append(chipWrap);
    }

    const form = el("form", "exc-form");
    const input = el("input");
    input.type = "text";
    input.maxLength = 800;
    input.placeholder = rm ? `e.g. paint ${rm.label.toLowerCase()} accent wall terracotta and add a rug` : "e.g. make the living room Japandi with fluted wood wall";
    input.value = ui.chatDraft || "";
    input.addEventListener("input", () => { ui.chatDraft = input.value; });
    const go = el("button", "btn", "Send"); go.type = "submit"; go.disabled = !!ui.chatBusy;
    form.append(input, go);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (input.value.trim()) sendChat(input.value.trim());
    });
    panel.append(form);
    requestAnimationFrame(() => { logBox.scrollTop = logBox.scrollHeight; });

    const sendChat = async (text) => {
      if (ui.chatBusy) return;
      const prev = captureUndoState();
      ui.chat.push({ role: "user", text });
      ui.chatBusy = true;
      ui.chatDraft = "";
      draw();
      try {
        const r = await fetch(`${api}/plans/${planId}/interiors/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            scope: ui.scope,
            message: text,
            history: ui.chat.slice(-7, -1).map(({ role, text: t }) => ({ role, text: t })),
          }),
        });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const x = await r.json();
        if (disposed) return;
        ui.chat.push({ role: "assistant", text: x.reply, changed: x.changed, by: x.by });
        if (x.changed?.length && x.studio) {
          ui.undoStack.push(prev);
          if (ui.undoStack.length > 20) ui.undoStack.shift();
          studio = x.studio;
          if (x.scope && x.scope !== ui.scope && (x.scope === "house" || studio.rooms.some((rm2) => rm2.room_id === x.scope))) {
            ui.scope = x.scope;
          }
          const newMood = activeSpec()?.light_mood;
          if (newMood) ui.lightMood = newMood;
          onRevChange?.(`${studio.rev}-${studio.hash}`);
          ui.chatBusy = false;
          draw(); drawFooter(); drawToolbar();
          await rebuildModel(true);
          applyCamera(false);
          return;
        }
      } catch (err) {
        ui.chat.push({ role: "assistant", text: `Interior designer could not be reached (${err.message}).` });
      }
      ui.chatBusy = false;
      draw();
    };
  };

  // ── Main Left Panel Draw (4 Streamlined Tabs: Themes, Finishes, Furniture, Ask AI) ──
  const TABS = [
    ["designs", "Themes"],
    ["finishes", "Finishes"],
    ["furniture", "Furniture"],
    ["chat", "Ask AI"],
  ];

  const renderFinishesTab = (panel) => {
    const seg = el("div", "in-fin-seg");
    for (const [k, label] of [["colours", "Colours & Paint"], ["materials", "Floor, Wall & Lights"]]) {
      const b = el("button", "in-fin-seg__btn", label); b.type = "button";
      b.setAttribute("aria-pressed", String((ui.finSub || "colours") === k));
      b.addEventListener("click", () => { ui.finSub = k; draw(); });
      seg.append(b);
    }
    panel.append(seg);
    if ((ui.finSub || "colours") === "materials") renderCustomiseTab(panel);
    else renderColoursTab(panel);
  };

  const draw = () => {
    if (disposed) return;
    const keepScroll = panelHost.querySelector(".ex-panel")?.scrollTop || 0;
    panelHost.innerHTML = "";
    wrap.classList.toggle("is-min", !!ui.pageMin);
    panelHost.className = `pal ex ex--page in-page${ui.pageMin ? " is-rail" : ""}${liveLoads ? " is-live" : ""}`;

    if (ui.pageMin) {
      const open = el("button", "ex-rail__open"); open.type = "button"; open.append(icon("next"));
      open.setAttribute("aria-label", "Show the interior studio panel");
      open.addEventListener("click", () => { ui.pageMin = false; draw(); });
      const name = el("span", "ex-rail__name", activeSpec().theme_name || "Interior Studio");
      name.addEventListener("click", () => open.click());
      panelHost.append(open, name);
      return;
    }

    const rm = activeRoom();
    const spec = activeSpec();
    const themeIdx = Math.max(0, studio.themes.findIndex((t) => t.id === spec.theme_id));

    // Header
    const head = el("div", "ex__head");
    const title = el("div", "ex__title");
    title.append(
      el("span", "pal__k", rm ? `${rm.label} · ${rm.level_name} · ${rm.area_m2.toFixed(1)} m²` : `Whole house · ${studio.rooms.length} rooms`),
      el("b", "pal__name", spec.theme_name || "Interior Studio"),
    );
    const nav = el("div", "pal__nav");
    for (const [ico, step, aria] of [["prev", -1, "Previous theme"], ["next", 1, "Next theme"]]) {
      const bt = el("button", "ghost-btn ghost-btn--ico"); bt.type = "button";
      bt.setAttribute("aria-label", aria); bt.append(icon(ico));
      bt.addEventListener("click", () => {
        const nextTheme = studio.themes[(themeIdx + step + studio.themes.length) % studio.themes.length];
        applyPatch({ theme_id: nextTheme.id });
      });
      nav.append(bt);
    }
    if (ui.undoStack.length) {
      const undoBtn = el("button", "ghost-btn in-undo", "Undo");
      undoBtn.type = "button";
      undoBtn.title = "Undo last interior change";
      undoBtn.addEventListener("click", performUndo);
      nav.append(undoBtn);
    }
    const mb = el("button", "ghost-btn ghost-btn--ico ex-rail__min"); mb.type = "button";
    mb.append(icon("collapse"));
    mb.setAttribute("aria-label", "Minimise the interior panel");
    mb.title = "Give 3D view full width";
    mb.addEventListener("click", () => { ui.pageMin = true; draw(); });
    nav.append(mb);
    head.append(title, nav);
    panelHost.append(head);

    // Room & Whole-House Scope Switcher Strip
    const scopeStrip = el("div", "in-rooms");
    scopeStrip.setAttribute("role", "tablist");
    scopeStrip.setAttribute("aria-label", "Room or whole house");
    const houseBtn = el("button", "in-rm-pill", "Whole house");
    houseBtn.type = "button";
    houseBtn.setAttribute("role", "tab");
    houseBtn.setAttribute("aria-selected", String(ui.scope === "house"));
    houseBtn.addEventListener("click", () => {
      ui.scope = "house";
      ui.selUid = null;
      ui.camMode = "floor";
      draw(); drawFooter(); drawToolbar();
      applyCamera(false);
    });
    scopeStrip.append(houseBtn);

    for (const r of studio.rooms) {
      const b = el("button", `in-rm-pill${r.spec.has_override ? " has-custom" : ""}`);
      b.type = "button";
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", String(ui.scope === r.room_id));
      b.append(el("span", null, r.label));
      if (studio.rooms.some((x) => x.level !== 0)) b.append(el("small", null, r.level === 0 ? "G" : `L${r.level}`));
      b.addEventListener("click", () => {
        ui.scope = r.room_id;
        ui.selUid = null;
        ui.camMode = "inside";
        ui.insideCorner = null;
        draw(); drawFooter(); drawToolbar();
        applyCamera(false);
      });
      scopeStrip.append(b);
    }
    panelHost.append(scopeStrip);

    // 4 Streamlined Designer Tabs
    const tabs = el("div", "ex__tabs in__tabs");
    tabs.setAttribute("role", "tablist");
    for (const [k, label] of TABS) {
      const text = k === "designs" ? `${label} ${studio.themes.length}` : k === "furniture" && rm ? `${label} ${rm.items.length}` : label;
      const b = el("button", "ex__tab", text); b.type = "button";
      b.id = `in-tab-${k}`;
      b.setAttribute("role", "tab");
      const activeKey = (ui.tab === "colours" || ui.tab === "customise") ? "finishes" : ui.tab;
      b.setAttribute("aria-selected", String(activeKey === k));
      b.addEventListener("click", () => { ui.tab = k; draw(); });
      tabs.append(b);
    }
    panelHost.append(tabs);

    const body = el("div", "ex-panel");
    body.setAttribute("role", "tabpanel");
    if (ui.tab === "finishes" || ui.tab === "colours" || ui.tab === "customise") {
      if (ui.tab === "colours") ui.finSub = "colours";
      if (ui.tab === "customise") ui.finSub = "materials";
      ui.tab = "finishes";
      renderFinishesTab(body);
    } else if (ui.tab === "furniture") renderFurnitureTab(body);
    else if (ui.tab === "chat") renderChatTab(body);
    else renderDesignsTab(body);
    panelHost.append(body);
    body.scrollTop = keepScroll;
    // Keep the selected room pill scrolled cleanly into view inside the room strip.
    requestAnimationFrame(() => {
      panelHost.querySelector('.in-rm-pill[aria-selected="true"]')?.scrollIntoView({ inline: "nearest", block: "nearest" });
    });
  };

  // Mount initial UI + 3D Viewer
  draw();
  drawFooter();
  drawToolbar();
  stage.append(topBar);

  try {
    viewer = new Viewer3D(stage, { daylight: true });
    await viewer.load(modelUrl(), { front: roadDir });
    if (disposed) { viewer.dispose(); return { dispose() {} }; }
    cap.remove();
    setupPicker();
    applyCamera(true);
  } catch (err) {
    cap.textContent = `The 3D interior could not be shown here (${err.message}).`;
  }

  return {
    dispose() {
      disposed = true;
      thumbIo.disconnect();
      viewer?.dispose();
      viewer = null;
    },
  };
}
