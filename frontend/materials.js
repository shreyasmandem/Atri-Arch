/* Real surfaces for the exterior: brick courses, stone ashlar, timber
   boards, board-marked concrete, clay tile, standing-seam metal, paving,
   lawn and lime plaster.

   The model's meshes carry no texture coordinates, so each finish is drawn
   once into a small tileable canvas (in metres) and laid on by world
   position, projected from the three axes and blended by the face's normal.
   The texture only modulates brightness, so every colour the client picks
   still reads true: a sage brick is sage, with mortar joints. */

import * as THREE from "three";

const PX = 512;

// Value noise, tileable over the canvas.
function noise(seed, cells) {
  const r = (i, j) => {
    const x = Math.sin(((i % cells) + cells) % cells * 127.1 + (((j % cells) + cells) % cells) * 311.7 + seed * 74.7) * 43758.5453;
    return x - Math.floor(x);
  };
  const s = (t) => t * t * (3 - 2 * t);
  return (u, v) => {
    const x = u * cells, y = v * cells, i = Math.floor(x), j = Math.floor(y), fx = s(x - i), fy = s(y - j);
    const a = r(i, j), b = r(i + 1, j), c = r(i, j + 1), d = r(i + 1, j + 1);
    return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * fx * fy;
  };
}

function bake(fn) {
  const c = document.createElement("canvas");
  c.width = c.height = PX;
  const g = c.getContext("2d");
  const img = g.createImageData(PX, PX);
  for (let y = 0; y < PX; y++) {
    for (let x = 0; x < PX; x++) {
      const v = Math.max(0, Math.min(1, fn(x / PX, y / PX))) * 255;
      const k = (y * PX + x) * 4;
      img.data[k] = img.data[k + 1] = img.data[k + 2] = v;
      img.data[k + 3] = 255;
    }
  }
  g.putImageData(img, 0, 0);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.NoColorSpace;
  t.anisotropy = 8;
  t.generateMipmaps = true;
  t.minFilter = THREE.LinearMipmapLinearFilter;
  return t;
}

// A stable random number per tile of a pattern.
const hash = (a, b) => { const x = Math.sin(a * 91.3 + b * 47.9) * 15731.743; return x - Math.floor(x); };

