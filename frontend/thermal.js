/* ═══════════════════════════════════════════════════════════════════════
   ThermalView: Calibrated 38-city Indian thermal, solar & psychrometric
   dashboard (ISO 13790 3-node RC + RidgeCV residual correction).

   Clean, uncluttered architectural layout:
   - Compact single-row parameter ribbon (Season, Windows, Shade, Fans, Cool roof)
   - 4-tile precision KPI strip (Weather/ECBC/WB/HI, Peak Indoor, IMAC Comfort, AC S/L)
   - Balanced 2-column workspace:
       Left  -> Interactive Floor Thermal Map (IR Camera / Room Map + 24h scrubber)
       Right -> Tabbed Room Inspector (24h Curve | Inside Room IR) + Heat Balance & Fixes
   - Clean 12-month Annual Climate strip & sortable Floor Room Schedule below.
   ═══════════════════════════════════════════════════════════════════════ */

const SVGNS = "http://www.w3.org/2000/svg";
const h = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; };
const s = (t, a = {}) => { const n = document.createElementNS(SVGNS, t); for (const k in a) n.setAttribute(k, a[k]); return n; };
const hr = (x) => `${String(x).padStart(2, "0")}:00`;
const ampm = (x) => (x === 0 ? "12 am" : x < 12 ? `${x} am` : x === 12 ? "12 pm" : `${x - 12} pm`);

const STOPS = [
  [18, [74, 112, 150]], [24, [96, 146, 138]], [28, [150, 168, 120]],
  [31, [214, 190, 120]], [34, [222, 142, 74]], [37, [196, 85, 63]], [41, [140, 42, 38]],
];
export function heat(t) {
  if (t <= STOPS[0][0]) return `rgb(${STOPS[0][1]})`;
  for (let k = 1; k < STOPS.length; k++) {
    const [t1, c1] = STOPS[k];
    if (t <= t1) {
      const [t0, c0] = STOPS[k - 1];
      const f = (t - t0) / (t1 - t0);
      return `rgb(${c0.map((c, i) => Math.round(c + f * (c1[i] - c)))})`;
    }
  }
  return `rgb(${STOPS[STOPS.length - 1][1]})`;
}

const PARTS = [
  ["roof", "Roof slab"],
  ["walls", "Exterior walls"],
  ["windows", "Solar glass"],
  ["people", "People & cooking"],
  ["air", "Ventilation air"],
  ["ground", "Ground slab"],
];
const SEASONS = [["summer", "Summer"], ["monsoon", "Monsoon"], ["winter", "Winter"]];
const WINDOWS = [["open", "Open"], ["night", "Night"], ["shut", "Shut"]];
const CHAJJA = [[0.3, "0.3m"], [0.6, "0.6m"], [0.9, "0.9m"]];
const LOOKS = [["camera", "IR"], ["rooms", "Rooms"]];

const IRON = [
  [0, [6, 4, 24]], [0.16, [40, 8, 104]], [0.34, [128, 16, 140]], [0.52, [208, 52, 72]],
  [0.68, [244, 116, 24]], [0.84, [252, 196, 40]], [1, [255, 252, 228]],
];
function iron(f) {
  f = Math.max(0, Math.min(1, f));
  for (let k = 1; k < IRON.length; k++) {
    const [t1, c1] = IRON[k];
    if (f <= t1) {
      const [t0, c0] = IRON[k - 1];
      const g = (f - t0) / (t1 - t0);
      return [c0[0] + g * (c1[0] - c0[0]), c0[1] + g * (c1[1] - c0[1]), c0[2] + g * (c1[2] - c0[2])];
    }
  }
  return IRON[IRON.length - 1][1];
}
const segDist = (px, py, a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy || 1e-9;
  const t = Math.max(0, Math.min(1, ((px - a[0]) * dx + (py - a[1]) * dy) / L2));
  return Math.hypot(px - a[0] - t * dx, py - a[1] - t * dy);
};
const inPoly = (x, y, poly) => {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
};

export class ThermalView {
  constructor(host, opts) {
    this.host = host; this.o = opts;
    this.st = opts.state;
    this.st.hour ??= 15;
    this.st.feel ??= false;
    this.st.look ??= "camera";
    this.st.rightTab ??= "curve";
    this.st.years ||= {};
    this.data = null; this.timer = 0; this.req = 0;
    this.root = h("div", "th");
    host.append(this.root);
    this.build();
    this.load();
  }

  dispose() { clearInterval(this.timer); this.timer = 0; this.root.remove(); }

  chips(label, items, value, on) {
    const g = h("div", "th-seg"); g.setAttribute("role", "radiogroup"); g.setAttribute("aria-label", label);
    if (label) g.append(h("span", "th-seg__label", label));
    const strip = h("div", "th-seg__strip");
    for (const [v, name] of items) {
      const b = h("button", null, name); b.type = "button"; b.setAttribute("role", "radio");
      b.setAttribute("aria-checked", String(v === value));
      b.addEventListener("click", () => {
        on(v);
        strip.querySelectorAll("button").forEach((x, i) => x.setAttribute("aria-checked", String(items[i][0] === v)));
      });
      strip.append(b);
    }
    g.append(strip);
    return g;
  }

  toggle(label, key) {
    const b = h("button", "th-tog", label); b.type = "button";
    b.setAttribute("aria-pressed", String(!!this.st[key]));
    b.addEventListener("click", () => {
      this.st[key] = !this.st[key];
      b.setAttribute("aria-pressed", String(this.st[key]));
      this.load();
    });
    return b;
  }

