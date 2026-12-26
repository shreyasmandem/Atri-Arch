/* ═══════════════════════════════════════════════════════════════════════
   Showcase 3D — Interactive Luxury Architectural Experience

   Replaces static floor-plan viewing with a live interactive 3D world:
   • EXTERIOR: Golden-hour hero establishing view + hover any floor on the
     3D building to inspect and enter it with a smooth cinematic swoop.
   • FLOOR PLAN (Cutaway): Angled top-down 3D architectural cutaway per floor
     with floating numbered room hotspots (01, 02, 03...) and a continuous
     Sun-to-Night scrubber that shifts shadows, twilight sky & warm room lights.
   • 360° LIVE ROOM MODAL: Click any numbered room hotspot to blur the cutaway
     and step directly inside that exact 3D room at eye level with a live
     360° compass dial, drag-to-look panorama, room switcher & Interior jump.
   • ARRIVAL: Dramatic eye-level arrival view with curated camera tour cards.
   • VASTU 3D: One-click 3D Vastu mandala overlay on any floor.
   ═══════════════════════════════════════════════════════════════════════ */

import { Viewer3D } from "./viewer3d.js?v=p26";
import { icon } from "./icons.js?v=i2";

const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
};

const pad2 = (n) => String(n).padStart(2, "0");

const fmtHour = (h) => {
  const hrs = Math.floor(h);
  const mins = Math.round((h - hrs) * 60);
  const hh = hrs + (mins === 60 ? 1 : 0);
  const mm = mins === 60 ? 0 : mins;
  const ap = hh >= 12 ? "PM" : "AM";
  const h12 = hh % 12 || 12;
  return `${h12}:${pad2(mm)} ${ap}`;
};

const FLOOR_LABEL = (idx, total) => {
  if (idx === 0) return { code: "GF", name: "Ground Floor", short: "Ground" };
  if (total > 2 && idx === total - 1) return { code: `L${idx}`, name: `Level ${idx} · Penthouse`, short: `Level ${idx}` };
  return { code: `L${idx}`, name: idx === 1 ? "First Floor" : `Level ${idx}`, short: `Level ${idx}` };
};

const ROAD_VEC = {
  N: [0, 1], NE: [0.7, 0.7], E: [1, 0], SE: [0.7, -0.7],
  S: [0, -1], SW: [-0.7, -0.7], W: [-1, 0], NW: [-0.7, 0.7],
};

const SKIP_HOTSPOT = new Set(["staircase", "corridor", "lobby", "store", "utility", "laundry", "pantry"]);

const ROOM_PRIORITY = {
  living: 1, drawing: 2, dining: 3, kitchen: 4, master_bedroom: 5,
  family: 6, home_theatre: 7, bedroom: 8, guest_bedroom: 9, children_bedroom: 10,
  study: 11, home_office: 12, puja: 13, courtyard: 14, verandah: 15,
  balcony: 16, terrace: 17, bathroom: 18, foyer: 19,
};

function roomMetrics(room, levelIndex) {
  const pts = (room.polygon || []).map((p) => (Array.isArray(p) ? p : [p.x, p.y]));
  if (!pts.length) return null;
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const y0 = Math.min(...ys), y1 = Math.max(...ys);
  const w = x1 - x0, d = y1 - y0;
  const area = Number(room.area) || (w * d);
  const type = String(room.type || "").toLowerCase();
  const label = room.name || type.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return {
    id: room.id,
    type,
    label,
    level: levelIndex,
    box: { x0, y0, x1, y1 },
    cx: (x0 + x1) / 2,
    cy: (y0 + y1) / 2,
    w,
    d,
    area,
  };
}

function compassSvg() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 44 44");
  svg.setAttribute("class", "sc-compass__svg");
  const bg = document.createElementNS(ns, "circle");
  bg.setAttribute("cx", "22"); bg.setAttribute("cy", "22"); bg.setAttribute("r", "19");
  bg.setAttribute("class", "sc-compass__ring");
  const wedge = document.createElementNS(ns, "path");
  wedge.setAttribute("d", "M22 22 L13 6 A18 18 0 0 1 31 6 Z");
  wedge.setAttribute("class", "sc-compass__cone");
  const dot = document.createElementNS(ns, "circle");
  dot.setAttribute("cx", "22"); dot.setAttribute("cy", "22"); dot.setAttribute("r", "3");
  dot.setAttribute("class", "sc-compass__dot");
  svg.append(bg, wedge, dot);
  return { svg, wedge };
}

function svgIco(pathD, size = 14) {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("width", String(size));
  s.setAttribute("height", String(size));
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "1.65");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  s.setAttribute("aria-hidden", "true");
  s.innerHTML = pathD;
  return s;
}

const ICONS = {
  section: '<path d="M3 12h18"/><path d="M6 6h12v4H6z" opacity=".5"/><path d="M6 14h12v4H6z"/>',
  measure: '<path d="M3 17L17 3l4 4L7 21z"/><path d="M14 6l2 2M11 9l2 2M8 12l2 2"/>',
  schedule: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 4v16"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  play: '<polygon points="6,4 20,12 6,20" fill="currentColor" stroke="none"/>',
  pause: '<rect x="6" y="4" width="4" height="16" fill="currentColor" stroke="none"/><rect x="14" y="4" width="4" height="16" fill="currentColor" stroke="none"/>',
  volOn: '<polygon points="11,5 6,9 2,9 2,15 6,15 11,19"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>',
  volOff: '<polygon points="11,5 6,9 2,9 2,15 6,15 11,19"/><path d="M22 9l-6 6M16 9l6 6"/>',
  flip: '<path d="M7 16V4M7 4L3 8M7 4l4 4M17 8v12M17 20l4-4M17 20l-4-4"/>',
  download: '<path d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19h14"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
};

function setBtnLabel(btn, icoKey, text) {
  btn.innerHTML = "";
  if (icoKey && ICONS[icoKey]) btn.append(svgIco(ICONS[icoKey], 13));
  if (text) btn.append(document.createTextNode(text));
}

function sunSvg() {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.innerHTML = '<circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1L7 17M17 7l2.1-2.1"/>';
  return s;
}

function moonSvg() {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.innerHTML = '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>';
  return s;
}