// Each pattern covers one canvas; `size` is how many metres that canvas spans.
const PATTERNS = {
  // Running-bond brick: 12 courses and four bricks to a metre, pale mortar.
  brick: { size: 1.0, fn: () => {
    const n = noise(1, 64), m = noise(2, 8);
    return (u, v) => {
      const row = Math.floor(v * 12), fv = v * 12 - row;
      const off = row % 2 ? 0.5 : 0;
      const col = Math.floor(u * 4 + off), fu = u * 4 + off - col;
      const joint = fv < 0.11 || fu < 0.035;
      if (joint) return 0.76 + n(u, v) * 0.06;
      return 0.38 + hash(row, col) * 0.18 + (n(u, v) - 0.5) * 0.12 + (m(u, v) - 0.5) * 0.06;
    };
  } },
  // Coursed ashlar: rows of different heights, blocks of different lengths.
  stone: { size: 1.6, fn: () => {
    const n = noise(3, 48), f = noise(4, 160);
    const rows = [0, 0.18, 0.42, 0.56, 0.8, 1];
    return (u, v) => {
      let r = 0; while (v >= rows[r + 1]) r++;
      const fv = (v - rows[r]) / (rows[r + 1] - rows[r]);
      const len = 0.22 + hash(r, 7) * 0.18, x = u / len + hash(r, 3) * 3, c = Math.floor(x), fu = x - c;
      if (fv < 0.05 || fv > 0.97 || fu < 0.018) return 0.3;
      return 0.42 + hash(r, c) * 0.2 + (n(u, v) - 0.5) * 0.14 + (f(u, v) - 0.5) * 0.1;
    };
  } },
  // Horizontal boards with shadow gaps and a running grain.
  timber: { size: 1.0, fn: () => {
    const n = noise(5, 24), g = noise(6, 200);
    return (u, v) => {
      const row = Math.floor(v * 8), fv = v * 8 - row;
      if (fv < 0.05) return 0.18;
      const grain = Math.sin((u * 40 + n(u * 0.3, v) * 6 + hash(row, 1) * 9) * Math.PI) * 0.05;
      return 0.44 + hash(row, 2) * 0.14 + grain + (g(u, v * 0.2) - 0.5) * 0.12;
    };
  } },
  // Board-marked concrete: faint plank lines, tie holes, a mottled cure.
  concrete: { size: 1.2, fn: () => {
    const n = noise(7, 12), f = noise(8, 180), g = noise(9, 300);
    return (u, v) => {
      const row = v * 6, fv = row - Math.floor(row);
      const line = fv < 0.02 ? -0.08 : 0;
      const hx = u * 2 - Math.floor(u * 2) - 0.5, hy = v * 2 - Math.floor(v * 2) - 0.5;
      const hole = hx * hx + hy * hy < 0.0009 ? -0.22 : 0;
      return 0.5 + (n(u, v) - 0.5) * 0.18 + (f(u, v) - 0.5) * 0.08 + (g(u, v * 0.15) - 0.5) * 0.06 + line + hole;
    };
  } },
  // Lime plaster: soft blotches and a fine trowel grain, nothing more.
  plaster: { size: 2.0, fn: () => {
    const n = noise(10, 6), f = noise(11, 90), g = noise(12, 260);
    return (u, v) => 0.5 + (n(u, v) - 0.5) * 0.16 + (f(u, v) - 0.5) * 0.07 + (g(u, v) - 0.5) * 0.05;
  } },
  // Clay tile: overlapping courses, each darker at its lower lip.
  tile: { size: 1.0, fn: () => {
    const n = noise(13, 40);
    return (u, v) => {
      const row = Math.floor(v * 4), fv = v * 4 - row;
      const off = row % 2 ? 0.5 : 0, x = u * 5 + off, c = Math.floor(x), fu = x - c;
      const lip = fv > 0.9 ? 0.2 : 0.62 - fv * 0.24;
      const ridge = Math.sin(fu * Math.PI) * 0.1;
      return lip + ridge + hash(row, c) * 0.08 + (n(u, v) - 0.5) * 0.08;
    };
  } },
  // Standing-seam metal: a bright seam and its shadow every half metre.
  seam: { size: 1.0, fn: () => {
    const n = noise(14, 30);
    return (u, v) => {
      const fu = u * 2 - Math.floor(u * 2);
      const s = fu < 0.012 ? 0.85 : fu < 0.035 ? 0.3 : 0.5 + (fu - 0.5) * 0.04;
      return s + (n(u, v) - 0.5) * 0.05;
    };
  } },
  // Square pavers with sand joints.
  paving: { size: 1.2, fn: () => {
    const n = noise(15, 60);
    return (u, v) => {
      const x = u * 3, y = v * 3, fu = x - Math.floor(x), fv = y - Math.floor(y);
      if (fu < 0.03 || fv < 0.03) return 0.3;
      return 0.44 + hash(Math.floor(x), Math.floor(y)) * 0.16 + (n(u, v) - 0.5) * 0.12;
    };
  } },
  // Gravel: a dense speckle of stones over a darker bed.
  gravel: { size: 0.8, fn: () => {
    const n = noise(19, 160), f = noise(20, 60), g = noise(21, 8);
    return (u, v) => { const k = n(u, v); return (k > 0.55 ? 0.62 : 0.36) + (f(u, v) - 0.5) * 0.18 + (g(u, v) - 0.5) * 0.1; };
  } },
  // Grass pavers: a concrete grid with turf showing through each cell.
  grass: { size: 1.2, fn: () => {
    const n = noise(22, 120);
    return (u, v) => {
      const x = u * 6, y = v * 6, fu = x - Math.floor(x), fv = y - Math.floor(y);
      return fu < 0.22 || fv < 0.22 ? 0.82 : 0.38 + (n(u, v) - 0.5) * 0.3;
    };
  } },
  // Solar panels: cells in a grid behind bright busbars.
  solar: { size: 1.0, fn: () => {
    const n = noise(23, 40);
    return (u, v) => {
      const x = u * 6, y = v * 10, fu = x - Math.floor(x), fv = y - Math.floor(y);
      if (fu < 0.04 || fv < 0.05) return 0.85;
      return 0.45 + (n(u, v) - 0.5) * 0.06 + (Math.abs(fu - 0.5) < 0.01 ? 0.15 : 0);
    };
  } },
  // Terracotta cladding tiles: slim fired tiles, half-bond, hairline joints.
  tiles: { size: 1.0, fn: () => {
    const n = noise(24, 90);
    return (u, v) => {
      const row = Math.floor(v * 13), fv = v * 13 - row;
      const off = row % 2 ? 0.5 : 0, x = u * 4 + off, c = Math.floor(x), fu = x - c;
      if (fv < 0.07 || fu < 0.02) return 0.3;
      return 0.4 + hash(row, c) * 0.22 + (n(u, v) - 0.5) * 0.08;
    };
  } },
  // ACP: large aluminium panels on a grid of dark shadow joints, a soft sheen.
  acpanel: { size: 2.4, fn: () => (u, v) => {
    const x = u * 2, y = v * 4, fu = x - Math.floor(x), fv = y - Math.floor(y);
    if (fu < 0.008 || fv < 0.016) return 0.16;
    return 0.47 + (fv - 0.5) * 0.06 + hash(Math.floor(x), Math.floor(y)) * 0.04;
  } },
  // Stacked slate: thin strips of random length, deep shadows between them.
  slate: { size: 1.0, fn: () => {
    const n = noise(25, 70);
    return (u, v) => {
      const row = Math.floor(v * 18), fv = v * 18 - row;
      const len = 0.12 + hash(row, 2) * 0.22, x = u / len + hash(row, 5) * 7, c = Math.floor(x), fu = x - c;
      if (fv < 0.14 || fu < 0.025) return 0.12;
      return 0.36 + hash(row, c) * 0.3 + (n(u, v) - 0.5) * 0.1;
    };
  } },
  // A glass curtain wall: the sky's gradient in each pane, faint reflections, and the mullion grid between.
  curtain: { size: 1.25, fn: () => {
    const n = noise(21, 6);
    return (u, v) => {
      const fu = u % 1, fv = (v * 0.4) % 1;
      if (fu < 0.035 || fu > 0.965) return 0.22;
      return 0.62 + (1 - fv) * 0.28 + (n(u, v) - 0.5) * 0.12 + (((u + v) * 3) % 1 < 0.08 ? 0.12 : 0);
    };
  } },
  // Weathering steel: rust mottled over large plates, streaked where rain runs down.
  corten: { size: 2.0, fn: () => {
    const n = noise(31, 6), f = noise(32, 48), r = noise(33, 160);
    return (u, v) => {
      const seam = (u * 2) % 1 < 0.012 || (v * 1.2) % 1 < 0.012 ? -0.18 : 0;
      return 0.52 + (n(u, v) - 0.5) * 0.36 + (f(u, v * 0.2) - 0.5) * 0.18 + (r(u, v) - 0.5) * 0.1 + seam;
    };
  } },
  // Lawn: patchy, with a fine blade grain.
  lawn: { size: 3.0, fn: () => {
    const n = noise(16, 8), f = noise(17, 120), g = noise(18, 400);
    return (u, v) => 0.5 + (n(u, v) - 0.5) * 0.3 + (f(u, v) - 0.5) * 0.16 + (g(u, v) - 0.5) * 0.14;
  } },
  // Interior veined marble: crisp organic veins across large honed slabs.
  marble: { size: 1.8, fn: () => {
    const n = noise(41, 6), f = noise(42, 24), g = noise(43, 80);
    return (u, v) => {
      const warp = n(u, v) * 2.2 + f(u, v) * 0.65;
      const vein = Math.pow(1 - Math.abs(Math.sin((u * 2.5 + v * 1.8 + warp) * Math.PI)), 9);
      const fine = Math.pow(1 - Math.abs(Math.sin((u * 5 - v * 3 + warp * 1.4) * Math.PI)), 12) * 0.5;
      const seam = (u * 2) % 1 < 0.008 || (v * 2) % 1 < 0.008 ? -0.10 : 0;
      return 0.54 - vein * 0.24 - fine * 0.14 + (g(u, v) - 0.5) * 0.05 + seam;
    };
  } },
  // Herringbone oak parquet: alternating 45° timber planks with warm grain.
  herringbone: { size: 1.0, fn: () => {
    const g = noise(44, 160);
    return (u, v) => {
      const a = (u + v) * 6, b = (u - v + 4) * 6;
      const ia = Math.floor(a), ib = Math.floor(b);
      const fa = a - ia, fb = b - ib;
      const dir = (ia + ib) % 2 === 0;
      const edge = dir ? (fa < 0.05 || fb < 0.025) : (fb < 0.05 || fa < 0.025);
      if (edge) return 0.24;
      const grain = Math.sin(((dir ? b : a) * 14 + hash(ia, ib) * 8) * Math.PI) * 0.05;
      return 0.46 + hash(ia, ib) * 0.16 + grain + (g(u, v) - 0.5) * 0.08;
    };
  } },
  // Artisan terrazzo: cast marble & stone aggregate chips over neutral cement.
  terrazzo: { size: 0.9, fn: () => {
    const n = noise(45, 16), f = noise(46, 54), g = noise(47, 140);
    return (u, v) => {
      const k1 = f(u, v), k2 = g(u, v);
      if (k1 > 0.78) return 0.28;
      if (k1 < 0.20) return 0.74;
      if (k2 > 0.82) return 0.36;
      return 0.52 + (n(u, v) - 0.5) * 0.10;
    };
  } },
  // Heritage Athangudi / Moroccan geometric cement tile.
  athangudi: { size: 0.6, fn: () => {
    const n = noise(48, 40);
    return (u, v) => {
      const x = (u * 2) % 1, y = (v * 2) % 1;
      if (x < 0.025 || y < 0.025) return 0.30;
      const dx = Math.abs(x - 0.5), dy = Math.abs(y - 0.5);
      const diamond = Math.abs(dx + dy - 0.36) < 0.045;
      const centre = Math.hypot(dx, dy) < 0.12;
      const corner = Math.hypot(Math.min(x, 1 - x), Math.min(y, 1 - y)) < 0.15;
      const base = (diamond || centre || corner) ? 0.72 : 0.42;
      return base + (n(u, v) - 0.5) * 0.08;
    };
  } },
  // Vertical fluted timber panelling: rhythmic half-round flutes with deep shadow grooves.
  fluted: { size: 0.8, fn: () => {
    const g = noise(49, 140);
    return (u, v) => {
      const f = (u * 14) % 1;
      const rib = Math.sin(f * Math.PI);
      return 0.24 + rib * 0.46 + (g(u * 0.2, v) - 0.5) * 0.08;
    };
  } },
  // Hand-brushed mineral limewash: broad organic tonal clouding.
  limewash: { size: 2.2, fn: () => {
    const a = noise(50, 5), b = noise(51, 14), c = noise(52, 64);
    return (u, v) => 0.50 + (a(u, v) - 0.5) * 0.24 + (b(u, v) - 0.5) * 0.12 + (c(u, v) - 0.5) * 0.06;
  } },
  // Woven upholstery linen / bouclé textile.
  fabric: { size: 0.45, fn: () => {
    const n = noise(53, 80);
    return (u, v) => {
      const wx = Math.sin(u * 120 * Math.PI) * 0.06;
      const wy = Math.sin(v * 120 * Math.PI) * 0.06;
      return 0.50 + wx + wy + (n(u, v) - 0.5) * 0.12;
    };
  } },
  // Woven dhurrie / kilim rug with framed border & geometric diamond medallion.
  rug_weave: { size: 1.8, fn: () => {
    const n = noise(54, 60);
    return (u, v) => {
      const weave = Math.sin(u * 110 * Math.PI) * 0.03 + Math.sin(v * 68 * Math.PI) * 0.04;
      const bu = Math.min(u, 1 - u), bv = Math.min(v, 1 - v);
      const b = Math.min(bu, bv);
      if (b < 0.055) return 0.34 + weave + (n(u, v) - 0.5) * 0.08;
      if (b < 0.085) return 0.72 + weave;
      const dx = Math.abs(u - 0.5), dy = Math.abs(v - 0.5);
      const dia1 = Math.abs(dx + dy - 0.28) < 0.032;
      const dia2 = Math.abs(dx + dy - 0.14) < 0.025;
      const ctr = Math.hypot(dx, dy) < 0.055;
      const motif = (dia1 || dia2 || ctr) ? 0.74 : 0.48;
      return motif + weave + (n(u, v) - 0.5) * 0.08;
    };
  } },
  // Crisp glazed running-bond subway tile for bathrooms & kitchen backsplashes.
  subway: { size: 0.9, fn: () => {
    const n = noise(61, 48);
    return (u, v) => {
      const row = Math.floor(v * 9), fv = v * 9 - row;
      const off = row % 2 ? 0.5 : 0;
      const col = Math.floor(u * 4 + off), fu = u * 4 + off - col;
      if (fv < 0.06 || fu < 0.025) return 0.32;
      const bevel = (fv > 0.88 || fu > 0.94) ? 0.08 : 0.0;
      return 0.52 + bevel + hash(row, col) * 0.06 + (n(u, v) - 0.5) * 0.05;
    };
  } },
  // Soft vertical drapery pleats & linen grain for curtains.
  drape: { size: 0.65, fn: () => {
    const n = noise(62, 72);
    return (u, v) => {
      const pleat = Math.sin(u * 10 * Math.PI) * 0.14;
      const weave = Math.sin(v * 140 * Math.PI) * 0.025;
      return 0.52 + pleat + weave + (n(u, v) - 0.5) * 0.06;
    };
  } },
  // Gallery artwork compositions: minimal arch, botanical leaf, heritage medallion, modern abstract.
  art_minimal: { size: 1.1, fn: () => {
    const n = noise(63, 40);
    return (u, v) => {
      const arch = Math.hypot((u - 0.5) * 1.15, Math.max(0, v - 0.42)) < 0.34 && v > 0.16;
      const sun = Math.hypot(u - 0.52, v - 0.34) < 0.11;
      const base = sun ? 0.82 : arch ? 0.32 : 0.64;
      return base + (n(u, v) - 0.5) * 0.09;
    };
  } },
  art_botanical: { size: 1.1, fn: () => {
    const n = noise(64, 48);
    return (u, v) => {
      const stem = Math.abs(u - 0.5 - Math.sin(v * 3.1) * 0.06) < 0.012 && v > 0.14 && v < 0.90;
      const leaf = (Math.hypot((u - 0.38) * 1.6, (v - 0.42) * 1.0) < 0.14)
                || (Math.hypot((u - 0.63) * 1.6, (v - 0.56) * 1.0) < 0.14)
                || (Math.hypot((u - 0.40) * 1.5, (v - 0.70) * 1.1) < 0.12)
                || (Math.hypot((u - 0.60) * 1.7, (v - 0.30) * 1.1) < 0.11);
      const base = (stem || leaf) ? 0.28 : 0.72;
      return base + (n(u, v) - 0.5) * 0.08;
    };
  } },
  art_heritage: { size: 1.1, fn: () => {
    const n = noise(65, 36);
    return (u, v) => {
      const dx = u - 0.5, dy = v - 0.5, rad = Math.hypot(dx, dy);
      const ring = Math.abs(rad - 0.32) < 0.025 || Math.abs(rad - 0.19) < 0.02;
      const petal = Math.abs(Math.sin(Math.atan2(dy, dx) * 6)) * 0.07 + 0.22 > rad && rad > 0.09;
      const frame = Math.min(u, 1 - u, v, 1 - v) < 0.06;
      const base = frame ? 0.26 : ring ? 0.84 : petal ? 0.36 : 0.60;
      return base + (n(u, v) - 0.5) * 0.09;
    };
  } },
  art_gallery: { size: 1.1, fn: () => {
    const n = noise(66, 32);
    return (u, v) => {
      const blockA = u > 0.14 && u < 0.62 && v > 0.18 && v < 0.74;
      const blockB = Math.hypot(u - 0.66, v - 0.58) < 0.22;
      const line = Math.abs((u - 0.2) * 0.85 - (v - 0.25)) < 0.015;
      const base = line ? 0.86 : blockB ? 0.25 : blockA ? 0.44 : 0.74;
      return base + (n(u, v) - 0.5) * 0.08;
    };
  } },
  // Classic architectural wainscoting panel seams.
  wainscot: { size: 1.4, fn: () => {
    const n = noise(55, 24);
    return (u, v) => {
      const fu = (u * 2) % 1, fv = (v * 2) % 1;
      const mould = (fu > 0.08 && fu < 0.11) || (fu > 0.89 && fu < 0.92) || (fv > 0.08 && fv < 0.11) || (fv > 0.89 && fv < 0.92);
      return (mould ? 0.34 : 0.52) + (n(u, v) - 0.5) * 0.07;
    };
  } },
  // Large-format matte interior vitrified tile grid.
  tile_grid: { size: 1.2, fn: () => {
    const n = noise(56, 36);
    return (u, v) => {
      const fu = (u * 2) % 1, fv = (v * 2) % 1;
      if (fu < 0.015 || fv < 0.015) return 0.36;
      return 0.51 + (n(u, v) - 0.5) * 0.06;
    };
  } },
  // Rippled swimming-pool water caustics.
  water: { size: 1.8, fn: () => {
    const n1 = noise(57, 18);
    const n2 = noise(58, 34);
    return (u, v) => 0.44 + Math.sin(u * 12 + n1(u, v) * 4) * 0.14 + (n2(u, v) - 0.5) * 0.24;
  } },
};