  build() {
    const st = this.st;
    const ctl = h("div", "th-ctl");
    ctl.append(
      this.seasonChips = this.chips("Season", SEASONS, st.month ? null : st.season, (v) => { st.season = v; st.month = null; this.load(); }),
      this.chips("Windows", WINDOWS, st.windows, (v) => { st.windows = v; this.load(); }),
      this.chips("Shade", CHAJJA, st.chajja, (v) => { st.chajja = v; this.load(); }),
    );
    const togs = h("div", "th-togs");
    togs.append(this.toggle("Fans", "fans"), this.toggle("Cool roof", "cool_roof"));
    ctl.append(togs);

    this.head = h("div", "th-head");

    const grid = h("div", "th-grid");
    const left = h("div", "th-card th-left");
    const leftHead = h("div", "th-card__top");
    leftHead.append(h("span", "th-card__k", "Thermal Map"));
    const leftTools = h("div", "th-card__tools");
    leftTools.append(this.chips("", LOOKS, st.look, (v) => { st.look = v; this.paintPlan(); this.paintHour(); }));
    const feel = h("button", "th-tog th-tog--feel", "Feels"); feel.type = "button";
    feel.setAttribute("aria-pressed", String(st.feel));
    feel.title = "Air temperature, or perceived temperature with ceiling fans and breeze";
    feel.addEventListener("click", () => {
      st.feel = !st.feel;
      feel.setAttribute("aria-pressed", String(st.feel));
      this.paintHour();
      this.paintRoom();
    });
    leftTools.append(feel);
    leftHead.append(leftTools);

    this.planBox = h("div", "th-plan");
    this.planBox.setAttribute("role", "img");

    const day = h("div", "th-day");
    this.playBtn = h("button", "th-play", "Play"); this.playBtn.type = "button";
    this.playBtn.addEventListener("click", () => this.play());
    this.slider = h("input", "th-slider"); this.slider.type = "range";
    this.slider.min = "0"; this.slider.max = "23"; this.slider.step = "1";
    this.slider.value = String(st.hour); this.slider.setAttribute("aria-label", "Hour of the day");
    this.slider.addEventListener("input", () => { st.hour = +this.slider.value; this.stop(); this.paintHour(); });
    this.clock = h("output", "th-clock");
    day.append(this.playBtn, this.slider, this.clock);

    const key = h("div", "th-key");
    this.keyLo = h("span", null, "Cooler");
    this.keyHi = h("span", null, "Hotter");
    this.keyRamp = h("i", "th-key__ramp");
    key.append(this.keyLo, this.keyRamp, this.keyHi);
    left.append(leftHead, this.planBox, day, key);

    // Right column: 2 crisp cards instead of 4 tall stacked blocks
    const right = h("div", "th-right");

    // Card 1: Tabbed Room Inspector (24h Curve | Inside IR)
    this.inspCard = h("div", "th-card th-inspector");
    const inspTop = h("div", "th-card__top");
    this.inspTitle = h("div", "th-inspector__title");
    const inspTabs = this.chips("", [["curve", "24h Curve"], ["ir", "Inside IR"]], st.rightTab, (v) => {
      st.rightTab = v;
      this.syncRightTab();
    });
    inspTop.append(this.inspTitle, inspTabs);
    this.chartBox = h("div", "th-chart");
    this.zoomBox = h("div", "th-zoom");
    this.inspCard.append(inspTop, this.chartBox, this.zoomBox);

    // Card 2: Heat Balance & Passive Fixes
    this.analysisCard = h("div", "th-card th-analysis");
    this.roomBox = h("div", "th-room");
    this.fixBox = h("div", "th-fixes");
    this.analysisCard.append(this.roomBox, this.fixBox);

    right.append(this.inspCard, this.analysisCard);
    grid.append(left, right);

    this.yearBox = h("div", "th-year");
    this.table = h("div", "th-card th-table");
    this.note = h("p", "th-note");
    this.root.append(ctl, this.head, grid, this.yearBox, this.table, this.note);
    this.syncRightTab();
  }

  syncRightTab() {
    const isIr = this.st.rightTab === "ir";
    this.chartBox.hidden = isIr;
    this.zoomBox.hidden = !isIr;
    if (isIr && this.data) {
      if (this.zoom?.r.id !== this.st.room) this.paintZoom();
      else this.drawZoom();
    }
  }