export async function mountShowcase3D(container, {
  api,
  planId,
  plan,
  planStats = {},
  modelUrl,
  onOpenInterior,
  onOpenExterior,
  toast,
}) {
  let disposed = false;
  container.innerHTML = "";

  const levelsData = (plan?.levels || []).map((lv, idx) => {
    const rooms = (lv.rooms || []).map((r) => roomMetrics(r, idx)).filter(Boolean);
    const totalArea = rooms.reduce((a, r) => a + r.area, 0);
    const featured = rooms
      .filter((r) => !SKIP_HOTSPOT.has(r.type) && r.area >= 3.2)
      .sort((a, b) => (ROOM_PRIORITY[a.type] || 50) - (ROOM_PRIORITY[b.type] || 50) || b.area - a.area);
    const hotspots = (featured.length ? featured : rooms.slice(0, 6)).slice(0, 10);
    return {
      index: idx,
      ...FLOOR_LABEL(idx, (plan?.levels || []).length),
      rooms,
      hotspots,
      area: totalArea,
      beds: rooms.filter((r) => r.type.includes("bedroom")).length,
      summary: hotspots.slice(0, 3).map((r) => r.label).join(" · "),
    };
  });
  if (!levelsData.length) {
    levelsData.push({ index: 0, code: "GF", name: "Ground Floor", short: "Ground", rooms: [], hotspots: [], area: 0, beds: 0, summary: "" });
  }

  const roadCode = (plan?.site?.road_directions || ["N"])[0] || "N";
  const roadVec = ROAD_VEC[roadCode] || [0, 1];
  const siteW = plan?.site?.boundary?.length
    ? Math.max(...plan.site.boundary.map((p) => Array.isArray(p) ? p[0] : p.x))
    : 0;
  const siteD = plan?.site?.boundary?.length
    ? Math.max(...plan.site.boundary.map((p) => Array.isArray(p) ? p[1] : p.y))
    : 0;
  const builtArea = Math.round(plan?.total_built_area || levelsData.reduce((a, l) => a + l.area, 0));

  const state = {
    mode: "exterior",      // "exterior" | "cutaway" | "arrival" | "vastu"
    floor: 0,
    hoverFloor: levelsData.length - 1,
    hour: 17.25,           // 5:15 PM warm architectural golden hour by default!
    dropdownOpen: false,
    arrivalView: "entrance",
    room360: null,         // { room, index, list }
    interiorsByRoom: new Map(),
    vastu: null,
    narrating: false,
  };

  // ── Root Showcase Stage ────────────────────────────────────────────────
  const root = el("div", "sc-root");
  const blurBg = el("img", "sc-blurbg");
  blurBg.alt = "";
  const canvasWrap = el("div", "sc-canvas-wrap");
  const loading = el("div", "sc-loading", "Building 3D architectural world…");
  canvasWrap.append(loading);

  // Hotspot overlay (lives inside canvasWrap so coordinates match the canvas 1:1)
  const hotspotLayer = el("div", "sc-hotspots");
  const vignette = el("div", "sc-vignette");
  canvasWrap.append(hotspotLayer, vignette);

  // ── Top Floating Glass Header ──────────────────────────────────────────
  const topBar = el("div", "sc-top");
  const brand = el("div", "sc-brand");
  const schemeName = plan?.name || "Scheme A";
  const loc = plan?.site?.locality ? plan.site.locality.split(",")[0] : "";
  brand.append(
    el("b", "sc-brand__title", `ATRI ARCH · ${schemeName.toUpperCase()}`),
    el("span", "sc-brand__sub", [
      siteW && siteD ? `${Math.round(siteW * 3.281)}×${Math.round(siteD * 3.281)} ft` : "",
      builtArea ? `${builtArea} m²` : "",
      `${levelsData.length} ${levelsData.length === 1 ? "Level" : "Levels"}`,
      loc,
    ].filter(Boolean).join(" · ")),
  );

  const nav = el("div", "sc-nav");
  nav.setAttribute("role", "tablist");
  nav.setAttribute("aria-label", "3D view mode");
  const navBtns = {};
  for (const [k, label] of [
    ["exterior", "Exterior"],
    ["dollhouse", "Cutaway"],
    ["cutaway", "Floor Plan"],
    ["walkthrough", "Walkthrough"],
  ]) {
    const b = el("button", "sc-nav__btn", label);
    b.type = "button";
    b.setAttribute("role", "tab");
    b.addEventListener("click", () => setMode(k, k === "cutaway" ? state.floor : 0));
    navBtns[k] = b;
    nav.append(b);
  }

  const topRight = el("div", "sc-top-r");
  const dlGlb = el("a", "sc-glass-btn sc-glass-btn--ico");
  dlGlb.href = `${api}/plans/${planId}/model.glb?interior_mode=true&blender=1`;
  dlGlb.download = "";
  dlGlb.title = "Download Blender-refined 3D GLB model";
  dlGlb.append(icon("download"), document.createTextNode("GLB"));

  topRight.append(dlGlb);
  topBar.append(brand, nav, topRight);

  // ── Top-Right "Choose a floor" Dropdown (matches 00:08 & 00:14) ────────
  const floorPick = el("div", "sc-floorpick");
  const floorBtn = el("button", "sc-floorpick__btn");
  floorBtn.type = "button";
  floorBtn.setAttribute("aria-expanded", "false");
  const floorBtnTxt = el("span", null, "Choose a floor");
  const floorBtnCode = el("b", "sc-floorpick__code", "EXT");
  const floorBtnChev = el("span", "sc-floorpick__chev", "▾");
  floorBtn.append(floorBtnTxt, floorBtnCode, floorBtnChev);

  const floorMenu = el("div", "sc-floorpick__menu");
  floorMenu.hidden = true;
  floorBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    state.dropdownOpen = !state.dropdownOpen;
    floorMenu.hidden = !state.dropdownOpen;
    floorBtn.setAttribute("aria-expanded", String(state.dropdownOpen));
  });
  floorPick.append(floorBtn, floorMenu);

  // ── Bottom-Left Time-of-Day Scrubber (matches 00:02, 00:06, 00:07) ─────
  const timeWrap = el("div", "sc-time");
  const timeBubble = el("span", "sc-time__bubble", fmtHour(state.hour));
  const timeBar = el("div", "sc-time__bar");
  const sunBtn = el("button", "sc-time__ico", "");
  sunBtn.type = "button"; sunBtn.title = "Daylight (1:00 PM)";
  sunBtn.append(sunSvg());
  const timeInput = el("input", "sc-time__range");
  timeInput.type = "range";
  timeInput.min = "6.5";
  timeInput.max = "21.5";
  timeInput.step = "0.05";
  timeInput.value = String(state.hour);
  timeInput.setAttribute("aria-label", "Time of day lighting");
  const moonBtn = el("button", "sc-time__ico", "");
  moonBtn.type = "button"; moonBtn.title = "Architectural night (8:30 PM)";
  moonBtn.append(moonSvg());
  timeBar.append(sunBtn, timeInput, moonBtn);
  const seasonBar = el("div", "sc-seasons");
  const seasonBtns = {};
  for (const [sk, slabel] of [["summer", "Summer"], ["equinox", "Equinox"], ["winter", "Winter"]]) {
    const sb = el("button", `sc-season-btn${sk === "equinox" ? " is-active" : ""}`, slabel);
    sb.type = "button";
    sb.addEventListener("click", () => {
      for (const [k, btn] of Object.entries(seasonBtns)) btn.classList.toggle("is-active", k === sk);
      viewer?.setSunSeason?.(sk);
      statusPill.textContent = `Sun study · ${slabel} solstice/equinox · ${fmtHour(state.hour)}`;
    });
    seasonBtns[sk] = sb;
    seasonBar.append(sb);
  }
  timeWrap.append(timeBubble, timeBar, seasonBar);

  // ── Bottom Arrival Viewpoint Tour Strip (matches 00:16–00:17) ──────────
  const arrivalStrip = el("div", "sc-arrival");
  arrivalStrip.hidden = true;

  // ── Walkthrough HUD ("Scroll down the street" -> Room Cards -> "Is this your home?")
  const walkHud = el("div", "sc-walk");
  walkHud.hidden = true;

  const walkLoc = el("div", "sc-wloc");
  walkLoc.append(
    el("b", null, `${schemeName} · ${levelsData[0]?.name || "Ground Floor"}`),
    el("span", null, [
      siteW && siteD ? `${Math.round(siteW * 3.281)}×${Math.round(siteD * 3.281)} ft` : "",
      builtArea ? `${builtArea} m²` : "",
      loc,
    ].filter(Boolean).join(" · ")),
  );

  const walkChap = el("div", "sc-wchap");
  const walkEye = el("span", "sc-wchap__eye", "STREET APPROACH");
  const walkTitle = el("h3", "sc-wchap__title", "Boulevard & Facade");
  const walkSub = el("span", "sc-wchap__sub", "Approaching your residence from the street");
  const walkNarLine = el("p", "sc-wnar", "");
  walkChap.append(walkEye, walkTitle, walkSub, walkNarLine);

  const walkDock = el("div", "sc-wdock");
  const walkAutoBtn = el("button", "sc-wauto");
  walkAutoBtn.type = "button";
  setBtnLabel(walkAutoBtn, "play", "Play Tour");
  let walkVoiceOn = true;
  const walkVoiceBtn = el("button", "sc-wspd is-active");
  walkVoiceBtn.type = "button";
  walkVoiceBtn.title = "Toggle spoken room narration";
  setBtnLabel(walkVoiceBtn, "volOn", "Voice");
  const walkSpdBtn = el("button", "sc-wspd", "1×");
  walkSpdBtn.type = "button";
  walkSpdBtn.title = "Cycle walkthrough pace (0.6× Slow / 1× Cinema / 1.5× Brisk)";
  const WALK_SPEEDS = [[0.6, "0.6×"], [1.0, "1×"], [1.5, "1.5×"]];
  let walkSpdIdx = 1;
  walkSpdBtn.addEventListener("click", () => {
    walkSpdIdx = (walkSpdIdx + 1) % WALK_SPEEDS.length;
    const [mult, lbl] = WALK_SPEEDS[walkSpdIdx];
    walkSpdBtn.textContent = lbl;
    viewer?.setWalkthroughSpeed?.(mult);
  });
  const walkRecBtn = el("button", "sc-wspd sc-wrec");
  walkRecBtn.type = "button";
  walkRecBtn.title = "Record narrated 3D walkthrough with Ava Neural voice and download MP4";
  setBtnLabel(walkRecBtn, "download", "Export MP4");
  const walkBlenderBtn = el("button", "sc-wspd sc-wblender", "Blender Cycles");
  walkBlenderBtn.type = "button";
  walkBlenderBtn.title = "Render a photorealistic raytraced walkthrough MP4 in Blender 5.3 Cycles";
  let blenderBusy = false;
  walkBlenderBtn.addEventListener("click", async () => {
    if (blenderBusy) return;
    blenderBusy = true;
    walkBlenderBtn.classList.add("is-busy");
    walkBlenderBtn.textContent = "Cycles 0%";
    try {
      const r = await fetch(`${api}/plans/${planId}/blender-walkthrough?frames=24&samples=12&width=768&height=480`, { method: "POST" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const { job_id } = await r.json();
      const poll = async () => {
        if (disposed) return;
        const sr = await fetch(`${api}/plans/${planId}/blender-walkthrough/${job_id}`);
        if (!sr.ok) throw new Error(`HTTP ${sr.status}`);
        const st = await sr.json();
        if (st.status === "done" && st.mp4_url) {
          walkBlenderBtn.textContent = "Cycles Done ✓";
          const a = document.createElement("a");
          a.href = st.mp4_url;
          a.download = `${planId}_blender_cycles_walkthrough.mp4`;
          document.body.append(a);
          a.click();
          a.remove();
          setTimeout(() => {
            blenderBusy = false;
            walkBlenderBtn.classList.remove("is-busy");
            walkBlenderBtn.textContent = "Blender Cycles";
          }, 2600);
          return;
        }
        if (st.status === "failed") {
          throw new Error(st.error || "Blender render failed");
        }
        walkBlenderBtn.textContent = `Cycles ${st.percent || 0}%`;
        setTimeout(() => poll().catch((e) => {
          blenderBusy = false;
          walkBlenderBtn.classList.remove("is-busy");
          walkBlenderBtn.textContent = "Blender Cycles";
          statusPill.textContent = `Blender Cycles: ${e.message}`;
        }), 2000);
      };
      setTimeout(() => poll().catch((e) => {
        blenderBusy = false;
        walkBlenderBtn.classList.remove("is-busy");
        walkBlenderBtn.textContent = "Blender Cycles";
        statusPill.textContent = `Blender Cycles: ${e.message}`;
      }), 1800);
    } catch (e) {
      blenderBusy = false;
      walkBlenderBtn.classList.remove("is-busy");
      walkBlenderBtn.textContent = "Blender Cycles";
      statusPill.textContent = `Blender Cycles: ${e.message}`;
    }
  });
  const walkBlendDl = el("a", "sc-wspd sc-wblender", ".blend");
  walkBlendDl.href = `${api}/plans/${planId}/scene.blend`;
  walkBlendDl.download = `${planId}.blend`;
  walkBlendDl.title = "Download full Blender 5.3 Cycles scene (.blend) with lights & camera rig";
  const walkPrompt = el("span", "sc-wprompt", "Guided architectural tour");
  const walkTrack = el("div", "sc-wtrack");
  const walkFill = el("i", "sc-wtrack__fill");
  const walkDots = el("div", "sc-wdots");
  walkTrack.append(walkFill);
  walkDock.append(walkAutoBtn, walkVoiceBtn, walkSpdBtn, walkRecBtn, walkBlenderBtn, walkBlendDl, walkPrompt, walkTrack, walkDots);

  // Finale decision card: "Is this your home?" -> Luxury Villa Summary Card (00:22-00:23 in 2.mp4)
  const finaleWrap = el("div", "sc-finale");
  finaleWrap.hidden = true;

  const askCard = el("div", "sc-ask");
  askCard.append(el("h3", "sc-ask__q", "Is this your home?"));
  const askBtns = el("div", "sc-ask__btns");
  const askYes = el("button", "sc-ask__yes", "Yes"); askYes.type = "button";
  const askNo = el("button", "sc-ask__no", "Walk Again"); askNo.type = "button";
  askBtns.append(askYes, askNo);
  askCard.append(askBtns);

  const summaryCard = el("div", "sc-vsum");
  summaryCard.hidden = true;
  const vsumImg = el("img", "sc-vsum__img");
  vsumImg.alt = `${schemeName} architectural view`;
  const vsumBody = el("div", "sc-vsum__body");
  const totalBeds = levelsData.reduce((a, l) => a + l.beds, 0);
  const plotSqft = siteW && siteD ? `${Math.round(siteW * siteD * 10.764).toLocaleString()} sq ft` : `${builtArea} m²`;
  vsumBody.append(
    el("span", "sc-vsum__k", "SELECTED RESIDENCE"),
    el("h3", "sc-vsum__name", schemeName),
    el("p", "sc-vsum__loc", `${loc || "Custom Residence"} · ${levelsData.length} ${levelsData.length === 1 ? "Storey" : "Storeys"}`),
  );
  const vsumGrid = el("dl", "sc-vsum__grid");
  for (const [k, v] of [
    ["Bedrooms", totalBeds ? `${totalBeds} BHK` : `${levelsData[0]?.hotspots.length || 3} Spaces`],
    ["Built Area", `${builtArea} m²`],
    ["Plot Size", plotSqft],
    ["Vastu / Cost", [planStats.vastu || "", planStats.cost || ""].filter(Boolean).join(" · ") || "Ready to build"],
  ]) {
    const cell = el("div");
    cell.append(el("dt", null, k), el("dd", null, v));
    vsumGrid.append(cell);
  }
  const vsumActs = el("div", "sc-vsum__acts");
  const vsumInt = el("button", "sc-ask__yes", "Customise Interiors"); vsumInt.type = "button";
  vsumInt.addEventListener("click", () => onOpenInterior?.(null));
  const vsumExt = el("button", "sc-ask__no", "Exterior Style"); vsumExt.type = "button";
  vsumExt.addEventListener("click", () => onOpenExterior?.());
  const vsumAgain = el("button", "sc-ask__no", "Start Again"); vsumAgain.type = "button";
  vsumActs.append(vsumInt, vsumExt, vsumAgain);
  vsumBody.append(vsumGrid, vsumActs);
  summaryCard.append(vsumImg, vsumBody);

  // Live 2D floor-plan camera-path minimap (top-right during walkthrough)
  const walkMinimap = el("div", "sc-minimap");
  const walkMapHead = el("div", "sc-minimap__head");
  const walkMapTag = el("b", null, "GF");
  walkMapHead.append(el("span", null, "CAMERA PATH"), walkMapTag);
  const walkMapCv = el("canvas", "sc-minimap__cv");
  walkMapCv.width = 324;
  walkMapCv.height = 304;
  walkMinimap.append(walkMapHead, walkMapCv);

  const drawWalkMinimap = (t = 0) => {
    const ctx = walkMapCv.getContext("2d");
    if (!ctx || !walkWaypoints.length) return;
    const W = walkMapCv.width, H = walkMapCv.height;
    ctx.clearRect(0, 0, W, H);
    const lv0 = (plan?.levels || [])[0];
    const rooms = lv0?.rooms || [];
    const allPts = [];
    for (const r of rooms) for (const v of (r.polygon?.vertices || [])) allPts.push([v.x, v.y]);
    for (const w of walkWaypoints) if (w.pos) allPts.push([w.pos[0], w.pos[2]]);
    if (!allPts.length) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const [x, y] of allPts) {
      if (x < minX) minX = x; if (x > maxX) maxX = x;
      if (y < minY) minY = y; if (y > maxY) maxY = y;
    }
    const pad = 22;
    const sc = Math.min((W - pad * 2) / Math.max(1, maxX - minX), (H - pad * 2) / Math.max(1, maxY - minY));
    const ox = (W - (maxX - minX) * sc) * 0.5 - minX * sc;
    const oy = (H - (maxY - minY) * sc) * 0.5 + maxY * sc;
    const toC = (x, y) => [ox + x * sc, oy - y * sc];

    const idx = Math.min(walkWaypoints.length - 1, Math.round(t * (walkWaypoints.length - 1)));
    const activeTag = (walkWaypoints[idx]?.tag || "").toLowerCase();
    walkMapTag.textContent = (walkWaypoints[idx]?.tag || "GF").slice(0, 12).toUpperCase();

    // Draw rooms
    for (const r of rooms) {
      const verts = r.polygon?.vertices || [];
      if (verts.length < 3) continue;
      const isAct = activeTag && (r.name || r.type || "").toLowerCase().includes(activeTag);
      ctx.beginPath();
      verts.forEach((v, i) => {
        const [px, py] = toC(v.x, v.y);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      });
      ctx.closePath();
      ctx.fillStyle = isAct ? "rgba(233, 196, 123, 0.28)" : "rgba(245, 238, 224, 0.08)";
      ctx.fill();
      ctx.strokeStyle = isAct ? "rgba(233, 196, 123, 0.85)" : "rgba(245, 238, 224, 0.34)";
      ctx.lineWidth = isAct ? 2.2 : 1.3;
      ctx.stroke();
    }

    // Draw dashed walkthrough path
    ctx.save();
    ctx.beginPath();
    walkWaypoints.forEach((w, i) => {
      const [px, py] = toC(w.pos[0], w.pos[2]);
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    });
    ctx.strokeStyle = "rgba(233, 196, 123, 0.72)";
    ctx.lineWidth = 2.0;
    ctx.setLineDash([5, 4]);
    ctx.stroke();
    ctx.restore();

    // Interpolate current camera pos + look heading
    const s = Math.max(0, Math.min(1, t)) * Math.max(0, walkWaypoints.length - 1);
    const i0 = Math.min(walkWaypoints.length - 1, Math.floor(s));
    const i1 = Math.min(walkWaypoints.length - 1, i0 + 1);
    const f = s - i0;
    const p0 = walkWaypoints[i0].pos, p1 = walkWaypoints[i1].pos;
    const l0 = walkWaypoints[i0].look, l1 = walkWaypoints[i1].look;
    const cx = p0[0] + (p1[0] - p0[0]) * f;
    const cy = p0[2] + (p1[2] - p0[2]) * f;
    const lx = l0[0] + (l1[0] - l0[0]) * f;
    const ly = l0[2] + (l1[2] - l0[2]) * f;
    const [mx, my] = toC(cx, cy);
    const [tx, ty] = toC(lx, ly);
    const ang = Math.atan2(ty - my, tx - mx);

    // Vision cone
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(mx, my);
    ctx.arc(mx, my, 34, ang - 0.44, ang + 0.44);
    ctx.closePath();
    const grad = ctx.createRadialGradient(mx, my, 2, mx, my, 34);
    grad.addColorStop(0, "rgba(239, 98, 72, 0.55)");
    grad.addColorStop(1, "rgba(239, 98, 72, 0.0)");
    ctx.fillStyle = grad;
    ctx.fill();
    ctx.restore();

    // Camera dot
    ctx.beginPath();
    ctx.arc(mx, my, 6.2, 0, Math.PI * 2);
    ctx.fillStyle = "#ef6248";
    ctx.fill();
    ctx.lineWidth = 2.2;
    ctx.strokeStyle = "#fff8ee";
    ctx.stroke();
  };

  finaleWrap.append(askCard, summaryCard);
  walkHud.append(walkLoc, walkMinimap, walkChap, walkDock, finaleWrap);

  // ── Bottom Status / Narration Caption ──────────────────────────────────
  const statusPill = el("div", "sc-status");
  statusPill.setAttribute("aria-live", "polite");

  // ── Immersive 360° Room Modal Overlay (matches 00:03–00:05 & 00:11–00:13)
  const modalHud = el("div", "sc-mhud");
  modalHud.hidden = true;

  // Top-left live 360° compass dial
  const compassBox = el("div", "sc-compass");
  const { svg: compSvg, wedge: compWedge } = compassSvg();
  const compRead = el("div", "sc-compass__read");
  const compDeg = el("b", null, "40°");
  compRead.append(compDeg, el("span", null, "OF 360° · LIVE VIEW"));
  compassBox.append(compSvg, compRead);

  // Subtle center-top drag hint
  const dragHint = el("div", "sc-mhint", "Drag to look 360° · Scroll to zoom");

  // Top-right close button
  const mClose = el("button", "sc-mclose");
  mClose.type = "button";
  mClose.setAttribute("aria-label", "Close 360° room view");
  mClose.append(icon("close"));
  mClose.addEventListener("click", () => closeRoom360());

  // Bottom frosted caption bar inside 360° modal
  const mFoot = el("div", "sc-mfoot");
  const mInfo = el("div", "sc-mfoot__info");
  const mEyebrow = el("span", "sc-mfoot__eye", "");
  const mTitleRow = el("div", "sc-mfoot__trow");
  const mTitle = el("h3", "sc-mfoot__title", "");
  const mSub = el("span", "sc-mfoot__sub", "");
  mTitleRow.append(mTitle, mSub);
  mInfo.append(mEyebrow, mTitleRow);

  const mActs = el("div", "sc-mfoot__acts");
  const mPrev = el("button", "sc-mstep", "‹"); mPrev.type = "button"; mPrev.title = "Previous room";
  const mNext = el("button", "sc-mstep", "›"); mNext.type = "button"; mNext.title = "Next room";
  const mMood = el("button", "sc-glass-btn", "Night Glow"); mMood.type = "button";
  const mEdit = el("button", "sc-cta-btn", "Customise Room"); mEdit.type = "button";
  mPrev.addEventListener("click", () => stepRoom360(-1));
  mNext.addEventListener("click", () => stepRoom360(1));
  mMood.addEventListener("click", () => {
    const nextH = state.hour >= 19.0 ? 15.5 : 20.25;
    applyHour(nextH);
    mMood.textContent = state.hour >= 19.0 ? "Daylight" : "Night Glow";
  });
  mEdit.addEventListener("click", () => {
    const rid = state.room360?.room?.id || null;
    closeRoom360(true);
    onOpenInterior?.(rid);
  });
  mActs.append(mPrev, mNext, mMood, mEdit);
  mFoot.append(mInfo, mActs);

  modalHud.append(compassBox, dragHint, mClose, mFoot);

  // ── Pro CAD/BIM Tool Dock (Section Cut · Measure · Schedule · Snapshot — crisp SVG icons)
  const cadDock = el("div", "sc-cad-dock");
  const btnSec = el("button", "sc-cad-btn");
  btnSec.type = "button"; btnSec.title = "Interactive 3D X/Y/Z Section Cut";
  setBtnLabel(btnSec, "section", "Section");
  const btnMeas = el("button", "sc-cad-btn");
  btnMeas.type = "button"; btnMeas.title = "Click any two 3D points to measure distance";
  setBtnLabel(btnMeas, "measure", "Measure");
  const btnSched = el("button", "sc-cad-btn");
  btnSched.type = "button"; btnSched.title = "Live-linked BIM Room Area & Cost Schedule";
  setBtnLabel(btnSched, "schedule", "Schedule");
  const btnSnap = el("button", "sc-cad-btn");
  btnSnap.type = "button"; btnSnap.title = "Download high-res PNG snapshot of current 3D view";
  setBtnLabel(btnSnap, "camera", "Snapshot");
  cadDock.append(btnSec, btnMeas, btnSched, btnSnap);

  // 1) Interactive 3D Section Cut Popover
  const secPop = el("div", "sc-cad-pop");
  secPop.hidden = true;
  const secState = { open: false, axis: "y", frac: 0.55, flip: false };
  const secHead = el("div", "sc-cad-pop__head");
  secHead.append(el("b", null, "3D SECTION CUT"));
  const secRead = el("span", "sc-cad-pop__val", "Off");
  secHead.append(secRead);
  const secAxes = el("div", "sc-cad-seg");
  const secAxisBtns = {};
  for (const [ax, lbl] of [["y", "Y · Floor"], ["x", "X · Width"], ["z", "Z · Depth"]]) {
    const b = el("button", `sc-cad-seg__btn${ax === "y" ? " is-active" : ""}`, lbl);
    b.type = "button";
    b.addEventListener("click", () => {
      secState.axis = ax;
      for (const [k, btn] of Object.entries(secAxisBtns)) btn.classList.toggle("is-active", k === ax);
      applySection();
    });
    secAxisBtns[ax] = b;
    secAxes.append(b);
  }
  const secRange = el("input", "sc-cad-range");
  secRange.type = "range"; secRange.min = "0.05"; secRange.max = "0.95"; secRange.step = "0.01"; secRange.value = String(secState.frac);
  const secActs = el("div", "sc-cad-pop__acts");
  const secFlip = el("button", "sc-cad-mini"); secFlip.type = "button"; setBtnLabel(secFlip, "flip", "Flip");
  const secOff = el("button", "sc-cad-mini", "Reset"); secOff.type = "button";
  secActs.append(secFlip, secOff);
  secPop.append(secHead, secAxes, secRange, secActs);

  // 2) Interactive 3D Tape Measure Readout Pill
  const measPop = el("div", "sc-cad-pop sc-cad-pop--meas");
  measPop.hidden = true;
  const measVal = el("b", "sc-meas-val", "Click 2 points on the 3D model");
  const measSub = el("span", "sc-meas-sub", "Orbit freely; quick-click any wall, floor, or yard point");
  const measClear = el("button", "sc-cad-mini", "Clear"); measClear.type = "button";
  measPop.append(measVal, measSub, measClear);

  // 3) Live-Linked BIM Area & Cost Schedule Drawer
  const schedDrawer = el("aside", "sc-sched");
  schedDrawer.hidden = true;
  schedDrawer.setAttribute("aria-label", "Live BIM Area & Cost Schedule");
  let schedUnit = "ft";
  let schedFloor = "all";
  const renderSchedule = () => {
    schedDrawer.innerHTML = "";
    const hd = el("div", "sc-sched__head");
    const hdL = el("div");
    hdL.append(el("b", null, "AREA & ROOM SCHEDULE"), el("span", "sc-sched__sub", `${schemeName} · Live-linked to 3D`));
    const hdR = el("div", "sc-sched__acts");
    const uBtn = el("button", "sc-cad-mini", schedUnit === "ft" ? "ft / sq ft" : "m / m²");
    uBtn.type = "button";
    uBtn.addEventListener("click", () => { schedUnit = schedUnit === "ft" ? "m" : "ft"; renderSchedule(); });
    const csvBtn = el("button", "sc-cad-mini");
    csvBtn.type = "button";
    setBtnLabel(csvBtn, "download", "CSV");
    csvBtn.addEventListener("click", () => {
      const rows = [["Floor", "Room", "Type", "Width (m)", "Depth (m)", "Area (m2)", "Area (sq ft)"]];
      for (const lv of levelsData) {
        for (const r of lv.rooms) {
          rows.push([lv.code, r.label, r.type, r.w.toFixed(2), r.d.toFixed(2), r.area.toFixed(2), (r.area * 10.7639).toFixed(1)]);
        }
      }
      const csv = rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
      const blob = new Blob([csv], { type: "text/csv" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `atri-arch-${schemeName.toLowerCase().replace(/\s+/g, "-")}-schedule.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
      toast?.("Exported room schedule CSV.");
    });
    const xBtn = el("button", "sc-cad-mini");
    xBtn.type = "button";
    xBtn.setAttribute("aria-label", "Close schedule");
    setBtnLabel(xBtn, "close", "");
    xBtn.addEventListener("click", () => { schedDrawer.hidden = true; btnSched.classList.remove("is-active"); });
    hdR.append(uBtn, csvBtn, xBtn);
    hd.append(hdL, hdR);

    const plotArea = Number(plan?.site?.plot_area) || (siteW * siteD) || 0;
    const fpArea = Number(plan?.footprint_area) || levelsData[0]?.area || 0;
    const covPct = plotArea > 0 ? `${Math.round((fpArea / plotArea) * 100)}%` : "—";
    const fmtA = (m2) => schedUnit === "ft" ? `${Math.round(m2 * 10.7639).toLocaleString()} sq ft` : `${m2.toFixed(1)} m²`;
    const fmtD = (w, d) => schedUnit === "ft" ? `${(w * 3.28084).toFixed(1)} × ${(d * 3.28084).toFixed(1)} ft` : `${w.toFixed(1)} × ${d.toFixed(1)} m`;

    const kpis = el("div", "sc-sched__kpis");
    kpis.append(
      el("div", "sc-sched__kpi", null),
    );
    kpis.innerHTML = `
      <div class="sc-sched__kpi"><span>Total Built</span><b>${fmtA(builtArea)}</b></div>
      <div class="sc-sched__kpi"><span>Coverage</span><b>${covPct}</b></div>
      <div class="sc-sched__kpi"><span>Estimate</span><b>${planStats.cost || "—"}</b></div>
    `;

    const tabs = el("div", "sc-sched__tabs");
    for (const [fk, fl] of [["all", "All Floors"], ...levelsData.map((l) => [String(l.index), l.code])]) {
      const tb = el("button", `sc-cad-mini${schedFloor === fk ? " is-active" : ""}`, fl);
      tb.type = "button";
      tb.addEventListener("click", () => { schedFloor = fk; renderSchedule(); });
      tabs.append(tb);
    }

    const list = el("div", "sc-sched__list");
    const visibleLevels = schedFloor === "all" ? levelsData : levelsData.filter((l) => String(l.index) === schedFloor);
    for (const lv of visibleLevels) {
      const grp = el("div", "sc-sched__grp", `${lv.name} · ${fmtA(lv.area)}`);
      list.append(grp);
      for (const r of lv.rooms) {
        const row = el("button", "sc-sched__row");
        row.type = "button";
        row.title = `Click to inspect ${r.label} in 3D`;
        row.innerHTML = `
          <span class="sc-sched__rn"><b>${r.label}</b><i>${fmtD(r.w, r.d)}</i></span>
          <span class="sc-sched__ra">${fmtA(r.area)}</span>
        `;
        row.addEventListener("click", async () => {
          schedDrawer.hidden = true;
          btnSched.classList.remove("is-active");
          await setMode("cutaway", lv.index);
          openRoom360(r);
        });
        list.append(row);
      }
    }
    schedDrawer.append(hd, kpis, tabs, list);
  };

  // ── Architectural Section Cutaway ("Dollhouse") Floating Control Bar ───
  const cutBar = el("div", "sc-cutbar");
  cutBar.hidden = true;
  const dhState = { side: "auto", depth: 0.09, hideRoof: true };
  const dhSides = el("div", "sc-cutbar__sides");
  const dhSideBtns = {};
  for (const [sk, slbl] of [["right", "Right"], ["front", "Front"], ["left", "Left"], ["back", "Back"]]) {
    const b = el("button", "sc-cutbar__btn", slbl);
    b.type = "button";
    b.addEventListener("click", () => {
      dhState.side = sk;
      for (const [k, btn] of Object.entries(dhSideBtns)) btn.classList.toggle("is-active", k === sk);
      const res = viewer.updateDollhouseCutaway(dhState.side, dhState.depth, dhState.hideRoof, true, false);
      if (res) statusPill.textContent = `Architectural Cutaway · ${slbl} wall sliced (${res.cutMeters.toFixed(1)} m) · Drag to orbit`;
    });
    dhSideBtns[sk] = b;
    dhSides.append(b);
  }
  const dhDepthWrap = el("label", "sc-cutbar__depth");
  const dhDepthTxt = el("span", null, "Slice 9%");
  const dhDepthInput = el("input", "sc-cad-range");
  dhDepthInput.type = "range";
  dhDepthInput.min = "0.04";
  dhDepthInput.max = "0.70";
  dhDepthInput.step = "0.01";
  dhDepthInput.value = String(dhState.depth);
  dhDepthInput.setAttribute("aria-label", "Cutaway slice depth");
  dhDepthInput.addEventListener("input", () => {
    dhState.depth = parseFloat(dhDepthInput.value);
    dhDepthTxt.textContent = `Slice ${Math.round(dhState.depth * 100)}%`;
    const res = viewer.updateDollhouseCutaway(dhState.side === "auto" ? "right" : dhState.side, dhState.depth, dhState.hideRoof, false, true);
    if (res) statusPill.textContent = `Architectural Cutaway · ${res.cutMeters.toFixed(1)} m deep · All ${levelsData.length} floors visible`;
  });
  dhDepthWrap.append(dhDepthTxt, dhDepthInput);

  const dhRoofBtn = el("button", "sc-cutbar__btn is-active", "Roof Off");
  dhRoofBtn.type = "button";
  dhRoofBtn.title = "Toggle roof visibility in cutaway view";
  dhRoofBtn.addEventListener("click", () => {
    dhState.hideRoof = !dhState.hideRoof;
    dhRoofBtn.textContent = dhState.hideRoof ? "Roof Off" : "Roof On";
    dhRoofBtn.classList.toggle("is-active", dhState.hideRoof);
    viewer.updateDollhouseCutaway(dhState.side === "auto" ? "right" : dhState.side, dhState.depth, dhState.hideRoof, false, true);
  });
  cutBar.append(dhSides, dhDepthWrap, dhRoofBtn);

  root.append(blurBg, canvasWrap, topBar, floorPick, timeWrap, cutBar, cadDock, secPop, measPop, schedDrawer, arrivalStrip, walkHud, statusPill, modalHud);
  container.append(root);

  // ── Mount Three.js Viewer3D in Showcase Mode ───────────────────────────
  const viewer = new Viewer3D(canvasWrap, { daylight: true, showcase: true });
  let unsubFrame = null;
  let hotspotEls = [];

  const updateTimeBubble = () => {
    const pct = (state.hour - 6.5) / (21.5 - 6.5);
    timeBubble.textContent = fmtHour(state.hour);
    timeBubble.style.left = `calc(${(pct * 100).toFixed(1)}% * 0.72 + 14%)`;
  };

  const applyHour = (h) => {
    state.hour = Math.max(6.5, Math.min(21.5, Number(h) || 17.25));
    timeInput.value = String(state.hour);
    updateTimeBubble();
    viewer.setTimeOfDay(state.hour);
    mMood.textContent = state.hour >= 19.0 ? "Daylight" : "Night Glow";
  };

  timeInput.addEventListener("input", () => applyHour(parseFloat(timeInput.value)));
  sunBtn.addEventListener("click", () => applyHour(13.0));
  moonBtn.addEventListener("click", () => applyHour(20.5));
  timeBubble.addEventListener("click", () => applyHour(17.25));

  // Build "Choose a floor" dropdown items
  const drawFloorMenu = () => {
    floorMenu.innerHTML = "";
    for (const lv of [...levelsData].reverse()) {
      const active = (state.mode === "cutaway" || state.mode === "vastu") && state.floor === lv.index;
      const b = el("button", `sc-fitem${active ? " is-active" : ""}`);
      b.type = "button";
      const left = el("div", "sc-fitem__l");
      left.append(el("b", null, lv.name), el("span", null, `${Math.round(lv.area)} m² · ${lv.hotspots.length} spaces`));
      b.append(left, el("i", "sc-fitem__code", lv.code));
      b.addEventListener("pointerenter", () => { if (state.mode === "exterior") viewer.highlightLevel(lv.index); });
      b.addEventListener("pointerleave", () => { if (state.mode === "exterior") viewer.highlightLevel(null); });
      b.addEventListener("click", () => {
        state.dropdownOpen = false;
        floorMenu.hidden = true;
        floorBtn.setAttribute("aria-expanded", "false");
        setMode(state.mode === "vastu" ? "vastu" : "cutaway", lv.index);
      });
      floorMenu.append(b);
    }
    const extBtn = el("button", `sc-fitem${state.mode === "exterior" ? " is-active" : ""}`);
    extBtn.type = "button";
    const elL = el("div", "sc-fitem__l");
    elL.append(el("b", null, "Full Exterior"), el("span", null, "Whole house & landscaped site"));
    extBtn.append(elL, el("i", "sc-fitem__code", "EXT"));
    extBtn.addEventListener("click", () => {
      state.dropdownOpen = false;
      floorMenu.hidden = true;
      floorBtn.setAttribute("aria-expanded", "false");
      setMode("exterior", 0);
    });
    floorMenu.append(extBtn);

    if (state.mode === "exterior") floorBtnCode.textContent = "EXT";
    else if (state.mode === "arrival") floorBtnCode.textContent = "ARR";
    else floorBtnCode.textContent = levelsData[state.floor]?.code || "GF";
  };

  // Build Arrival viewpoint tour strip (matches 00:16–00:17)
  const ARRIVAL_VIEWS = [
    ["entrance", "01", "Entrance", "Main facade & portico"],
    ["garden", "02", "Garden & Lawn", "Landscaped yard & footpaths"],
    ["rear", "03", "Rear Elevation", "Backyard & outdoor living"],
    ["side", "04", "Side Perspective", "Massing & glazing rhythm"],
    ["aerial", "05", "Aerial Estate", "Full plot & roof view"],
  ];

  const drawArrivalStrip = () => {
    arrivalStrip.innerHTML = "";
    const head = el("div", "sc-arrival__head");
    head.append(
      el("b", null, "Arrival"),
      el("span", null, `${schemeName} · ${loc || "Curated exterior tour"}`),
    );
    const cards = el("div", "sc-arrival__cards");
    for (const [key, num, title, sub] of ARRIVAL_VIEWS) {
      const b = el("button", `sc-acard${state.arrivalView === key ? " is-active" : ""}`);
      b.type = "button";
      b.append(
        el("span", "sc-acard__num", num),
        el("b", "sc-acard__t", title),
        el("small", "sc-acard__s", sub),
      );
      b.addEventListener("click", () => {
        state.arrivalView = key;
        viewer.flyToViewpoint(key, roadVec, false);
        drawArrivalStrip();
      });
      cards.append(b);
    }
    arrivalStrip.append(head, cards);
  };

  // Build numbered room hotspots (`01`, `02`, `03`...) for active cutaway floor
  const buildHotspots = () => {
    hotspotLayer.innerHTML = "";
    hotspotEls = [];
    if (state.mode !== "cutaway" || state.room360) return;
    const lv = levelsData[state.floor];
    if (!lv) return;
    lv.hotspots.forEach((rm, idx) => {
      const num = pad2(idx + 1);
      const btn = el("button", "sc-pin");
      btn.type = "button";
      btn.setAttribute("aria-label", `Inspect ${rm.label} in 360 degrees`);
      const badge = el("span", "sc-pin__num", num);
      const tip = el("span", "sc-pin__tip");
      tip.append(
        el("b", null, rm.label),
        el("small", null, `${rm.area.toFixed(1)} m² · 360° ↗`),
      );
      btn.append(badge, tip);
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openRoom360(rm, idx, lv.hotspots);
      });
      hotspotLayer.append(btn);
      hotspotEls.push({ btn, rm });
    });
  };

  const syncHotspots = () => {
    if (!hotspotEls.length || state.mode !== "cutaway" || state.room360) return;
    const W = canvasWrap.clientWidth, H = canvasWrap.clientHeight;
    for (const { btn, rm } of hotspotEls) {
      const p = viewer.projectPlanPoint(rm.cx, rm.cy, rm.level, 1.35);
      if (!p || !p.visible || p.x < 24 || p.x > W - 24 || p.y < 64 || p.y > H - 56) {
        btn.style.opacity = "0";
        btn.style.pointerEvents = "none";
      } else {
        btn.style.opacity = "1";
        btn.style.pointerEvents = "auto";
        btn.style.transform = `translate(${p.x.toFixed(1)}px, ${p.y.toFixed(1)}px) translate(-50%, -50%)`;
      }
    }
  };

  // ── 360° Room Modal Open / Step / Close ────────────────────────────────
  const renderRoomModalMeta = () => {
    const cur360 = state.room360;
    if (!cur360) return;
    const { room, index, list } = cur360;
    const lv = levelsData[room.level] || levelsData[0];
    const inMeta = state.interiorsByRoom.get(room.id);
    mEyebrow.textContent = `${lv.name.toUpperCase()} · ROOM ${pad2(index + 1)} OF ${pad2(list.length)}`;
    mTitle.textContent = room.label;
    const dims = `${room.w.toFixed(1)} × ${room.d.toFixed(1)} m (${room.area.toFixed(1)} m²)`;
    mSub.textContent = inMeta
      ? `${dims} · ${inMeta.theme}${inMeta.pieces ? ` · ${inMeta.pieces} pieces` : ""}`
      : dims;
    mPrev.disabled = list.length <= 1;
    mNext.disabled = list.length <= 1;
  };

  const openRoom360 = (room, index, list) => {
    // Capture instant blurred backdrop from the cutaway before framing the modal!
    if (!state.room360) {
      const snap = viewer.snapshotDataUrl();
      if (snap) blurBg.src = snap;
    }
    state.room360 = { room, index, list };
    root.classList.add("is-room360");
    hotspotLayer.innerHTML = "";
    hotspotEls = [];
    modalHud.hidden = false;
    dragHint.classList.remove("is-gone");
    renderRoomModalMeta();

    // Let layout settle into modal bounds, then resize WebGL & launch 360° eye-level cam!
    requestAnimationFrame(() => {
      viewer.resize();
      viewer.enterRoom360(room.box, room.level, {
        onAzimuth: (deg) => {
          compDeg.textContent = `${deg}°`;
          compWedge.setAttribute("transform", `rotate(${deg} 22 22)`);
        },
      });
    });
  };

  const stepRoom360 = (delta) => {
    if (!state.room360) return;
    const { index, list } = state.room360;
    const nextIdx = (index + delta + list.length) % list.length;
    openRoom360(list[nextIdx], nextIdx, list);
  };

  const closeRoom360 = (silent = false) => {
    if (!state.room360) return;
    state.room360 = null;
    root.classList.remove("is-room360");
    modalHud.hidden = true;
    viewer.exitRoom360();
    requestAnimationFrame(() => {
      viewer.resize();
      if (!silent) {
        if (state.mode === "dollhouse") {
          viewer.enterDollhouseCutaway(dhState.side, dhState.depth, dhState.hideRoof, true);
        } else {
          buildHotspots();
        }
      }
    });
  };

  canvasWrap.addEventListener("pointerdown", () => {
    if (state.room360) dragHint.classList.add("is-gone");
  });

  // Keyboard shortcuts (`Escape` closes modal, `←`/`→` steps rooms in 360° view)
  const onKeyDown = (e) => {
    if (disposed) return;
    if (e.key === "Escape") {
      if (state.room360) closeRoom360();
      else if (state.dropdownOpen) { state.dropdownOpen = false; floorMenu.hidden = true; }
    } else if (state.room360 && e.key === "ArrowRight") {
      stepRoom360(1);
    } else if (state.room360 && e.key === "ArrowLeft") {
      stepRoom360(-1);
    }
  };
  document.addEventListener("keydown", onKeyDown);

  const onDocClick = (e) => {
    if (state.dropdownOpen && !floorPick.contains(e.target)) {
      state.dropdownOpen = false;
      floorMenu.hidden = true;
      floorBtn.setAttribute("aria-expanded", "false");
    }
  };
  document.addEventListener("click", onDocClick);

  // ── Choreographed Scroll Walkthrough Path (Street -> Gate -> Open Doors -> Rooms -> Lawn -> Finale)
  let walkWaypoints = [];
  let walkAuto = false;
  let lastChapIdx = -1;

  const buildWalkthroughWaypoints = () => {
    const plotW = siteW || 12;
    const plotD = siteD || 18;
    const cx = plotW / 2, cy = plotD / 2;
    let nx = roadVec[0], ny = roadVec[1];
    if (Math.abs(nx) >= Math.abs(ny)) { nx = nx >= 0 ? 1 : -1; ny = 0; }
    else { nx = 0; ny = ny >= 0 ? 1 : -1; }
    const tx = -ny, ty = nx;
    const halfOut = Math.abs(nx) > 0.5 ? plotW / 2 : plotD / 2;
    const halfAlong = Math.abs(tx) > 0.5 ? plotW / 2 : plotD / 2;
    const pt = (along, out) => [cx + tx * along + nx * (halfOut + out), cy + ty * along + ny * (halfOut + out)];

    const gLevel = (plan?.levels || [])[0];
    const gRooms = levelsData[0]?.rooms || [];
    const byId = new Map(gRooms.map((r) => [r.id, r]));
    const findR = (...types) => gRooms.find((r) => types.includes(r.type));
    const foyer = findR("foyer", "verandah");
    const living = findR("living", "drawing") || levelsData[0]?.hotspots[0];
    const dining = findR("dining");
    const kitchen = findR("kitchen");
    const extra = findR("family", "master_bedroom", "bedroom", "guest_bedroom");
    const floorY = 0.45;
    const eyeH = floorY + 1.48;
    const inB = (val, lo, hi, pad = 0.48) => (lo + pad < hi - pad ? Math.max(lo + pad, Math.min(hi - pad, val)) : (lo + hi) / 2);

    // Extract actual doorway positions AND wall normals from Ground Floor walls so the
    // camera passes straight through every open doorway gap without clipping jambs or walls!
    const doorAdj = new Map(); // roomId -> [{ to, x, y, nx, ny, width }]
    const addEdge = (a, b, info) => {
      if (!doorAdj.has(a)) doorAdj.set(a, []);
      doorAdj.get(a).push({ to: b, ...info });
    };
    const extDoors = [];
    for (const w of gLevel?.walls || []) {
      const s = Array.isArray(w.start) ? { x: w.start[0], y: w.start[1] } : w.start;
      const e = Array.isArray(w.end) ? { x: w.end[0], y: w.end[1] } : w.end;
      const wx = e.x - s.x, wy = e.y - s.y;
      const wlen = Math.hypot(wx, wy) || 1;
      const wnx = -wy / wlen, wny = wx / wlen;
      for (const o of w.openings || []) {
        const kStr = String(o.kind || "").toLowerCase();
        if (!kStr.includes("door") && !kStr.includes("arch") && !kStr.includes("open")) continue;
        const pos = Number(o.position ?? 0.5);
        const mx = s.x + wx * pos;
        const my = s.y + wy * pos;
        const width = Number(o.width || 0.9);
        const conn = o.connects || [];
        if (conn.length === 2) {
          addEdge(conn[0], conn[1], { x: mx, y: my, nx: wnx, ny: wny, width });
          addEdge(conn[1], conn[0], { x: mx, y: my, nx: wnx, ny: wny, width });
        } else {
          extDoors.push({ x: mx, y: my, nx: wnx, ny: wny, width, rooms: w.rooms || [] });
        }
      }
    }
    const frontDoor = extDoors.sort((a, b) => (
      ((b.x - cx) * nx + (b.y - cy) * ny + b.width * 2) - ((a.x - cx) * nx + (a.y - cy) * ny + a.width * 2)
    ))[0] || null;

    // BFS shortest path through REAL doorways between any two ground-floor rooms
    const findDoorPath = (fromId, toId) => {
      if (!fromId || !toId || fromId === toId) return [];
      const q = [[fromId, []]];
      const seen = new Set([fromId]);
      while (q.length) {
        const [cur, edges] = q.shift();
        for (const ed of doorAdj.get(cur) || []) {
          if (seen.has(ed.to)) continue;
          const nextEdges = [...edges, { from: cur, ...ed }];
          if (ed.to === toId) return nextEdges;
          seen.add(ed.to);
          q.push([ed.to, nextEdges]);
        }
      }
      return [];
    };

    // Start at the actual front-door room so entry is 100% physically aligned
    const entryRoom = (frontDoor && frontDoor.rooms.map((id) => byId.get(id)).find(Boolean))
      || findR("foyer", "verandah", "living", "drawing")
      || living;
    const entryX = frontDoor ? frontDoor.x : (entryRoom ? entryRoom.cx : cx);
    const entryY = frontDoor ? frontDoor.y : (entryRoom ? entryRoom.cy : cy);

    // Build a full realistic room tour covering ALL key ground-floor habitable rooms!
    const SKIP_TOUR = new Set(["shaft", "staircase", "corridor", "lobby", "store", "utility", "toilet", "powder", "bathroom"]);
    const tourOrder = ["foyer", "living", "drawing", "dining", "family", "kitchen", "puja", "master_bedroom", "guest_bedroom", "bedroom", "study", "home_office"];
    const tourRooms = [];
    const seenIds = new Set();
    const pushRoom = (r) => {
      if (!r || seenIds.has(r.id) || SKIP_TOUR.has(r.type)) return;
      seenIds.add(r.id);
      tourRooms.push(r);
    };
    pushRoom(entryRoom);
    for (const tp of tourOrder) {
      for (const r of gRooms) {
        if (r.type === tp) pushRoom(r);
      }
    }
    const maxStops = Math.min(7, tourRooms.length);
    const stops = tourRooms.slice(0, maxStops);

    // Oriented doorway crossing: guarantees the Catmull-Rom spline goes STRAIGHT through the open door gap!
    const pushDoorCrossing = (wps, fromRm, toRm, edge, labelTag, titleText) => {
      let dnx = edge.nx, dny = edge.ny;
      if (toRm && ((toRm.cx - edge.x) * dnx + (toRm.cy - edge.y) * dny) < 0) {
        dnx = -dnx; dny = -dny;
      } else if (fromRm && ((edge.x - fromRm.cx) * dnx + (edge.y - fromRm.cy) * dny) < 0) {
        dnx = -dnx; dny = -dny;
      }
      const preX = fromRm ? inB(edge.x - dnx * 0.72, fromRm.box.x0, fromRm.box.x1, 0.38) : edge.x - dnx * 0.75;
      const preY = fromRm ? inB(edge.y - dny * 0.72, fromRm.box.y0, fromRm.box.y1, 0.38) : edge.y - dny * 0.75;
      const postX = toRm ? inB(edge.x + dnx * 0.65, toRm.box.x0, toRm.box.x1, 0.42) : edge.x + dnx * 0.65;
      const postY = toRm ? inB(edge.y + dny * 0.65, toRm.box.y0, toRm.box.y1, 0.42) : edge.y + dny * 0.65;
      const aimX = toRm ? toRm.cx : edge.x + dnx * 2.2;
      const aimY = toRm ? toRm.cy : edge.y + dny * 2.2;
      wps.push({
        tag: labelTag,
        eyebrow: `OPENING DOOR · ${titleText.toUpperCase()}`,
        title: titleText,
        sub: "Stepping cleanly through the open doorway",
        prompt: `Passing into ${titleText}`,
        pos: [preX, eyeH, preY],
        look: [aimX, eyeH - 0.12, aimY],
        indoor: true,
        slow: true,
      });
      wps.push({
        tag: labelTag,
        eyebrow: `ENTERING ${titleText.toUpperCase()}`,
        title: titleText,
        sub: "Passing straight through the doorway gap",
        prompt: `Entering ${titleText}`,
        pos: [edge.x, eyeH, edge.y],
        look: [aimX, eyeH - 0.12, aimY],
        indoor: true,
        slow: true,
      });
      return { postX, postY, dnx, dny };
    };

    // Architectural room-by-room spoken narration script tailored to each real space!
    const ROAD_FULL = { N: "north", NE: "north-east", E: "east", SE: "south-east", S: "south", SW: "south-west", W: "west", NW: "north-west" };
    const roadWord = ROAD_FULL[roadCode] || "north";
    const builtSqft = Math.round(builtArea * 10.7639).toLocaleString();
    const describeRoom = (rm, floorTitle) => {
      const wFt = Math.round(rm.w * 3.28084), dFt = Math.round(rm.d * 3.28084);
      const sqFt = Math.round(rm.area * 10.7639);
      const meta = state.interiorsByRoom.get(rm.id);
      const themeNote = meta?.theme ? ` Finished in ${meta.theme}.` : "";
      const t = rm.type;
      if (t === "foyer" || t === "verandah") return `You enter through the ${rm.label}, a ${wFt} by ${dFt} foot arrival space that transitions cleanly into the main living hall.`;
      if (t === "living" || t === "drawing") return `Here is the ${rm.label} on the ${floorTitle}, spanning ${wFt} by ${dFt} feet, about ${sqFt} square feet, with a dedicated media wall facing the main seating group and natural daylight.${themeNote}`;
      if (t === "dining") return `Moving into the ${rm.label}, ${wFt} by ${dFt} feet, opening through wide cased archways between the living room and kitchen for easy everyday entertaining.${themeNote}`;
      if (t === "kitchen") return `The ${rm.label} spans ${wFt} by ${dFt} feet with an ergonomic modular counter run, clear work aisles, and natural ventilation.${themeNote}`;
      if (t === "family") return `The ${rm.label} on the ${floorTitle} offers ${sqFt} square feet of relaxed family lounge space connecting the surrounding bedrooms.${themeNote}`;
      if (t === "puja") return `A quiet ${rm.label} of ${sqFt} square feet, tucked thoughtfully off the main circulation.`;
      if (t === "master_bedroom") return `Welcome to the ${rm.label} on the ${floorTitle}, a generous ${wFt} by ${dFt} foot private suite with its own wardrobe wall, natural light, and attached bath.${themeNote}`;
      if (t.includes("bedroom")) return `This ${rm.label} on the ${floorTitle} measures ${wFt} by ${dFt} feet, about ${sqFt} square feet, proportioned for a full bed, wardrobe, and study desk.${themeNote}`;
      if (t === "study" || t === "home_office") return `The ${rm.label} provides ${sqFt} square feet of quiet workspace positioned for glare-free natural daylight.`;
      if (t === "home_theatre") return `The dedicated ${rm.label} offers ${sqFt} square feet for private screenings and acoustic comfort.`;
      return `Now viewing the ${rm.label} on the ${floorTitle}, measuring ${wFt} by ${dFt} feet.${themeNote}`;
    };

    // Full-room panoramic sweep (works on ANY floor level yBase!): enters cleanly, sweeps wide -42° -> 0° -> +42°!
    const pushRoomSweep = (wps, rm, entryInfo, yEye = eyeH, floorTitle = "Ground Floor") => {
      const tag = rm.level > 0 ? `L${rm.level} ${rm.label.split(" ")[0]}` : rm.label.split(" ")[0];
      const inMeta = state.interiorsByRoom.get(rm.id);
      const wFt = (rm.w * 3.28084).toFixed(0), dFt = (rm.d * 3.28084).toFixed(0);
      const subText = inMeta ? `${wFt}×${dFt} ft (${rm.area.toFixed(0)} m²) · ${inMeta.theme}` : `${wFt}×${dFt} ft · ${rm.area.toFixed(1)} m²`;
      const narText = describeRoom(rm, floorTitle);
      const isCompact = rm.area < 7.5 || rm.type === "foyer" || rm.type === "puja";

      let baseX, baseY, fwdX, fwdY;
      if (entryInfo) {
        baseX = inB(entryInfo.postX, rm.box.x0, rm.box.x1, 0.52);
        baseY = inB(entryInfo.postY, rm.box.y0, rm.box.y1, 0.52);
        fwdX = entryInfo.dnx; fwdY = entryInfo.dny;
      } else {
        const sx = rm.cx < cx ? -1 : 1, sy = rm.cy < cy ? -1 : 1;
        baseX = inB(rm.cx - sx * Math.min(1.25, rm.w * 0.34), rm.box.x0, rm.box.x1, 0.52);
        baseY = inB(rm.cy - sy * Math.min(1.25, rm.d * 0.34), rm.box.y0, rm.box.y1, 0.52);
        const dx = rm.cx - baseX, dy = rm.cy - baseY, m = Math.hypot(dx, dy) || 1;
        fwdX = dx / m; fwdY = dy / m;
      }
      const rotVec = (vx, vy, deg) => {
        const r = (deg * Math.PI) / 180, c = Math.cos(r), s = Math.sin(r);
        return [vx * c - vy * s, vx * s + vy * c];
      };
      const lookDist = Math.max(2.2, Math.min(rm.w, rm.d) * 0.95);
      const [l1x, l1y] = rotVec(fwdX, fwdY, -40);
      const [l2x, l2y] = rotVec(fwdX, fwdY, 40);
      const eyb = `${floorTitle.toUpperCase()} · ${Math.round(rm.area * 10.7639)} SQ FT`;

      if (isCompact) {
        wps.push({
          tag, eyebrow: eyb, title: rm.label, sub: subText, narrate: narText,
          prompt: `Touring ${rm.label}`,
          pos: [baseX, yEye, baseY],
          look: [rm.cx, yEye - 0.14, rm.cy],
          indoor: true, slow: true, sweep: true,
        });
        return;
      }
      const driftX = -fwdY * Math.min(0.36, rm.w * 0.12);
      const driftY = fwdX * Math.min(0.36, rm.d * 0.12);
      wps.push({
        tag, eyebrow: eyb, title: rm.label, sub: subText, narrate: narText,
        prompt: `Entering ${rm.label}`,
        pos: [inB(baseX - driftX, rm.box.x0, rm.box.x1, 0.48), yEye, inB(baseY - driftY, rm.box.y0, rm.box.y1, 0.48)],
        look: [baseX + l1x * lookDist, yEye - 0.16, baseY + l1y * lookDist],
        indoor: true, sweep: true,
      });
      wps.push({
        tag, eyebrow: eyb, title: rm.label, sub: subText, narrate: narText,
        prompt: `${rm.label} · Wide view`,
        pos: [inB(baseX + fwdX * Math.min(0.48, rm.w * 0.15), rm.box.x0, rm.box.x1, 0.48), yEye, inB(baseY + fwdY * Math.min(0.48, rm.d * 0.15), rm.box.y0, rm.box.y1, 0.48)],
        look: [rm.cx, yEye - 0.14, rm.cy],
        indoor: true, sweep: true,
      });
      wps.push({
        tag, eyebrow: eyb, title: rm.label, sub: subText, narrate: narText,
        prompt: `${rm.label} · Opposite elevation`,
        pos: [inB(baseX + driftX, rm.box.x0, rm.box.x1, 0.48), yEye, inB(baseY + driftY, rm.box.y0, rm.box.y1, 0.48)],
        look: [baseX + l2x * lookDist, yEye - 0.16, baseY + l2y * lookDist],
        indoor: true, sweep: true,
      });
    };

    const [stX, stY] = pt(-Math.min(11, halfAlong + 3.0), 4.8);
    const [midStX, midStY] = pt(0, 4.5);
    const [porchX, porchY] = [entryX + nx * 1.95, entryY + ny * 1.95];
    const [heroX, heroY] = pt(halfAlong * 0.72, 6.2);

    const wps = [
      {
        tag: "Street",
        eyebrow: "RESIDENTIAL APPROACH",
        title: `${schemeName} Exterior`,
        sub: `${Math.round(plotW * 3.281)}×${Math.round(plotD * 3.281)} ft ${roadWord}-facing plot · ${builtSqft} sq ft`,
        narrate: `Welcome to ${schemeName}. This ${levelsData.length}-storey residence sits on a ${Math.round(plotW * 3.281)} by ${Math.round(plotD * 3.281)} foot ${roadWord}-facing plot with ${builtSqft} square feet of built-up area.`,
        prompt: "Street approach",
        pos: [stX, 1.85, stY],
        look: [cx + nx * (halfOut * 0.35), 2.8, cy + ny * (halfOut * 0.35)],
        indoor: false,
      },
      {
        tag: "Facade",
        eyebrow: "STREET ELEVATION · ENTRANCE",
        title: "Front Elevation & Gate",
        sub: `${levelsData.length} ${levelsData.length === 1 ? "Storey" : "Storeys"} · Front entry & setback`,
        narrate: `Approaching the main elevation, the facade balances natural shading, crisp proportions, and a sheltered entry portico.`,
        prompt: "Approaching entrance",
        pos: [midStX, 2.0, midStY],
        look: [entryX, 2.5, entryY],
        indoor: false,
      },
      {
        tag: "Entry",
        eyebrow: "MAIN ENTRANCE",
        title: "Threshold",
        sub: "Stepping inside the home",
        narrate: `Stepping through the main doorway into the ground floor.`,
        prompt: "Entering home",
        pos: [porchX, eyeH + 0.06, porchY],
        look: [entryX - nx * 2.4, eyeH - 0.08, entryY - ny * 2.4],
        indoor: false, slow: true,
      },
      {
        tag: "Entry",
        eyebrow: "GROUND FLOOR ENTRY",
        title: "Inside the Threshold",
        sub: "Gliding through the front doorway",
        narrate: `Stepping through the main doorway into the ground floor.`,
        prompt: "Stepping inside",
        pos: [entryX, eyeH, entryY],
        look: [entryRoom ? entryRoom.cx : entryX - nx * 2.4, eyeH - 0.12, entryRoom ? entryRoom.cy : entryY - ny * 2.4],
        indoor: true, slow: true,
      },
    ];

    let curRoom = entryRoom;
    let lastEntryInfo = frontDoor ? { postX: entryX - nx * 0.8, postY: entryY - ny * 0.8, dnx: -nx, dny: -ny } : null;
    if (curRoom) pushRoomSweep(wps, curRoom, lastEntryInfo, eyeH, "Ground Floor");

    for (let i = 1; i < stops.length; i++) {
      const target = stops[i];
      const edges = findDoorPath(curRoom?.id, target.id);
      if (edges.length) {
        let entryInfo = null;
        for (const ed of edges) {
          const fromRm = byId.get(ed.from);
          const toRm = byId.get(ed.to);
          const tag = toRm ? toRm.label.split(" ")[0] : target.label.split(" ")[0];
          const tname = toRm ? toRm.label : target.label;
          entryInfo = pushDoorCrossing(wps, fromRm, toRm, ed, tag, tname);
        }
        pushRoomSweep(wps, target, entryInfo, eyeH, "Ground Floor");
      } else {
        pushRoomSweep(wps, target, null, eyeH, "Ground Floor");
      }
      curRoom = target;
    }

    // Tour Upper Floors (Level 1 & Level 2) so Master Suite & Upper Lounge are showcased too!
    const upperOrder = ["family", "master_bedroom", "bedroom", "study", "home_theatre"];
    for (let li = 1; li < levelsData.length; li++) {
      const uLv = levelsData[li];
      const uRooms = uLv.rooms || [];
      const uEyeH = floorY + li * 3.15 + 1.48;
      const picked = [];
      const seenU = new Set();
      for (const tp of upperOrder) {
        for (const r of uRooms) {
          if (r.type === tp && !seenU.has(r.id) && r.area >= 6.0) {
            seenU.add(r.id);
            picked.push(r);
          }
        }
      }
      const upperStops = picked.slice(0, li === 1 ? 3 : 2);
      if (upperStops.length) {
        const stair = (gRooms.find((r) => r.type === "staircase") || uRooms.find((r) => r.type === "staircase"));
        if (stair) {
          wps.push({
            tag: `L${li}`,
            eyebrow: `ASCENDING TO ${uLv.name.toUpperCase()}`,
            title: uLv.name,
            sub: `${Math.round(uLv.area * 10.7639)} sq ft · Private bedrooms & upper lounge`,
            narrate: `Heading upstairs to the ${uLv.name}, which houses the private sleeping quarters and family lounge.`,
            prompt: `Moving up to ${uLv.name}`,
            pos: [stair.cx, floorY + (li - 0.45) * 3.15 + 1.35, stair.cy],
            look: [upperStops[0].cx, uEyeH - 0.1, upperStops[0].cy],
            indoor: true, slow: true,
          });
        }
        for (const ur of upperStops) {
          pushRoomSweep(wps, ur, null, uEyeH, uLv.name);
        }
      }
    }

    // Outdoor Garden & Poolside + Hero Overview Finale
    const hx0 = gRooms.length ? Math.min(...gRooms.map((r) => r.box.x0)) : cx - halfAlong * 0.5;
    const hx1 = gRooms.length ? Math.max(...gRooms.map((r) => r.box.x1)) : cx + halfAlong * 0.5;
    const hy0 = gRooms.length ? Math.min(...gRooms.map((r) => r.box.y0)) : cy - halfOut * 0.5;
    const hy1 = gRooms.length ? Math.max(...gRooms.map((r) => r.box.y1)) : cy + halfOut * 0.5;
    const hCentX = (hx0 + hx1) / 2, hCentY = (hy0 + hy1) / 2;
    const bx = -nx, by = -ny;
    const gardX = bx > 0 ? Math.max(hx1 + 3.8, plotW + 0.6) : bx < 0 ? Math.min(hx0 - 3.8, -0.6) : Math.min(plotW + 0.4, hx1 + 2.2);
    const gardY = by > 0 ? Math.max(hy1 + 3.8, plotD + 0.6) : by < 0 ? Math.min(hy0 - 3.8, -0.6) : Math.min(plotD + 0.4, hy1 + 2.2);
    const hasLawn = Number(plan?.site?.garden_share || 0) > 0;
    const hasPool = Boolean(plan?.site?.pool);
    const yardTitle = hasPool ? "Poolside & Garden" : hasLawn ? "Backyard Lawn" : "Paved Courtyard & Setbacks";
    const yardNar = hasPool
      ? "Stepping outside to the rear garden, the swimming pool sits directly behind the house surrounded by your planned lawn and stone walkways."
      : hasLawn
        ? "Outside, the rear lawn gives you dedicated green outdoor living space framed by clean stone walkways."
        : "Around the perimeter, clean paved setbacks and walkways keep the plot crisp and low-maintenance.";
    wps.push({
      tag: "Garden",
      eyebrow: "OUTDOOR SPACE",
      title: yardTitle,
      sub: hasPool ? "Pool deck, lawn & perimeter walkways" : hasLawn ? "Dedicated green lawn & stone footpaths" : "Clean architectural paving & setbacks",
      narrate: yardNar,
      prompt: "Outdoor overview",
      pos: [gardX, 3.25, gardY],
      look: [hCentX, 2.1, hCentY],
      indoor: false, slow: true,
    });
    wps.push({
      tag: "Overview",
      eyebrow: `${schemeName.toUpperCase()} · COMPLETE`,
      title: "Your Finished Home",
      sub: `${builtSqft} sq ft (${builtArea} m²) · ${levelsData.length} ${levelsData.length === 1 ? "Storey" : "Storeys"}`,
      narrate: `That completes the tour of ${schemeName}. You can pause on any room, switch to Floor Plan for 360 degree views, or customise finishes in Interior Studio.`,
      prompt: "Tour complete",
      pos: [heroX, 5.2, heroY],
      look: [cx, 2.6, cy],
      indoor: false,
    });
    return wps;
  };

  // Synchronized Subplot Neural Voice Narration Engine (en-US-AvaNeural via /api/v1/tts!)
  // Pre-fetches upcoming segments so room-by-room voiceover plays with zero lag,
  // with automatic graceful fallback to browser speechSynthesis if offline.
  let lastSpokenTag = "";
  let speakSeq = 0;
  const ttsCache = new Map(); // text -> Promise<string | null> (object URL)
  const walkAudio = new Audio();
  walkAudio.crossOrigin = "anonymous";
  walkAudio.preload = "auto";
  // Web Audio graph so live recording captures the exact AvaNeural voiceover!
  let recAudioCtx = null;
  let recAudioDest = null;
  let walkRecorder = null;
  let walkRecChunks = [];
  let isRecordingTour = false;
  const ensureAudioGraph = () => {
    if (recAudioCtx) {
      if (recAudioCtx.state === "suspended") recAudioCtx.resume().catch(() => {});
      return recAudioDest;
    }
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      recAudioCtx = new AC();
      const src = recAudioCtx.createMediaElementSource(walkAudio);
      recAudioDest = recAudioCtx.createMediaStreamDestination();
      src.connect(recAudioCtx.destination);
      src.connect(recAudioDest);
      return recAudioDest;
    } catch {
      return null;
    }
  };

  const stopTourRecording = async (save = true) => {
    if (!isRecordingTour || !walkRecorder) return;
    isRecordingTour = false;
    walkRecBtn.classList.remove("is-rec");
    setBtnLabel(walkRecBtn, "download", save ? "Encoding MP4…" : "Export MP4");
    walkRecBtn.disabled = save;
    const rec = walkRecorder;
    walkRecorder = null;
    await new Promise((resolve) => {
      rec.onstop = resolve;
      try { if (rec.state !== "inactive") rec.stop(); else resolve(); } catch { resolve(); }
    });
    if (!save || !walkRecChunks.length) {
      walkRecChunks = [];
      walkRecBtn.disabled = false;
      setBtnLabel(walkRecBtn, "download", "Export MP4");
      return;
    }
    const blob = new Blob(walkRecChunks, { type: rec.mimeType || "video/webm" });
    walkRecChunks = [];
    const safeName = `atri-arch-${schemeName.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-walkthrough`;
    try {
      const fd = new FormData();
      fd.append("file", blob, `${safeName}.webm`);
      const resp = await fetch(`${api}/video/remux-mp4`, { method: "POST", body: fd });
      if (resp.ok) {
        const mp4 = await resp.blob();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(mp4);
        a.download = `${safeName}.mp4`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 5000);
        toast?.("Downloaded narrated Walkthrough MP4 (Ava Neural voice).");
      } else {
        throw new Error(`HTTP ${resp.status}`);
      }
    } catch {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${safeName}.webm`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      toast?.("Downloaded Walkthrough WebM video.");
    } finally {
      walkRecBtn.disabled = false;
      setBtnLabel(walkRecBtn, "download", "Export MP4");
    }
  };

  walkRecBtn.addEventListener("click", () => {
    if (isRecordingTour) {
      stopTourRecording(true);
      return;
    }
    if (!window.MediaRecorder || !viewer?.renderer?.domElement?.captureStream) {
      toast?.("Video recording is not supported in this browser.");
      return;
    }
    try {
      const vStream = viewer.renderer.domElement.captureStream(30);
      const aDest = ensureAudioGraph();
      const tracks = [...vStream.getVideoTracks(), ...(aDest ? aDest.stream.getAudioTracks() : [])];
      const combined = new MediaStream(tracks);
      const mime = ["video/webm;codecs=vp9,opus", "video/webm;codecs=vp8,opus", "video/webm"].find((m) => MediaRecorder.isTypeSupported(m)) || "";
      walkRecChunks = [];
      walkRecorder = new MediaRecorder(combined, mime ? { mimeType: mime, videoBitsPerSecond: 6_000_000 } : undefined);
      walkRecorder.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) walkRecChunks.push(ev.data); };
      walkRecorder.start(400);
      isRecordingTour = true;
      walkRecBtn.classList.add("is-rec");
      setBtnLabel(walkRecBtn, "pause", "Stop & Save");
      toast?.("Recording narrated 3D Walkthrough… click Stop & Save anytime or let the tour finish.");
      restartWalk();
    } catch (err) {
      toast?.(`Could not start video recording (${err.message}).`);
    }
  });

  const fetchTtsUrl = (text) => {
    if (!text) return Promise.resolve(null);
    if (ttsCache.has(text)) return ttsCache.get(text);
    const p = fetch(`${api}/tts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, voice: "en-US-AvaNeural", rate: "+0%" }),
    })
      .then((r) => (r.ok ? r.blob() : null))
      .then((blob) => (blob && blob.size > 0 ? URL.createObjectURL(blob) : null))
      .catch(() => null);
    ttsCache.set(text, p);
    return p;
  };

  const prefetchAhead = (fromIdx) => {
    const seen = new Set();
    let count = 0;
    for (let i = Math.max(0, fromIdx); i < walkWaypoints.length && count < 3; i++) {
      const t = walkWaypoints[i]?.narrate;
      if (t && !seen.has(t)) {
        seen.add(t);
        fetchTtsUrl(t);
        count++;
      }
    }
  };

  const stopVoice = () => {
    speakSeq++;
    try { walkAudio.pause(); walkAudio.currentTime = 0; } catch {}
    try { window.speechSynthesis?.cancel(); } catch {}
  };

  const pickFallbackVoice = () => {
    const vs = window.speechSynthesis?.getVoices?.() || [];
    return (
      vs.find((v) => /Ava|Samantha|Daniel|Karen|Google US English/i.test(v.name) && /^en/i.test(v.lang))
      || vs.find((v) => /^en-(US|GB|IN)/i.test(v.lang))
      || vs.find((v) => /^en/i.test(v.lang))
      || null
    );
  };

  const speakWaypoint = (wp, wpIdx = -1) => {
    const text = wp?.narrate || "";
    walkNarLine.textContent = text;
    if (!text || !walkVoiceOn) return;
    if (wp.tag === lastSpokenTag) return;
    lastSpokenTag = wp.tag;
    const mySeq = ++speakSeq;
    try { walkAudio.pause(); } catch {}
    try { window.speechSynthesis?.cancel(); } catch {}
    if (wpIdx >= 0) prefetchAhead(wpIdx + 1);

    fetchTtsUrl(text).then((url) => {
      if (disposed || mySeq !== speakSeq || !walkVoiceOn || state.mode !== "walkthrough") return;
      if (url) {
        walkAudio.src = url;
        walkAudio.currentTime = 0;
        walkAudio.play().catch(() => {});
        return;
      }
      // Graceful offline fallback
      if (!("speechSynthesis" in window)) return;
      try {
        const u = new SpeechSynthesisUtterance(text);
        const voice = pickFallbackVoice();
        if (voice) u.voice = voice;
        u.rate = 0.98;
        window.speechSynthesis.speak(u);
      } catch {}
    });
  };

  walkVoiceBtn.title = "Toggle Subplot Neural Voice (Ava Neural)";
  walkVoiceBtn.addEventListener("click", () => {
    walkVoiceOn = !walkVoiceOn;
    walkVoiceBtn.classList.toggle("is-active", walkVoiceOn);
    setBtnLabel(walkVoiceBtn, walkVoiceOn ? "volOn" : "volOff", walkVoiceOn ? "Voice" : "Muted");
    if (!walkVoiceOn) {
      stopVoice();
    } else {
      lastSpokenTag = "";
      const idx = Math.max(0, lastChapIdx);
      const wp = walkWaypoints[idx];
      if (wp) speakWaypoint(wp, idx);
    }
  });

  const renderWalkthroughDots = () => {
    walkDots.innerHTML = "";
    const seenTags = new Set();
    walkWaypoints.forEach((wp, i) => {
      if (seenTags.has(wp.tag)) return;
      seenTags.add(wp.tag);
      const b = el("button", "sc-wdot", wp.tag);
      b.type = "button";
      b.dataset.tag = wp.tag;
      const frac = i / Math.max(1, walkWaypoints.length - 1);
      b.addEventListener("click", () => {
        walkAuto = false;
        setBtnLabel(walkAutoBtn, "play", "Play Tour");
        viewer.setWalkthroughAuto(false);
        lastSpokenTag = "";
        viewer.setWalkthroughProgress(frac, false);
        speakWaypoint(wp, i);
        if (frac < 0.92) { finaleWrap.hidden = true; askCard.hidden = false; summaryCard.hidden = true; }
      });
      walkDots.append(b);
    });
  };

  walkAutoBtn.addEventListener("click", () => {
    walkAuto = !walkAuto;
    setBtnLabel(walkAutoBtn, walkAuto ? "pause" : "play", walkAuto ? "Pause" : "Play Tour");
    if (walkAuto) { finaleWrap.hidden = true; askCard.hidden = false; summaryCard.hidden = true; }
    else { stopVoice(); }
    viewer.setWalkthroughAuto(walkAuto);
  });

  askYes.addEventListener("click", () => {
    const snap = viewer.snapshotDataUrl();
    if (snap) vsumImg.src = snap;
    askCard.hidden = true;
    summaryCard.hidden = false;
  });
  const restartWalk = () => {
    finaleWrap.hidden = true;
    askCard.hidden = false;
    summaryCard.hidden = true;
    walkAuto = true;
    lastSpokenTag = "";
    setBtnLabel(walkAutoBtn, "pause", "Pause");
    viewer.setWalkthroughProgress(0, true);
    viewer.setWalkthroughAuto(true);
  };
  askNo.addEventListener("click", restartWalk);
  vsumAgain.addEventListener("click", restartWalk);

  // ── Mode Switching (EXTERIOR / CUTAWAY / FLOOR PLAN / WALKTHROUGH)
  const setMode = async (mode, floorIdx = state.floor) => {
    if (state.room360) closeRoom360(true);
    if (state.mode === "dollhouse" && mode !== "dollhouse") {
      viewer.exitDollhouseCutaway();
    }
    if (state.mode === "walkthrough" && mode !== "walkthrough") {
      if (isRecordingTour) stopTourRecording(false);
      viewer.stopWalkthroughPath();
      stopVoice();
      walkAuto = false;
      lastSpokenTag = "";
      setBtnLabel(walkAutoBtn, "play", "Play Tour");
    }
    state.mode = mode;
    state.floor = Math.max(0, Math.min(levelsData.length - 1, floorIdx));

    for (const [k, b] of Object.entries(navBtns)) {
      b.setAttribute("aria-selected", String(k === mode));
    }
    cutBar.hidden = mode !== "dollhouse";
    arrivalStrip.hidden = true;
    walkHud.hidden = mode !== "walkthrough";
    brand.hidden = mode === "walkthrough";
    // Show clean floor dropdown ONLY in Floor Plan cutaway mode
    floorPick.hidden = mode !== "cutaway";
    timeWrap.hidden = mode === "walkthrough";
    cadDock.hidden = mode === "walkthrough" || mode === "dollhouse";
    if (mode === "walkthrough" || mode === "dollhouse") {
      secPop.hidden = true;
      measPop.hidden = true;
      schedDrawer.hidden = true;
      if (mode === "dollhouse") {
        btnSec.classList.remove("is-active");
        viewer.setSectionCut(null);
      }
    }
    drawFloorMenu();

    viewer.clearVastu();

    if (mode === "exterior") {
      hotspotLayer.innerHTML = "";
      hotspotEls = [];
      viewer.flyToViewpoint("hero", roadVec, false);
      viewer.setTimeOfDay(state.hour);
      statusPill.textContent = "Drag to orbit · Scroll to zoom · Click any storey to inspect";
    } else if (mode === "dollhouse") {
      hotspotLayer.innerHTML = "";
      hotspotEls = [];
      viewer.setTimeOfDay(state.hour);
      const res = viewer.enterDollhouseCutaway(dhState.side, dhState.depth, dhState.hideRoof, false);
      if (res) {
        dhState.side = res.side;
        for (const [k, btn] of Object.entries(dhSideBtns)) btn.classList.toggle("is-active", k === res.side);
      }
      statusPill.textContent = `Architectural Cutaway · All ${levelsData.length} ${levelsData.length === 1 ? "floor" : "floors"} open · Switch side or slide slice depth`;
    } else if (mode === "cutaway") {
      viewer.highlightLevel(null);
      viewer.focusFloor(state.floor, false);
      viewer.setTimeOfDay(state.hour);
      buildHotspots();
      const lv = levelsData[state.floor];
      statusPill.textContent = `${lv.name} · Tap any numbered room pin for a live 360° view`;
    } else if (mode === "walkthrough") {
      hotspotLayer.innerHTML = "";
      hotspotEls = [];
      finaleWrap.hidden = true;
      askCard.hidden = false;
      summaryCard.hidden = true;
      lastChapIdx = -1;
      lastSpokenTag = "";
      walkWaypoints = buildWalkthroughWaypoints();
      renderWalkthroughDots();
      walkAuto = true;
      setBtnLabel(walkAutoBtn, "pause", "Pause");
      viewer.startWalkthroughPath(walkWaypoints, {
        onProgress: (t, isAuto) => {
          walkFill.style.width = `${(t * 100).toFixed(1)}%`;
          drawWalkMinimap(t);
          if (walkAuto !== isAuto) {
            walkAuto = isAuto;
            setBtnLabel(walkAutoBtn, walkAuto ? "pause" : "play", walkAuto ? "Pause" : "Play Tour");
          }
          const idx = Math.min(walkWaypoints.length - 1, Math.round(t * (walkWaypoints.length - 1)));
          if (idx !== lastChapIdx) {
            lastChapIdx = idx;
            const wp = walkWaypoints[idx];
            walkEye.textContent = wp.eyebrow;
            walkTitle.textContent = wp.title;
            walkSub.textContent = wp.sub;
            walkPrompt.textContent = wp.prompt;
            walkChap.classList.remove("is-pop");
            void walkChap.offsetWidth;
            walkChap.classList.add("is-pop");
            walkDots.querySelectorAll(".sc-wdot").forEach((d) => d.classList.toggle("is-active", d.dataset.tag === wp.tag));
            speakWaypoint(wp, idx);
          }
          if (t >= 0.96) {
            finaleWrap.hidden = false;
            if (isRecordingTour) stopTourRecording(true);
          } else if (t < 0.92 && !finaleWrap.hidden) {
            finaleWrap.hidden = true;
            askCard.hidden = false;
            summaryCard.hidden = true;
          }
        },
      });
      // Immediately start auto-walking with Ava Neural narration (pre-fetching ahead!)
      viewer.setWalkthroughAuto(true);
      prefetchAhead(0);
      if (walkWaypoints[0]) speakWaypoint(walkWaypoints[0], 0);
      statusPill.textContent = "";
    }
  };

  const applySection = () => {
    const res = viewer.setSectionCut(secState.axis, secState.frac, secState.flip);
    if (res) {
      const m = res.pos - res.min;
      secRead.textContent = `${m.toFixed(1)} m (${(m * 3.28084).toFixed(1)} ft)`;
      statusPill.textContent = `Section Cut (${secState.axis.toUpperCase()}) at ${m.toFixed(1)} m · Drag slider to slice through building`;
    }
  };
  secRange.addEventListener("input", () => { secState.frac = parseFloat(secRange.value); applySection(); });
  secFlip.addEventListener("click", () => { secState.flip = !secState.flip; applySection(); });
  secOff.addEventListener("click", () => {
    secState.open = false;
    secPop.hidden = true;
    btnSec.classList.remove("is-active");
    secRead.textContent = "Off";
    viewer.setSectionCut(null);
    statusPill.textContent = "Section cut cleared";
  });
  btnSec.addEventListener("click", () => {
    secState.open = !secState.open;
    secPop.hidden = !secState.open;
    btnSec.classList.toggle("is-active", secState.open);
    if (secState.open) applySection();
    else { viewer.setSectionCut(null); secRead.textContent = "Off"; }
  });

  let measureOn = false;
  btnMeas.addEventListener("click", () => {
    measureOn = !measureOn;
    btnMeas.classList.toggle("is-active", measureOn);
    measPop.hidden = !measureOn;
    viewer.setMeasureMode(measureOn, (info) => {
      if (info.count === 0) {
        measVal.textContent = "Click 2 points on the 3D model";
        measSub.textContent = "Quick-click any wall, floor, or yard point";
      } else if (info.count === 1) {
        measVal.textContent = "Point 1 placed — click Point 2";
        measSub.textContent = "Select destination point to measure distance";
      } else {
        measVal.textContent = `${info.distM.toFixed(2)} m  ·  ${info.distFt.toFixed(1)} ft`;
        measSub.textContent = `ΔX ${info.dx.toFixed(2)} m · ΔY ${info.dy.toFixed(2)} m · ΔZ ${info.dz.toFixed(2)} m`;
      }
    });
    if (measureOn) statusPill.textContent = "3D Tape Measure active · Click any two points";
  });
  measClear.addEventListener("click", () => viewer.clearMeasure());

  btnSched.addEventListener("click", () => {
    const show = schedDrawer.hidden;
    schedDrawer.hidden = !show;
    btnSched.classList.toggle("is-active", show);
    if (show) renderSchedule();
  });

  btnSnap.addEventListener("click", () => {
    const url = viewer.snapshotPng();
    if (!url) return toast?.("Could not capture snapshot.");
    const a = document.createElement("a");
    a.href = url;
    a.download = `atri-arch-${schemeName.toLowerCase().replace(/\s+/g, "-")}.png`;
    a.click();
    toast?.("3D PNG snapshot downloaded.");
  });

  // Interactive hover & click directly on 3D floors in EXTERIOR mode,
  // AND click ANY room directly in CUTAWAY (Dollhouse) mode to step into 360°!
  let downPt = null;
  const dom = viewer.renderer.domElement;
  dom.addEventListener("pointerdown", (e) => { downPt = [e.clientX, e.clientY]; });
  dom.addEventListener("pointermove", (e) => {
    if (measureOn || state.room360 || e.buttons) return;
    if (state.mode === "exterior") {
      const hitLv = viewer.levelAt(e.clientX, e.clientY);
      dom.style.cursor = hitLv !== null ? "pointer" : "";
      viewer.highlightLevel(hitLv);
      if (hitLv !== null && hitLv !== state.hoverFloor) {
        state.hoverFloor = hitLv;
        const lvInfo = levelsData[hitLv];
        if (lvInfo) statusPill.textContent = `${lvInfo.name} · ${Math.round(lvInfo.area)} m² · Click to open floor plan`;
      } else if (hitLv === null && state.hoverFloor !== null) {
        state.hoverFloor = null;
        statusPill.textContent = "Drag to orbit · Scroll to zoom · Click any storey to inspect";
      }
    } else if (state.mode === "dollhouse") {
      const pt = viewer.roomAtPoint(e.clientX, e.clientY);
      dom.style.cursor = pt ? "pointer" : "";
    }
  });
  dom.addEventListener("pointerleave", () => {
    if (state.mode === "exterior") viewer.highlightLevel(null);
  });
  dom.addEventListener("click", (e) => {
    if (measureOn || state.room360) return;
    if (downPt && Math.hypot(e.clientX - downPt[0], e.clientY - downPt[1]) > 5) return;
    if (state.mode === "exterior") {
      const hitLv = viewer.levelAt(e.clientX, e.clientY);
      if (hitLv !== null) setMode("cutaway", hitLv);
    } else if (state.mode === "dollhouse") {
      const hit = viewer.roomAtPoint(e.clientX, e.clientY);
      if (!hit) return;
      const lv = levelsData[hit.level];
      if (!lv) return;
      const rm = lv.rooms.find((r) => hit.x >= r.box.x0 - 0.15 && hit.x <= r.box.x1 + 0.15 && hit.y >= r.box.y0 - 0.15 && hit.y <= r.box.y1 + 0.15)
        || lv.hotspots.slice().sort((a, b) => Math.hypot(a.cx - hit.x, a.cy - hit.y) - Math.hypot(b.cx - hit.x, b.cy - hit.y))[0];
      if (rm) {
        state.floor = hit.level;
        const list = lv.hotspots.some((h) => h.id === rm.id) ? lv.hotspots : [rm, ...lv.hotspots];
        const idx = Math.max(0, list.findIndex((h) => h.id === rm.id));
        viewer.exitDollhouseCutaway();
        openRoom360(rm, idx, list);
      }
    }
  });

  // ── Load GLB Model + Room Metadata ─────────────────────────────────────
  try {
    const st = await viewer.load(modelUrl, { front: roadVec });
    if (disposed) { viewer.dispose(); return null; }
    loading.remove();

    // Register all room centers as warm architectural point-light anchors
    const anchors = levelsData.flatMap((lv) =>
      lv.hotspots.map((r) => ({ x: r.cx, y: r.cy, level: r.level }))
    );
    viewer.setRoomLightAnchors(anchors);
    unsubFrame = viewer.onFrame(syncHotspots);

    // Start in Exterior Hero at Golden Hour (5:15 PM) — identical to 00:00!
    applyHour(state.hour);
    await setMode("exterior", levelsData.length - 1);
    statusPill.textContent = `${st.width.toFixed(1)} × ${st.depth.toFixed(1)} m · Hover any floor or switch to Floor Plan`;
  } catch (err) {
    loading.textContent = `3D model could not be loaded (${err.message}).`;
  }

  // Background fetch: enrich 360° modal & walkthrough narration with Interior Studio themes
  fetch(`${api}/plans/${planId}/interiors`).then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (disposed || !d?.rooms) return;
    for (const r of d.rooms) {
      state.interiorsByRoom.set(r.room_id, {
        theme: r.spec?.theme_name || "Custom Interior",
        pieces: (r.items || []).length,
      });
    }
    if (state.room360) renderRoomModalMeta();
  }).catch(() => {});

  return {
    viewer,
    setMode,
    dispose() {
      disposed = true;
      if (isRecordingTour) stopTourRecording(false);
      unsubFrame?.();
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("click", onDocClick);
      stopVoice();
      for (const p of ttsCache.values()) {
        p.then((u) => { if (u) URL.revokeObjectURL(u); }).catch(() => {});
      }
      ttsCache.clear();
      viewer.exitDollhouseCutaway();
      viewer.dispose();
    },
  };
}