// Material name (as the model names it) -> pattern and how strongly it shows.
const RULES = [
  [/int_floor_marble|int_counter_marble/, "marble", 0.72],
  [/int_floor_herringbone/, "herringbone", 0.78],
  [/int_floor_terrazzo/, "terrazzo", 0.75],
  [/int_floor_athangudi/, "athangudi", 0.82],
  [/int_floor_tile_grid/, "tile_grid", 0.55],
  [/int_floor_timber|int_timber/, "timber", 0.62],
  [/int_floor_paving/, "paving", 0.58],
  [/int_floor_stone/, "stone", 0.65],
  [/int_floor_concrete|int_accent_concrete/, "concrete", 0.65],
  [/int_floor_slate/, "slate", 0.82],
  [/int_floor_limewash|int_wall_limewash|int_accent_limewash/, "limewash", 0.55],
  [/int_accent_fluted/, "fluted", 0.82],
  [/int_accent_wainscot/, "wainscot", 0.58],
  [/int_accent_brick/, "brick", 0.90],
  [/int_accent_stone/, "stone", 0.82],
  [/int_subway_bath|int_subway_kit/, "subway", 0.62],
  [/int_art_botanical/, "art_botanical", 0.90],
  [/int_art_heritage/, "art_heritage", 0.92],
  [/int_art_gallery/, "art_gallery", 0.90],
  [/int_art/, "art_minimal", 0.88],
  [/int_drape/, "drape", 0.55],
  [/int_accent_fabric|int_fabric/, "fabric", 0.45],
  [/int_rug/, "rug_weave", 0.85],
  [/int_wall_plaster|int_accent_plaster/, "plaster", 0.32],
  [/terracotta_tile/, "tiles", 0.9],
  [/acp_panel/, "acpanel", 0.7],
  [/curtain_glass/, "curtain", 0.55],
  [/corten/, "corten", 0.9],
  [/slate_stack/, "slate", 0.95],
  [/brick/, "brick", 0.95],
  [/stone_cladding|compound_stone|plinth_stone/, "stone", 0.85],
  [/timber_boards|pergola_timber|main_door/, "timber", 0.7],
  [/board_concrete/, "concrete", 0.75],
  [/roof_tile/, "tile", 0.85],
  [/dark_metal|roof_metal/, "seam", 0.6],
  [/paving_concrete/, "concrete", 0.6],
  [/gravel/, "gravel", 0.9],
  [/boulder_stone/, "stone", 0.7],
  [/grass_pavers/, "grass", 0.9],
  [/solar_panel/, "solar", 0.8],
  [/paving/, "paving", 0.75],
  [/pool_water/, "water", 0.48],
  [/lawn/, "lawn", 0.9],
  [/^plaster$|compound_wall|concrete_band|roof_plate|roof_screed|stone_sill/, "plaster", 0.55],
];