  async load() {
    const st = this.st;
    const setup = { windows: st.windows, fans: String(st.fans), cool_roof: String(st.cool_roof), chajja: String(st.chajja) };
    const q = new URLSearchParams({ season: st.season, ...setup });
    if (st.month) q.set("month", String(st.month));
    this.query = q.toString();
    this.setupKey = new URLSearchParams(setup).toString();
    const my = ++this.req;
    this.root.classList.add("is-busy");
    this.head.innerHTML = `<div class="th-stat"><span class="th-stat__k">Climate Solver</span><b>Running…</b><span class="th-stat__s">Solving calibrated 3-node thermal &amp; psychrometric balance</span></div>`;
    try {
      const r = await fetch(`${this.o.api}/plans/${this.o.planId}/thermal?${q}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      if (my !== this.req) return;
      this.data = d;
      const here = d.rooms.filter((x) => x.level === this.o.level);
      if (!here.some((x) => x.id === st.room)) {
        st.room = (here.find((x) => x.habitable && x.name === d.summary.hottest?.name)
          || here.find((x) => x.habitable) || here[0])?.id;
      }
      this.fields = null;
      this.render();
      this.loadYear();
      this.loadFields(my);
    } catch (e) {
      if (my === this.req) this.head.textContent = `Temperatures could not be solved (${e.message}).`;
    } finally {
      if (my === this.req) this.root.classList.remove("is-busy");
    }
  }

  async loadFields(my) {
    try {
      const r = await fetch(`${this.o.api}/plans/${this.o.planId}/thermal/fields/${this.o.level}?${this.query}`);
      if (!r.ok || my !== this.req) return;
      const d = await r.json();
      if (my !== this.req) return;
      const map = new Map();
      for (const f of d.rooms) {
        const bin = atob(f.temps), buf = new ArrayBuffer(bin.length), u8 = new Uint8Array(buf);
        for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
        map.set(f.id, { ...f, data: new Int16Array(buf) });
      }
      this.fields = { cell: d.cell, rooms: map };
      if (this.cam) this.scaleCamera();
      this.paintHour();
    } catch { /* rooms keep uniform air temperature */ }
  }

  fieldAt(f, x, y, hour) {
    const cell = this.fields.cell;
    const i = Math.floor((x - f.x0) / cell), j = Math.floor((y - f.y0) / cell);
    if (i < 0 || j < 0 || i >= f.nx || j >= f.ny) return null;
    const v = f.data[hour * f.nx * f.ny + j * f.nx + i];
    return v === -32768 ? null : v / 10;
  }

  paintZoom() {
    const box = this.zoomBox, r = this.rooms().find((x) => x.id === this.st.room);
    const f = r && this.fields?.rooms.get(r.id);
    box.innerHTML = "";
    if (!f) {
      box.append(h("p", "th-empty", this.fields ? "Select a room on the floor map." : "Mapping thermal gradients inside rooms…"));
      this.zoom = null;
      return;
    }
    const cell = this.fields.cell, W = f.nx, H = f.ny;
    const stage = h("div", "th-zoom__stage");
    const small = document.createElement("canvas"); small.width = W; small.height = H;
    const big = document.createElement("canvas"); big.width = W * 6; big.height = H * 6; big.className = "th-zoom__img";
    const y1 = f.y0 + H * cell;
    const svg = s("svg", { viewBox: `${f.x0} ${-y1} ${W * cell} ${H * cell}`, class: "th-zoom__svg", preserveAspectRatio: "none" });
    svg.append(s("polygon", { points: f.polygon.map((p) => `${p[0]},${-p[1]}`).join(" "), class: "th-z-room" }));
    for (const it of f.furniture) {
      const [a, b, c, d] = it.box;
      const g = s("g", { class: "th-z-item" });
      g.append(s("rect", { x: a, y: -d, width: c - a, height: d - b }));
      const t = s("title"); t.textContent = it.name; g.append(t);
      svg.append(g);
    }
    for (const w of f.walls) svg.append(s("line", { x1: w.a[0], y1: -w.a[1], x2: w.b[0], y2: -w.b[1], class: "th-z-wall" }));
    for (const w of f.windows) svg.append(s("line", { x1: w.a[0], y1: -w.a[1], x2: w.b[0], y2: -w.b[1], class: "th-z-win" }));
    const labels = s("g", { class: "th-z-src" });
    svg.append(labels);
    const probe = h("div", "th-probe"); probe.hidden = true;
    stage.style.aspectRatio = `${W} / ${H}`;
    stage.style.maxWidth = `min(100%, ${Math.min(340, Math.round(230 * W / H))}px)`;
    stage.append(big, svg, probe);

    const key = h("div", "th-key th-key--zoom");
    const kLo = h("span"), kHi = h("span");
    key.append(kLo, h("i", "th-key__ramp is-iron"), kHi);
    const note = h("p", "th-zoom__note");
    box.append(stage, key, note);

    svg.addEventListener("pointermove", (e) => {
      const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
      const m = pt.matrixTransform(svg.getScreenCTM().inverse());
      const v = this.fieldAt(f, m.x, -m.y, this.st.hour);
      if (v == null) { probe.hidden = true; return; }
      const b = stage.getBoundingClientRect();
      const item = f.furniture.find((it) => m.x >= it.box[0] && m.x <= it.box[2] && -m.y >= it.box[1] && -m.y <= it.box[3]);
      probe.hidden = false;
      probe.textContent = `${v.toFixed(1)}°C${item ? ` · ${item.name}` : ""}`;
      probe.style.left = `${Math.min(e.clientX - b.left + 12, b.width - 120)}px`;
      probe.style.top = `${e.clientY - b.top - 28}px`;
    });
    svg.addEventListener("pointerleave", () => { probe.hidden = true; });
    this.zoom = { f, r, small, big, labels, note, kLo, kHi };
    this.drawZoom();
  }

  drawZoom() {
    const z = this.zoom; if (!z) return;
    const { f, small, big, labels, note, r } = z, hour = this.st.hour, W = f.nx, H = f.ny;
    const ctx = small.getContext("2d"), img = ctx.createImageData(W, H), base = hour * W * H;
    let mn = Infinity, mx = -Infinity;
    for (let k = base; k < base + W * H; k++) {
      const v = f.data[k];
      if (v !== -32768) { if (v < mn) mn = v; if (v > mx) mx = v; }
    }
    mn /= 10; mx /= 10;
    const mid = (mn + mx) / 2, span = Math.max(4, mx - mn + 0.6);
    const lo = mid - span / 2, hi = mid + span / 2;
    z.kLo.textContent = `${lo.toFixed(1)}°`; z.kHi.textContent = `${hi.toFixed(1)}°`;
    for (let j = 0; j < H; j++) for (let i = 0; i < W; i++) {
      const v = f.data[base + j * W + i], k = (H - 1 - j) * W + i;
      if (v === -32768) { img.data[k * 4 + 3] = 0; continue; }
      const [cr, cg, cb] = iron((v / 10 - lo) / (hi - lo));
      img.data[k * 4] = cr; img.data[k * 4 + 1] = cg; img.data[k * 4 + 2] = cb; img.data[k * 4 + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    const g = big.getContext("2d");
    g.clearRect(0, 0, big.width, big.height);
    g.filter = "blur(5px)"; g.imageSmoothingEnabled = true;
    g.drawImage(small, 0, 0, big.width, big.height);
    g.filter = "none";
    g.globalCompositeOperation = "destination-in";
    g.drawImage(small, 0, 0, big.width, big.height);
    g.globalCompositeOperation = "source-over";

    labels.innerHTML = "";
    const on = f.sources.filter((x) => x.hours.includes(hour));
    for (const x of on) {
      labels.append(s("circle", { cx: x.x, cy: -x.y, r: 0.12 }));
      const t = s("text", { x: x.x, y: -x.y - 0.22 }); t.textContent = x.name; labels.append(t);
    }
    const sunny = mx - mn > 3 && this.data.sun[hour].altitude > 0;
    note.textContent = `${ampm(hour)}: ${mn.toFixed(1)}–${mx.toFixed(1)}°C floor gradient · air ${r.temps[hour]}°C`
      + (on.length ? ` · active heat: ${on.map((x) => x.name.toLowerCase()).join(", ")}` : "")
      + (sunny ? " · bright patch = direct solar beam" : "");
  }

  scaleCamera() {
    let lo = Infinity, hi = -Infinity;
    for (const f of this.fields.rooms.values()) { lo = Math.min(lo, f.lo); hi = Math.max(hi, f.hi); }
    if (Number.isFinite(lo)) { this.cam.lo = Math.floor(lo - 1); this.cam.hi = Math.ceil(hi + 1); }
  }

  async loadYear() {
    const key = this.setupKey, years = this.st.years;
    if (!years[key]) {
      try {
        const r = await fetch(`${this.o.api}/plans/${this.o.planId}/thermal/year?${key}`);
        if (r.ok) years[key] = await r.json();
      } catch { /* fallback to monthly normals */ }
    }
    if (key === this.setupKey) this.paintYear();
  }

  paintYear() {
    const d = this.data, box = this.yearBox;
    if (!d) return;
    const year = this.st.years[this.setupKey]?.months;
    box.innerHTML = "";
    const head = h("div", "th-year__head");
    const zone = d.climate?.ecbc_zone ? ` · ${d.climate.ecbc_zone} Zone` : "";
    head.append(
      h("span", "th-card__k", `${d.city}${zone} · Annual Climate`),
      h("span", "th-year__hint", year ? "Outdoor range + indoor peak tick · click any month" : "Monthly IMD normals · click any month"),
    );
    box.append(head);
    const all = d.normals.flatMap((m) => [m.min, m.max]).concat(year ? year.map((m) => m.indoor_peak) : []);
    const lo = Math.floor(Math.min(...all)) - 1, hi = Math.ceil(Math.max(...all)) + 1;
    const pos = (v) => ((v - lo) / (hi - lo)) * 100;
    const row = h("div", "th-year__row"); row.setAttribute("role", "radiogroup"); row.setAttribute("aria-label", "Month");
    for (const m of d.normals) {
      const y = year?.[m.month - 1];
      const b = h("button", "th-mo"); b.type = "button"; b.setAttribute("role", "radio");
      b.setAttribute("aria-checked", String(m.month === d.month));
      b.title = `${m.name}: ${m.min}–${m.max}°C outdoors, ${m.humidity}% RH`
        + (y ? ` · indoor peak ${y.indoor_peak}°C · ${y.comfort_hours} h/d comfortable` : "");
      const col = h("span", "th-mo__col");
      const bar = h("i", "th-mo__bar");
      bar.style.bottom = `${pos(m.min)}%`; bar.style.height = `${pos(m.max) - pos(m.min)}%`;
      bar.style.background = `linear-gradient(0deg, ${heat(m.min)}, ${heat(m.max)})`;
      col.append(bar);
      if (y) { const t = h("i", "th-mo__in"); t.style.bottom = `${pos(y.indoor_peak)}%`; col.append(t); }
      b.append(
        h("span", "th-mo__t", `${Math.round(m.max)}°`),
        col,
        h("span", "th-mo__n", m.name),
        h("span", "th-mo__c", y ? `${y.comfort_hours}h` : ""),
      );
      b.addEventListener("click", () => {
        this.st.month = m.month;
        this.seasonChips?.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", "false"));
        this.load();
      });
      row.append(b);
    }
    box.append(row);
  }

  rooms() { return (this.data?.rooms || []).filter((x) => x.level === this.o.level); }
  val(r, hour) { return (this.st.feel ? r.feels : r.temps)[hour]; }

  render() {
    const d = this.data, sm = d.summary, cl = d.climate;
    this.head.innerHTML = "";
    const stat = (k, v, sub) => {
      const b = h("div", "th-stat");
      b.append(h("span", "th-stat__k", k), h("b", null, v));
      if (sub) b.append(h("span", "th-stat__s", sub));
      return b;
    };
    const zoneTag = cl.ecbc_zone ? ` · ${cl.ecbc_zone}` : "";
    const psychro = [
      `${cl.humidity}% RH`,
      cl.wet_bulb != null ? `WB ${cl.wet_bulb}°` : null,
      cl.heat_index_peak != null ? `HI ${cl.heat_index_peak}°` : null,
      `${cl.wind} ${cl.wind_10m ?? cl.wind_speed}m/s`,
    ].filter(Boolean).join(" · ");

    const acSub = sm.ac_tons
      ? `${sm.sensible_kw ?? 0} kW sens · ${sm.latent_kw ?? 0} kW lat`
      : "Comfortable without AC";

    this.head.append(
      stat(`${d.city} · ${d.month_name}${zoneTag}`, `${cl.min}–${cl.max}°C`, psychro),
      stat("Peak Indoor", sm.hottest ? `${sm.hottest.peak}°C` : "—",
        sm.hottest ? `${sm.hottest.name} at ${ampm(sm.hottest.hour)} · HI ${sm.hottest.heat_index ?? sm.peak_heat_index ?? sm.hottest.peak}°C` : ""),
      stat("Adaptive Comfort", `${sm.comfort_hours} h/d`,
        `IMAC ${d.comfort.low}–${d.comfort.high}°C · ${this.st.fans ? "fans active" : "still air"}`),
      stat("Cooling Load", sm.ac_tons ? `${sm.ac_tons} TR` : "0 TR", acSub),
    );
    this.paintPlan();
    this.paintHour();
    this.paintRoom();
    this.paintFixes();
    this.paintYear();
    this.paintTable();

    const cal = d.calibration || {};
    const calTxt = cal.cv_mae_c != null
      ? `Calibrated 3-node ISO 13790 + RidgeCV across ${cal.cities || 38} Indian cities (CV MAE ${cal.cv_mae_c}°C)`
      : "3-node RC thermal balance";
    this.note.textContent = `${calTxt} · IMD 1991–2020 normals · ${d.comfort.model} · ABL wind + CIBSE AM10 airflow.`;
  }

  paintPlan() {
    const rooms = this.rooms();
    this.planBox.innerHTML = "";
    if (!rooms.length) { this.planBox.append(h("p", "th-empty", "No indoor rooms on this floor.")); return; }
    const pts = rooms.flatMap((r) => r.polygon);
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    const pad = 2.0;
    const x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad, y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad;
    const svg = s("svg", { viewBox: `${x0} ${-y1} ${x1 - x0} ${y1 - y0}`, class: "th-svg", preserveAspectRatio: "xMidYMid meet" });
    this.svgBox = { x0, x1, y0, y1 };
    this.polys = new Map();
    const cam = this.st.look === "camera";
    this.planBox.classList.toggle("is-camera", cam);
    if (cam) {
      this.camImg = s("image", { x: x0, y: -y1, width: x1 - x0, height: y1 - y0, preserveAspectRatio: "none", class: "th-cam" });
      svg.append(this.camImg);
      this.prepCamera();
    } else this.cam = null;
    const fs = Math.max(0.32, Math.min(0.55, (x1 - x0) / 26));
    for (const r of rooms) {
      const g = s("g", { class: "th-rm", tabindex: "0", role: "button", "aria-label": r.name });
      const poly = s("polygon", { points: r.polygon.map((p) => `${p[0]},${-p[1]}`).join(" ") });
      const name = s("text", { x: r.centre[0], y: -r.centre[1] - fs * 0.55, "font-size": fs * 0.62, class: "th-rm__n" });
      name.textContent = r.name.toUpperCase();
      const t = s("text", { x: r.centre[0], y: -r.centre[1] + fs * 0.75, "font-size": fs * 1.35, class: "th-rm__t" });
      g.append(poly, name, t);
      const pick = () => { this.st.room = r.id; this.paintHour(); this.paintRoom(); this.paintTable(); };
      g.addEventListener("click", pick);
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
      svg.append(g);
      this.polys.set(r.id, { g, poly, t, r });
    }
    this.sunG = s("g", { class: "th-sun" });
    svg.append(this.sunG);
    const nx = x1 - 1.0, ny = -y1 + 1.1;
    const north = s("g", { class: "th-north" });
    north.append(s("path", { d: `M ${nx} ${ny - 0.55} L ${nx + 0.3} ${ny + 0.32} L ${nx} ${ny + 0.14} L ${nx - 0.3} ${ny + 0.32} Z` }));
    const nt = s("text", { x: nx, y: ny + 1.0, "font-size": 0.4 }); nt.textContent = "N";
    north.append(nt);
    svg.append(north);
    this.planBox.append(svg);

    this.probe = h("div", "th-probe"); this.probe.hidden = true;
    this.planBox.append(this.probe);
    svg.addEventListener("pointermove", (e) => {
      if (!this.cam?.field) { this.probe.hidden = true; return; }
      const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
      const m = pt.matrixTransform(svg.getScreenCTM().inverse());
      const c = this.cam, i = Math.floor((m.x - c.x0) / c.cell), jj = c.H - 1 - Math.floor((-m.y - c.y0) / c.cell);
      if (i < 0 || i >= c.W || jj < 0 || jj >= c.H) { this.probe.hidden = true; return; }
      const v = c.field[jj * c.W + i];
      const b = this.planBox.getBoundingClientRect();
      this.probe.hidden = false;
      this.probe.textContent = `${v.toFixed(1)}°C`;
      this.probe.style.left = `${e.clientX - b.left + 12}px`; this.probe.style.top = `${e.clientY - b.top - 28}px`;
    });
    svg.addEventListener("pointerleave", () => { this.probe.hidden = true; });
  }

  prepCamera() {
    const rooms = this.rooms(), { x0, x1, y0, y1 } = this.svgBox;
    const cell = Math.max(0.06, Math.min(0.12, (x1 - x0) / 220));
    const W = Math.ceil((x1 - x0) / cell), H = Math.ceil((y1 - y0) / cell);
    const owner = new Int16Array(W * H).fill(-1);
    rooms.forEach((r, ri) => {
      const xs = r.polygon.map((p) => p[0]), ys = r.polygon.map((p) => p[1]);
      const i0 = Math.max(0, Math.floor((Math.min(...xs) - x0) / cell)), i1 = Math.min(W - 1, Math.ceil((Math.max(...xs) - x0) / cell));
      const j0 = Math.max(0, Math.floor((Math.min(...ys) - y0) / cell)), j1 = Math.min(H - 1, Math.ceil((Math.max(...ys) - y0) / cell));
      for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) {
        if (inPoly(x0 + (i + 0.5) * cell, y0 + (j + 0.5) * cell, r.polygon)) owner[j * W + i] = ri;
      }
    });
    const faces = [];
    rooms.forEach((r, ri) => (r.faces || []).forEach((f) => faces.push({ ri, f })));
    const terms = new Array(W * H);
    for (let j = 0; j < H; j++) for (let i = 0; i < W; i++) {
      const k = j * W + i, px = x0 + (i + 0.5) * cell, py = y0 + (j + 0.5) * cell, own = owner[k];
      const list = [];
      faces.forEach(({ ri, f }, fi) => {
        const d = segDist(px, py, f.a, f.b);
        if (own >= 0) {
          if (ri !== own || d > 2.2) return;
          list.push([0, fi, d < 0.14 ? 1.2 : Math.exp(-d / 0.45) * 0.55]);
          if (f.glass) for (const w of f.windows) {
            const dw = segDist(px, py, w.a, w.b);
            if (dw < 2.6) list.push([1, fi, Math.exp(-dw / 0.7) * 0.8]);
          }
        } else if (d < 1.6) list.push([2, fi, d < 0.16 ? 1.2 : Math.exp(-d / 0.35) * 0.6]);
      });
      terms[k] = list;
    }
    this.cam = { x0, y0, cell, W, H, owner, terms, faces, rooms };
    for (const [k, v] of Object.entries({ x: x0, y: -(y0 + H * cell), width: W * cell, height: H * cell })) this.camImg.setAttribute(k, v);
    const vals = [];
    for (const r of rooms) {
      vals.push(...r.temps);
      if (r.ceiling) vals.push(...r.ceiling.map((t, h) => r.temps[h] + 0.2 * (t - r.temps[h])));
      for (const f of r.faces || []) { vals.push(...f.inside); if (f.glass) vals.push(...f.glass); }
    }
    this.cam.lo = Math.floor(Math.min(...vals) - 1.5);
    this.cam.hi = Math.ceil(Math.max(...vals) + 1.5);
    const c1 = document.createElement("canvas"); c1.width = W; c1.height = H;
    const c2 = document.createElement("canvas"); c2.width = W * 3; c2.height = H * 3;
    this.cam.small = c1; this.cam.big = c2;
  }

  drawCamera(hour) {
    const c = this.cam, d = this.data;
    const { W, H, owner, terms, faces, rooms, lo, hi } = c;
    const field = c.field || (c.field = new Float32Array(W * H));
    const ground = d.ground[hour];
    const ctx = c.small.getContext("2d");
    const img = ctx.createImageData(W, H);
    for (let j = 0; j < H; j++) for (let i = 0; i < W; i++) {
      const k = j * W + i, own = owner[k];
      let base;
      const rf = own >= 0 && this.fields?.rooms.get(rooms[own].id);
      const fv = rf ? this.fieldAt(rf, c.x0 + (i + 0.5) * c.cell, c.y0 + (j + 0.5) * c.cell, hour) : null;
      if (fv != null) {
        const kk = (H - 1 - j) * W + i;
        field[kk] = fv;
        const [r, g, b] = iron((fv - lo) / (hi - lo));
        img.data[kk * 4] = r; img.data[kk * 4 + 1] = g; img.data[kk * 4 + 2] = b; img.data[kk * 4 + 3] = 255;
        continue;
      }
      if (own >= 0) {
        const r = rooms[own], ta = r.temps[hour];
        base = r.ceiling ? ta + 0.2 * (r.ceiling[hour] - ta) : ta;
      } else base = ground;
      let acc = 0, sw = 0;
      for (const [kind, fi, w] of terms[k]) {
        const f = faces[fi].f;
        const t = kind === 0 ? f.inside[hour] : kind === 1 ? f.glass[hour] : f.outside[hour];
        acc += w * (t - base); sw += w;
      }
      const v = base + (sw > 1 ? acc / sw : acc);
      const kk = (H - 1 - j) * W + i;
      field[kk] = v;
      const [r, g, b] = iron((v - lo) / (hi - lo));
      img.data[kk * 4] = r; img.data[kk * 4 + 1] = g; img.data[kk * 4 + 2] = b; img.data[kk * 4 + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    const big = c.big.getContext("2d");
    big.filter = "blur(2.5px)";
    big.imageSmoothingEnabled = true;
    big.drawImage(c.small, 0, 0, c.big.width, c.big.height);
    big.filter = "none";
    this.camImg.setAttribute("href", c.big.toDataURL("image/png"));
  }

  paintHour() {
    if (!this.data) return;
    const hour = this.st.hour, d = this.data;
    this.slider.value = String(hour);
    const sun = d.sun[hour];
    const rhNow = d.outdoor_rh ? ` · ${d.outdoor_rh[hour]}% RH` : "";
    this.clock.textContent = `${ampm(hour)} · Out ${d.outdoor[hour]}°C${rhNow}${sun.altitude > 0 ? ` · Sun ${Math.round(sun.altitude)}° ${compass(sun.azimuth)}` : " · Night"}`;
    const cam = this.st.look === "camera" && this.cam;
    if (cam && this.fields && !this.cam.scaled) { this.scaleCamera(); this.cam.scaled = true; }
    if (cam) this.drawCamera(hour);
    if (this.st.rightTab === "ir") {
      if (this.zoom?.r.id !== this.st.room) this.paintZoom(); else this.drawZoom();
    }
    this.keyRamp.classList.toggle("is-iron", !!cam);
    this.keyLo.textContent = cam ? `${this.cam.lo}°C` : "Cooler";
    this.keyHi.textContent = cam ? `${this.cam.hi}°C` : "Hotter";
    for (const { poly, t, r, g } of this.polys?.values() || []) {
      const v = this.val(r, hour);
      poly.setAttribute("fill", cam ? "transparent" : heat(v));
      t.textContent = `${v.toFixed(1)}°`;
      g.classList.toggle("is-on", r.id === this.st.room);
    }
    this.planBox.setAttribute("aria-label", `Room temperatures at ${ampm(hour)}`);
    this.sunG.innerHTML = "";
    if (sun.altitude > 0 && this.svgBox) {
      const { x0, x1, y0, y1 } = this.svgBox;
      const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
      const a = (sun.azimuth - (d.north_angle || 0)) * Math.PI / 180;
      const R = Math.min(x1 - x0, y1 - y0) / 2 - 0.5;
      const sx = cx + Math.sin(a) * R, sy = cy + Math.cos(a) * R;
      const disc = s("circle", { cx: sx, cy: -sy, r: 0.42 });
      const ray = s("line", { x1: sx, y1: -sy, x2: sx - Math.sin(a) * 1.35, y2: -(sy - Math.cos(a) * 1.35) });
      this.sunG.append(ray, disc);
    }
    this.paintChartCursor();
  }

  paintRoom() {
    const d = this.data; if (!d) return;
    const r = this.rooms().find((x) => x.id === this.st.room) || this.rooms()[0];
    this.chartBox.innerHTML = ""; this.roomBox.innerHTML = "";
    if (!r) return;

    this.inspTitle.innerHTML = "";
    this.inspTitle.append(
      h("b", null, r.name),
      h("span", null, `${r.peak}°C peak · ${r.low}°C low · HI ${r.peak_heat_index ?? r.peak}°C · ${r.comfort_hours}h comfy`),
    );

    // 24-hour temperature curve
    const W = 380, H = 178, L = 32, B = 22, T = 10;
    const all = this.rooms().flatMap((x) => (this.st.feel ? x.feels : x.temps)).concat(d.outdoor, [d.comfort.low, d.comfort.high]);
    const lo = Math.floor(Math.min(...all) - 1), hi = Math.ceil(Math.max(...all) + 1);
    const X = (i) => L + (i / 23) * (W - L - 8), Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "th-chart__svg", role: "img", "aria-label": `${r.name} through the day` });
    svg.append(s("rect", { x: L, y: Y(d.comfort.high), width: W - L - 8, height: Y(d.comfort.low) - Y(d.comfort.high), class: "th-band" }));
    for (let v = Math.ceil(lo / 2) * 2; v <= hi; v += 2) {
      svg.append(s("line", { x1: L, x2: W - 8, y1: Y(v), y2: Y(v), class: "th-gridl" }));
      const tx = s("text", { x: L - 5, y: Y(v) + 3, class: "th-axis", "text-anchor": "end" }); tx.textContent = `${v}°`; svg.append(tx);
    }
    for (const i of [0, 6, 12, 18, 23]) {
      const tx = s("text", { x: X(i), y: H - 6, class: "th-axis", "text-anchor": "middle" }); tx.textContent = hr(i).slice(0, 2); svg.append(tx);
    }
    const line = (vals, cls) => s("polyline", { points: vals.map((v, i) => `${X(i)},${Y(v)}`).join(" "), class: cls });
    for (const x of this.rooms()) if (x.id !== r.id) svg.append(line(this.st.feel ? x.feels : x.temps, "th-l th-l--other"));
    svg.append(line(d.outdoor, "th-l th-l--out"));
    svg.append(line(this.st.feel ? r.feels : r.temps, "th-l th-l--me"));
    this.cursor = s("line", { y1: T, y2: H - B, class: "th-cursor" });
    this.dot = s("circle", { r: 3.5, class: "th-dot" });
    svg.append(this.cursor, this.dot);
    this.chartX = X; this.chartY = Y; this.chartRoom = r;

    svg.addEventListener("pointermove", (e) => {
      if (!(e.buttons & 1)) return;
      const b = svg.getBoundingClientRect();
      const i = Math.round(((e.clientX - b.left) / b.width * W - L) / (W - L - 8) * 23);
      this.st.hour = Math.max(0, Math.min(23, i)); this.stop(); this.paintHour();
    });
    const legend = h("div", "th-legend");
    legend.append(
      h("span", "th-lg th-lg--me", `${r.name}${this.st.feel ? " (feels)" : ""}`),
      h("span", "th-lg th-lg--out", "Outdoors"),
      h("span", "th-lg th-lg--band", `IMAC ${d.comfort.low}–${d.comfort.high}°`),
    );
    this.chartBox.append(svg, legend);
    this.paintChartCursor();
    if (this.st.rightTab === "ir") this.paintZoom();

    // Heat balance at peak hour (filter zero rows for cleanliness)
    const parts = PARTS
      .map(([k, name]) => [k, name, r.at_peak[k] || 0])
      .filter(([k, , v]) => Math.abs(v) >= 10 || (k !== "ground" && k !== "roof") || (k === "roof" && r.roof_exposed));
    const top = Math.max(100, ...parts.map(([, , v]) => Math.abs(v)));
    const card = this.roomBox;
    card.append(h("span", "th-card__k", `Heat balance at ${ampm(r.peak_hour)} (${r.name})`));
    for (const [, name, v] of parts) {
      const row = h("div", `th-bar${v < 0 ? " is-cool" : ""}`);
      const bar = h("i"); bar.style.setProperty("--f", (Math.abs(v) / top).toFixed(3));
      row.append(h("span", null, name), bar, h("span", "th-bar__n", `${v > 0 ? "+" : ""}${(v / 1000).toFixed(2)} kW`));
      card.append(row);
    }

    // Compact telemetry line
    const meta = h("div", "th-meta");
    const vent = { cross: "Cross-vent", single: "Single-sided", borrowed: "Borrowed air", sealed: "Sealed" }[r.ventilation] || r.ventilation;
    meta.append(
      h("span", null, `${r.ach} ACH · ${vent}`),
      h("span", null, r.facing.length ? `Glass ${r.facing.join("/")}` : "Interior room"),
      h("span", null, r.roof_exposed ? "Top slab exposed" : "Floor above"),
      h("span", r.ac_tons ? "is-ac" : null, r.ac_tons ? `AC ${r.ac_tons} TR (${(r.cooling_w / 1000).toFixed(1)} kW)` : "No AC needed"),
    );
    card.append(meta);
  }

  paintChartCursor() {
    if (!this.cursor || !this.chartRoom) return;
    const i = this.st.hour, x = this.chartX(i);
    this.cursor.setAttribute("x1", x); this.cursor.setAttribute("x2", x);
    this.dot.setAttribute("cx", x); this.dot.setAttribute("cy", this.chartY(this.val(this.chartRoom, i)));
  }

  paintFixes() {
    const d = this.data, box = this.fixBox;
    box.innerHTML = "";
    box.append(h("span", "th-card__k", "Measured Passive Upgrades"));
    if (!d.fixes.length) {
      box.append(h("p", "th-empty", "Envelope and ventilation are already near passive optimum for this season."));
      return;
    }
    const list = h("div", "th-fixes__list");
    for (const f of d.fixes) {
      const b = h("button", "th-fix"); b.type = "button";
      const delta = [
        f.peak_drop > 0 && `−${f.peak_drop}°C peak`,
        f.comfort_gain > 0 && `+${f.comfort_gain}h comfy`,
      ].filter(Boolean).join(" · ");
      b.append(h("span", null, f.label), h("b", null, delta));
      b.title = "Apply this upgrade and re-simulate";
      b.addEventListener("click", () => {
        Object.assign(this.st, f.change);
        this.stop(); this.root.innerHTML = ""; this.build(); this.load();
      });
      list.append(b);
    }
    box.append(list);
  }

  paintTable() {
    const box = this.table;
    box.innerHTML = "";
    box.append(h("span", "th-card__k", "Floor Room Schedule"));
    const t = h("table", "th-tbl");
    const head = h("tr");
    for (const c of ["Room", "Peak", "Heat Index", "Low", "Comfort", "Ventilation", "AC"]) head.append(h("th", null, c));
    t.append(head);
    for (const r of [...this.rooms()].sort((a, b) => b.peak - a.peak)) {
      const tr = h("tr", r.id === this.st.room ? "is-on" : null);
      const sw = h("i", "th-sw"); sw.style.background = heat(r.peak);
      const name = h("td"); name.append(sw, document.createTextNode(r.name));
      const acCell = h("td", null, r.ac_tons ? `${r.ac_tons} TR` : "—");
      if (r.ac_tons) acCell.title = `Sensible ${(r.cooling_sensible_w / 1000).toFixed(2)} kW · Latent ${(r.cooling_latent_w / 1000).toFixed(2)} kW`;
      tr.append(
        name,
        h("td", null, `${r.peak}° · ${ampm(r.peak_hour)}`),
        h("td", null, `${r.peak_heat_index ?? r.peak}°`),
        h("td", null, `${r.low}°`),
        h("td", null, `${r.comfort_hours} h`),
        h("td", null, `${r.ach} ACH`),
        acCell,
      );
      tr.addEventListener("click", () => { this.st.room = r.id; this.paintHour(); this.paintRoom(); this.paintTable(); });
      t.append(tr);
    }
    box.append(t);
  }

  play() {
    if (this.timer) { this.stop(); return; }
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) { this.st.hour = (this.st.hour + 1) % 24; this.paintHour(); return; }
    this.playBtn.textContent = "Pause";
    this.timer = setInterval(() => { this.st.hour = (this.st.hour + 1) % 24; this.paintHour(); }, 650);
  }

  stop() { clearInterval(this.timer); this.timer = 0; this.playBtn.textContent = "Play"; }
}

function compass(b) {
  return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(((b % 360) + 360) % 360 / 45) % 8];
}