// Physical micro-relief depth in metres for tangent-space screen-derivative bump:
// kept subtle (0.4 mm - 4 mm) so masonry/fluting catches sunlight cleanly while wood & fabric stay silky.
const BUMP_STRENGTH = {
  brick: 0.0040, stone: 0.0036, slate: 0.0042, fluted: 0.0034, tile: 0.0032, tiles: 0.0028,
  timber: 0.0008, herringbone: 0.0010, concrete: 0.0012, corten: 0.0014, gravel: 0.0022,
  paving: 0.0018, grass: 0.0018, subway: 0.0016, wainscot: 0.0018, seam: 0.0015,
  terrazzo: 0.0006, marble: 0.0004, plaster: 0.0005, limewash: 0.0005,
  fabric: 0.0006, rug_weave: 0.0012, drape: 0.0010, lawn: 0.0016, water: 0.0012,
};

const baked = {};
function texture(kind) {
  return (baked[kind] ||= bake(PATTERNS[kind].fn()));
}

/** Give a model's material its real surface with triplanar albedo, roughness &
 *  screen-space bump relief (preserving Blender smooth vertex normals). Idempotent. */
export function dress(mat) {
  if (!mat || mat.userData.dressed || !mat.isMeshStandardMaterial) return;
  const rule = RULES.find(([re]) => re.test(mat.name || ""));
  mat.userData.dressed = true;
  if (!rule) return;
  const [, kind, k] = rule;
  const tex = texture(kind);
  const scale = 1 / PATTERNS[kind].size;
  const bump = (BUMP_STRENGTH[kind] ?? 0.08) * k;
  const isFabric = /^(fabric|rug_weave|drape)$/.test(kind);
  const isWallOrStruct = /^(plaster|limewash|concrete|brick|stone|slate|wainscot|fluted|subway)$/.test(kind);
  mat.onBeforeCompile = (sh) => {
    sh.uniforms.triMap = { value: tex };
    sh.uniforms.triScale = { value: scale };
    sh.uniforms.triK = { value: k };
    sh.uniforms.triBump = { value: bump };
    sh.uniforms.triSheen = { value: isFabric ? 0.14 : 0.0 };
    sh.uniforms.triAO = { value: isWallOrStruct ? 1.0 : 0.35 };
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vTriP;\nvarying vec3 vTriN;")
      .replace("#include <fog_vertex>", "#include <fog_vertex>\n  vTriP = (modelMatrix * vec4(transformed, 1.0)).xyz;\n  vTriN = normalize(mat3(modelMatrix) * objectNormal);");
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", `#include <common>
uniform sampler2D triMap;
uniform float triScale;
uniform float triK;
uniform float triBump;
uniform float triSheen;
uniform float triAO;
varying vec3 vTriP;
varying vec3 vTriN;
float sampleTriH(vec3 pos, vec3 wn) {
  vec3 w = pow(abs(wn), vec3(6.0));
  w /= max(w.x + w.y + w.z, 1e-5);
  vec3 p = pos * triScale;
  return texture2D(triMap, vec2(p.z, -p.y)).r * w.x
       + texture2D(triMap, p.xz).r * w.y
       + texture2D(triMap, vec2(p.x, -p.y)).r * w.z;
}
// gary-hometown-3d mats.py: macro multi-octave world blotch (no surface is ever flat pure colour)
float macroSpot(vec3 p) {
  float a = sin(p.x * 0.91 + p.z * 0.63 + p.y * 0.47) * cos(p.z * 1.13 - p.x * 0.51);
  float b = sin(p.x * 2.17 - p.y * 1.71 + p.z * 1.43) * 0.5;
  return 0.5 + 0.32 * a + 0.18 * b;
}`)
      .replace("#include <map_fragment>", `#include <map_fragment>
  vec3 wnTri = normalize(vTriN);
  float triH = sampleTriH(vTriP, wnTri);
  diffuseColor.rgb *= mix(1.0, 0.34 + 1.32 * triH, triK);
  // Subtle organic tonal variation (spots) + physical albedo ceiling (0.04..0.84, no CG neon/chalk blowout)
  float mSpot = macroSpot(vTriP);
  diffuseColor.rgb *= (0.955 + 0.09 * mSpot);
  float maxC = max(diffuseColor.r, max(diffuseColor.g, diffuseColor.b));
  if (maxC > 0.80) {
    diffuseColor.rgb *= (0.80 + (maxC - 0.80) * 0.32) / maxC;
  }
  // Wall-floor & wall-ceiling architectural crevice AO (gary-hometown-3d grime/ao per 3.15 m storey)
  float isVert = 1.0 - smoothstep(0.35, 0.75, abs(wnTri.y));
  if (triAO > 0.05 && isVert > 0.05) {
    float storeyY = mod(max(0.0, vTriP.y), 3.15);
    float floorAO = 1.0 - (1.0 - smoothstep(0.0, 0.30, storeyY)) * 0.13 * triAO;
    float ceilAO  = 1.0 - smoothstep(2.68, 3.04, storeyY) * 0.09 * triAO;
    diffuseColor.rgb *= mix(1.0, floorAO * ceilAO, isVert);
  }`)
      .replace("#include <roughnessmap_fragment>", `#include <roughnessmap_fragment>
  // Never constant roughness (mats.py): combine micro-pattern + macro blotch variation
  roughnessFactor = clamp(roughnessFactor + (0.5 - triH) * 0.26 * triK + (mSpot - 0.5) * 0.09, 0.05, 0.98);`)
      .replace("#include <normal_fragment_maps>", `#include <normal_fragment_maps>
  if (triBump > 0.001) {
    vec3 vPos = -vViewPosition;
    vec3 dPdx = dFdx(vPos);
    vec3 dPdy = dFdy(vPos);
    vec3 r1 = cross(dPdy, normal);
    vec3 r2 = cross(normal, dPdx);
    float det = dot(dPdx, r1);
    if (abs(det) > 1e-8) {
      float dhx = dFdx(triH);
      float dhy = dFdy(triH);
      vec3 surfGrad = sign(det) * (dhx * r1 + dhy * r2);
      normal = normalize(abs(det) * normal - triBump * surfGrad);
    }
  }`)
      .replace("#include <dithering_fragment>", `
  if (triSheen > 0.01) {
    float ndv = clamp(dot(normalize(normal), normalize(vViewPosition)), 0.0, 1.0);
    gl_FragColor.rgb += diffuseColor.rgb * pow(1.0 - ndv, 3.0) * triSheen;
  }
  #include <dithering_fragment>`);
  };
  mat.customProgramCacheKey = () => `tri-pbr3-${kind}-${isFabric ? 1 : 0}`;
  mat.needsUpdate = true;
}

const swatchCache = new Map();
let swatchScratch = null;

/** A small swatch of a finish in a colour, for the customise controls.
 *  Returns a lightweight cached <img> (rendered via one shared offscreen canvas)
 *  so Chromium never hits GPU 2D-canvas eviction and turns swatches black. */
export function swatch(kind, hex, size = 72) {
  const k = PATTERNS[kind] ? kind : "plaster";
  const safeHex = /^#[0-9a-f]{6}$/i.test(String(hex || "")) ? String(hex).toLowerCase() : "#cccccc";
  const key = `${k}|${safeHex}|${size}`;
  let url = swatchCache.get(key);
  if (!url) {
    if (!swatchScratch) swatchScratch = document.createElement("canvas");
    swatchScratch.width = swatchScratch.height = size;
    const g = swatchScratch.getContext("2d", { willReadFrequently: true });
    const m = Math.min(PX, PX / PATTERNS[k].size);
    g.clearRect(0, 0, size, size);
    g.drawImage(texture(k).image, 0, 0, m, m, 0, 0, size, size);
    const img = g.getImageData(0, 0, size, size);
    const [r, gg, b] = [1, 3, 5].map((i) => parseInt(safeHex.slice(i, i + 2), 16));
    for (let i = 0; i < img.data.length; i += 4) {
      const f = 0.3 + 1.4 * (img.data[i] / 255);
      img.data[i] = Math.min(255, r * f);
      img.data[i + 1] = Math.min(255, gg * f);
      img.data[i + 2] = Math.min(255, b * f);
      img.data[i + 3] = 255;
    }
    g.putImageData(img, 0, 0);
    url = swatchScratch.toDataURL("image/png");
    swatchCache.set(key, url);
  }
  const el = document.createElement("img");
  el.src = url;
  el.width = size;
  el.height = size;
  el.alt = "";
  el.decoding = "async";
  return el;
}

/** A daylight sky for the exterior: a clear zenith fading into a warm haze. */
export function skyTexture() {
  const c = document.createElement("canvas");
  c.width = 4; c.height = 256;
  drawSkyForHour(c, 13.5);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function _lerpRgb(a, b, t) {
  const r = Math.round(a[0] + (b[0] - a[0]) * t);
  const g = Math.round(a[1] + (b[1] - a[1]) * t);
  const bl = Math.round(a[2] + (b[2] - a[2]) * t);
  return `rgb(${r},${g},${bl})`;
}

/** Paint a continuous time-of-day architectural sky gradient (6:00 sunrise -> 17:15 golden -> 20:30 night). */
export function drawSkyForHour(canvas, hour = 17.25) {
  const h = Math.max(5.5, Math.min(23.0, Number(hour) || 13.5));
  // Keyframes: [hour, zenithRGB, midRGB, horizonRGB, groundRGB]
  const keys = [
    [6.0,  [34, 48, 78],   [118, 102, 118], [229, 152, 108], [164, 122, 92]],
    [9.5,  [94, 138, 178], [170, 192, 206], [226, 221, 206], [204, 195, 176]],
    [13.5, [118, 154, 184],[190, 202, 202], [228, 221, 205], [214, 204, 185]],
    [16.5, [92, 122, 154], [174, 162, 152], [234, 186, 134], [186, 156, 122]],
    [17.5, [56, 74, 110],  [148, 116, 108], [238, 158, 96],  [148, 114, 86]],
    [18.6, [24, 34, 62],   [72, 62, 82],    [178, 102, 68],  [66, 54, 48]],
    [19.8, [12, 17, 32],   [24, 30, 50],    [48, 44, 56],    [24, 22, 22]],
    [22.5, [8, 11, 20],    [15, 19, 32],    [24, 26, 36],    [14, 13, 13]],
  ];
  let k0 = keys[0], k1 = keys[keys.length - 1];
  for (let i = 0; i < keys.length - 1; i++) {
    if (h >= keys[i][0] && h <= keys[i + 1][0]) { k0 = keys[i]; k1 = keys[i + 1]; break; }
  }
  const t = k1[0] > k0[0] ? (h - k0[0]) / (k1[0] - k0[0]) : 0;
  const g = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  const grad = g.createLinearGradient(0, 0, 0, H);
  grad.addColorStop(0.00, _lerpRgb(k0[1], k1[1], t));
  grad.addColorStop(0.46, _lerpRgb(k0[2], k1[2], t));
  grad.addColorStop(0.76, _lerpRgb(k0[3], k1[3], t));
  grad.addColorStop(1.00, _lerpRgb(k0[4], k1[4], t));
  g.fillStyle = grad;
  g.fillRect(0, 0, W, H);
  // Crisp pinpoint twilight/night stars above the horizon (high-res canvas avoids horizontal stretching!)
  if (h >= 19.0 && W >= 256) {
    const alpha = Math.min(0.85, (h - 19.0) / 1.6);
    let s = 1337;
    const rn = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    const hues = ["255,250,240", "220,234,255", "255,236,210", "238,244,255"];
    for (let i = 0; i < 160; i++) {
      const sx = rn() * W;
      const sy = rn() * H * 0.46;
      const sr = 0.45 + rn() * 0.85;
      const sa = alpha * (0.28 + rn() * 0.72) * (1.0 - (sy / (H * 0.5)) * 0.65);
      g.fillStyle = `rgba(${hues[i % hues.length]}, ${sa.toFixed(2)})`;
      g.beginPath();
      g.arc(sx, sy, sr, 0, Math.PI * 2);
      g.fill();
    }
  }
}

export function dynamicSkyTexture(hour = 17.25) {
  const c = document.createElement("canvas");
  c.width = 1024; c.height = 512;
  drawSkyForHour(c, hour);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t._canvas = c;
  return t;
}

let cachedGlowTex = null;
/** Soft radial additive light-bloom sprite for chandeliers, lamps & golden-hour sun. */
export function glowHaloTexture() {
  if (cachedGlowTex) return cachedGlowTex;
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  gr.addColorStop(0.0, "rgba(255, 240, 206, 0.95)");
  gr.addColorStop(0.22, "rgba(255, 204, 128, 0.45)");
  gr.addColorStop(0.55, "rgba(255, 168, 86, 0.12)");
  gr.addColorStop(1.0, "rgba(255, 150, 70, 0.0)");
  g.fillStyle = gr;
  g.fillRect(0, 0, 128, 128);
  cachedGlowTex = new THREE.CanvasTexture(c);
  cachedGlowTex.colorSpace = THREE.SRGBColorSpace;
  return cachedGlowTex;
}
