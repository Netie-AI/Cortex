"use strict";
/* The shelves in three dimensions, drawn by hand with WebGL2. No library, nothing fetched, no style sheet: this one file is all of it.

   Shelves.picture(el, json, {colour})   a read-only picture of what stock.picture() gives. For any page, also one without Netie
   Shelves.mount(el, {press, hover, moved, flat, look})   the same as a part of a page; gives a view:
     view.data({places, boxes, sides})     places: [code, building, aisle, bay, level, spot, "rack"|"floor"], boxes: [place, share of a full spot, seed, lot]. A lot that comes to another place is seen to be carried there
     view.paint(tones, soft)               the name of a tone for each box, see TONES
     view.light(boxes, places)             lights these and lets the rest go quiet; null for all as usual
     view.names([{box | place, text}])     names over boxes. Those that would lie on one another wait until there is room
     view.select(box, place)               a line round one box, or one empty place. null for none
     view.fly("whole" | "above" | {aisle} | {box} | {place} | {boxes})   moves the eye there; without motion where less motion is wanted
     view.walk(metres), view.turn(yaw, pitch), view.zoom(times), view.stats(), view.shot(), view.destroy(), view.kind: "solid" or "flat"
   How it is made: every load is at most three blocks and the seams, tape and labels of its cartons are worked out for each point, so 5,000
   spots are a handful of draw calls. The one lamp's shadow is drawn once, not in every frame. Nothing is drawn while nothing moves.
   A press is looked up in a second picture in which each box has its number as its colour. Text goes in as text nodes only. */
const Shelves = globalThis.Shelves = (() => {
  const doc = globalThis.document, PI = Math.PI, clamp = (v, a, b) => Math.max(a, Math.min(b, v)), mix = (a, b, t) => a + (b - a) * t;
  const calm = () => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches, dusk = () => globalThis.matchMedia?.("(prefers-color-scheme: dark)").matches;

  /* ---- what a colour is called. card is plain cardboard: it says nothing ---- */
  const TONES = {
    card: "#cfb491", none: "#c3c2bd", bad: "#d4473a", ask: "#f0a11f", warm: "#ead08c", full0: "#d3e9e3", full1: "#a2d3c6", full2: "#62b49f", full3: "#279079", full4: "#0b5f51",
    who0: "#1f9b83", who1: "#dd9620", who2: "#4d80e0", who3: "#d2593f", who4: "#9568de", who5: "#6b9f31", who6: "#d0559c", who7: "#37a0c9",
  };
  const rgb = (hex) => { const n = parseInt(hex.slice(1), 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; };

  /* ---- where everything stands, in metres. One aisle is a way to walk with shelves on both sides: odd bays left, even bays right. Bay 1 is at the front ---- */
  const S = { wide: 1.25, deep: 1.1, high: 1.55, way: 3.2, back: .25, post: .09, beam: .12, gap: 5, pallet: .14, load: 1.16 };
  const nat = new Intl.Collator("en", { numeric: true, sensitivity: "base" }).compare;
  const SHAPES = [[3, 2, 4], [2, 2, 4], [3, 3, 5], [4, 3, 5], [2, 3, 3], [3, 2, 5]];   /* cartons across, deep, high on a full pallet */

  function layout({ places = [], boxes = [], sides = "both" }) {
    const spots = places.map(() => null), sticks = [], plates = [], floors = [], aisles = [], buildings = [], blocks = [], pallets = [], letters = [], on = places.map(() => []);
    boxes.forEach((b, i) => on[b[0]]?.push(i));
    const names = [...new Set(places.filter((p) => p[6] === "rack").map((p) => p[1]))].sort(nat), home = (p) => names.includes(p[1]) || p[1] || !names.length ? p[1] : names[0];
    for (const p of places) if (p[6] !== "rack" && !names.includes(home(p))) names.push(home(p));
    let x = 0, top = 0;
    for (const name of names) {
      const mine = places.map((p, i) => [p, i]).filter(([p]) => home(p) === name), racks = mine.filter(([p]) => p[6] === "rack"), floor = mine.filter(([p]) => p[6] !== "rack"), x0 = x;
      const spotsWide = racks.reduce((m, [p]) => Math.max(m, p[5]), 1), bayW = spotsWide * S.wide + S.post + .06; let long = 0;
      const byAisle = new Map(); for (const [p, i] of racks) { const k = p[2]; if (!byAisle.has(k)) byAisle.set(k, []); byAisle.get(k).push([p, i]); }
      for (const [aisle, list] of [...byAisle].sort((a, b) => nat(a[0], b[0]))) {
        const both = sides !== "one", left = x + S.deep / 2, right = x + S.deep * 1.5 + S.way, posts = new Set(), frames = new Map(); let end = 0, tall = 0;
        for (const [p, i] of list) {
          const odd = !both || p[3] % 2 === 1, slot = both ? Math.ceil(p[3] / 2) - 1 : p[3] - 1, cx = odd ? left : right, face = odd ? 1 : -1, z = -(slot * bayW + S.post + .03 + (p[5] - .5) * S.wide), y = (p[4] - 1) * S.high;
          spots[i] = { x: cx, y, z, w: S.wide, d: S.deep, h: S.high, face, aisle: aisles.length }; const f = `${odd ? 0 : 1}/${slot}`; frames.set(f, Math.max(frames.get(f) || 0, p[4])); end = Math.max(end, slot + 1); tall = Math.max(tall, p[4]);
        }
        for (const [f, levels] of frames) {
          const [side, slot] = f.split("/").map(Number), cx = side ? right : left, z0 = -slot * bayW, z1 = z0 - bayW;
          for (let l = 2; l <= levels; l++) for (const s of [-1, 1]) sticks.push([cx + s * (S.deep / 2 - .03), (l - 1) * S.high - S.beam / 2, z0 - S.post / 2, cx + s * (S.deep / 2 - .03), (l - 1) * S.high - S.beam / 2, z1 - S.post / 2, .05, S.beam, 1]);
          for (const z of [z0, z1]) { const k = `${side}/${z.toFixed(2)}`, h = (levels - 1) * S.high + 1.15, was = posts[k] || 0; posts[k] = Math.max(was, h); posts.add(k); }
        }
        for (const k of posts) {
          const [side, z_] = k.split("/"), cx = side === "1" ? right : left, z = Number(z_) - S.post / 2, h = posts[k]; top = Math.max(top, h);
          for (const s of [-1, 1]) { const px = cx + s * (S.deep / 2 - .045); sticks.push([px, 0, z, px, h, z, S.post, S.post, 0]); sticks.push([px - .07, .01, z, px + .07, .01, z, .15, .014, 0]); }
          let up = 1; for (let y = .25; y + .8 < h; y += .85, up = -up) sticks.push([cx - up * (S.deep / 2 - .07), y, z, cx + up * (S.deep / 2 - .07), y + .8, z, .035, .035, 2]);
        }
        const w = both ? S.deep * 2 + S.way : S.deep + S.way, mid = x + S.deep + S.way / 2, len = end * bayW + S.post; long = Math.max(long, len);
        for (const s of both ? [-1, 1] : [-1]) plates.push([mid + s * (S.way / 2 - .16), .4, mid + s * (S.way / 2 - .16), -len - .2, .09]);
        aisles.push({ name: aisle, building: name, x: mid, z0: 0, z1: -len, high: tall * S.high, x0: x, x1: x + w }); letters.push({ text: aisle, at: [mid, .012, -.5], right: [1, 0, 0], up: [0, 0, -1], size: 1.5, floor: true }); if (len > 16) letters.push({ text: aisle, at: [mid, .012, -len + 1.6], right: [1, 0, 0], up: [0, 0, -1], size: 1.5, floor: true });
        x += w + S.back;
      }
      /* the floor in front: the dock, and whatever has no shelf */
      const zones = floor.map(([p, i]) => ({ i, p, n: Math.max(1, on[i].reduce((n, b) => n + clamp(Math.ceil(boxes[b][1] - 1e-6), 1, 6), 0)) })), area = zones.reduce((n, z) => n + (Math.ceil(z.n / 2) * 1.4 + 1.3) * 4, 0), room = Math.max(x - x0 - S.back, Math.sqrt(area) * 1.3, 4);
      let zx = x0, zz = racks.length ? 4 : 0, front = racks.length ? 3 : 0, right = x - S.back;
      for (const z of zones) {
        const cols = Math.ceil(z.n / 2), w = Math.max(2.8, cols * 1.4 + .5), d = z.n > 1 ? 3.1 : 1.8; if (zx > x0 && zx + w > x0 + room) { zx = x0; zz += 4; }
        spots[z.i] = { x: zx + w / 2, y: 0, z: zz + d / 2, w, d, h: 1.5, face: 0, floor: true, x0: zx, z0: zz }; plates.push([zx, zz, zx + w, zz, .07], [zx, zz + d, zx + w, zz + d, .07], [zx, zz, zx, zz + d, .07], [zx + w, zz, zx + w, zz + d, .07]);
        letters.push({ text: z.p[0], at: [zx + w / 2, .012, zz + d + .62], right: [1, 0, 0], up: [0, 0, -1], size: .5, floor: true, most: w }); front = Math.max(front, zz + d + 1); right = Math.max(right, zx + w); zx += w + .8;
      }
      floors.push([x0 - 1.4, -long - 1.4, right + 1.4, front + 1]); buildings.push({ name, x0, x1: right, z0: front + 1, z1: -long }); x = Math.max(x, right + S.back) + S.gap;
    }
    /* the loads: one block for the full layers, one for the full rows on top, one for what is left of a row */
    const put = (box, cx, base, cz, share, seed, room, turned) => {
      const [nz, nx, ny] = SHAPES[seed % SHAPES.length], full = nz * nx * ny, n = clamp(Math.round(share * full), 1, full), ch = Math.min(S.load / ny, room), W = 1.06 - (seed >> 4 & 3) * .03, D = .94 - (seed >> 6 & 3) * .03, cw = W / nz, cd = D / nx, layers = Math.floor(n / (nz * nx)), rest = n - layers * nz * nx, rows = Math.floor(rest / nz), some = rest - rows * nz, jx = ((seed >> 8 & 7) - 3.5) * .006, jz = ((seed >> 11 & 7) - 3.5) * .009, X = cx + jx, Z = cz + jz, back = turned >= 0 ? -1 : 1;
      if (layers) blocks.push([box, X, base + layers * ch / 2, Z, D, layers * ch, W, nx, layers, nz, seed]); const y = base + layers * ch;
      if (rows) blocks.push([box, X + back * (D - rows * cd) / 2, y + ch / 2, Z, rows * cd, ch, W, rows, 1, nz, seed + 1]); if (some) blocks.push([box, X + back * (D / 2 - (rows + .5) * cd), y + ch / 2, Z + (W - some * cw) / 2, cd, ch, some * cw, 1, 1, some, seed + 2]);
      return y + (rest ? ch : 0);
    };
    on.forEach((mine, i) => {
      const s = spots[i]; if (!s || !mine.length) return;
      if (s.floor) { let k = 0; for (const b of mine) { let left = boxes[b][1]; for (let c = clamp(Math.ceil(left - 1e-6), 1, 6); c > 0; c--, k++) { const cx = s.x0 + .95 + Math.floor(k / 2) * 1.4, cz = s.z0 + (s.d > 2 ? .85 + (k % 2) * 1.4 : s.d / 2); pallets.push([cx, 0, cz, b]); put(b, cx, S.pallet, cz, clamp(left, .02, 1), boxes[b][2], 9, 1); left -= 1; } } return; }
      const want = mine.reduce((h, b) => { const [nz, nx, ny] = SHAPES[boxes[b][2] % SHAPES.length], n = clamp(Math.round(boxes[b][1] * nz * nx * ny), 1, nz * nx * ny); return h + Math.ceil(n / (nz * nx)) * S.load / ny; }, 0), squeeze = Math.min(1, 1.24 / want);
      pallets.push([s.x, s.y, s.z, mine[0]]); let y = s.y + S.pallet; for (const b of mine) { const ny = SHAPES[boxes[b][2] % SHAPES.length][2]; y = put(b, s.x, y, s.z, boxes[b][1], boxes[b][2], S.load / ny * squeeze, s.face); }
    });
    places.forEach((p, i) => { const s = spots[i]; if (s && !s.floor) letters.push({ text: p[0], at: [s.x + s.face * (S.deep / 2 + .012), s.y - S.beam / 2 + (p[4] === 1 ? .2 : 0), s.z], right: [0, 0, -s.face], up: [0, 1, 0], size: .085, plate: true, low: p[4] === 1 }); });
    const lo = [Math.min(0, ...floors.map((f) => f[0])), 0, Math.min(0, ...floors.map((f) => f[1]))], hi = [Math.max(1, ...floors.map((f) => f[2])), Math.max(top + .5, 3), Math.max(1, ...floors.map((f) => f[3]))];
    const roof = Math.max(top + .5, 3); return { roof, spots, sticks, plates, floors, aisles, buildings, blocks, pallets, letters, lo, hi };
  }

  /* ---- small sums ---- */
  const persp = (f, a, n, r) => { const t = 1 / Math.tan(f / 2); return [t / a, 0, 0, 0, 0, t, 0, 0, 0, 0, (r + n) / (n - r), -1, 0, 0, 2 * r * n / (n - r), 0]; };
  const ortho = (l, r, b, t, n, f) => [2 / (r - l), 0, 0, 0, 0, 2 / (t - b), 0, 0, 0, 0, -2 / (f - n), 0, -(r + l) / (r - l), -(t + b) / (t - b), -(f + n) / (f - n), 1];
  const mul = (a, b) => { const o = new Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[r + 4] * b[c * 4 + 1] + a[r + 8] * b[c * 4 + 2] + a[r + 12] * b[c * 4 + 3]; return o; };
  const norm = (v) => { const l = Math.hypot(...v) || 1; return v.map((c) => c / l); }, cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  function lookAt(e, t, up = [0, 1, 0]) { const z = norm([e[0] - t[0], e[1] - t[1], e[2] - t[2]]), x = norm(cross(up, z)), y = cross(z, x); return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, e), -dot(y, e), -dot(z, e), 1]; }

  /* ---- shaders ---- */
  const HEAD = `#version 300 es
precision highp float; precision highp int; precision highp sampler2DShadow;`;
  const LAMP = `
uniform mat4 uSunM; uniform vec3 uSun, uSunC, uSky, uLow, uPaper; uniform sampler2DShadow uShade; uniform float uQuiet, uTexel, uStep;
float shade(vec3 w, vec3 n) { vec4 q = uSunM * vec4(w + n * uStep, 1.); vec3 p = q.xyz * .5 + .5; if (p.x < 0. || p.y < 0. || p.x > 1. || p.y > 1.) return 1.;
  float s = 0.; for (int i = 0; i < 4; i++) s += texture(uShade, vec3(p.xy + (vec2(i & 1, i >> 1) - .5) * 1.7 * uTexel, p.z - .0006)); return s * .25; }
vec3 lin(vec3 c) { return c * c * (c * .305306 + .682171) + c * .012523; }
vec3 lamp(vec3 base, vec3 n, vec3 w, float near) { return base * (mix(uLow, uSky, n.y * .5 + .5) * near + uSunC * max(dot(n, uSun), 0.) * shade(w, n)); }
vec3 done(vec3 c) { c = c / (1. + max(0., max(c.r, max(c.g, c.b)) - .92) * .8); return pow(clamp(c, 0., 1.), vec3(1. / 2.2)); }`;
  const BOX_V = `${HEAD}
layout(location=0) in vec3 aV; layout(location=1) in vec3 aN; layout(location=2) in vec4 iPos; layout(location=3) in vec4 iSize; layout(location=4) in vec3 iCell; layout(location=5) in vec4 iA; layout(location=6) in vec4 iB;
uniform mat4 uM; uniform float uMix; uniform int uPass; uniform vec2 uMark;
out vec3 vP, vN, vW; flat out vec3 vCell, vSize; out vec3 vCol; flat out float vSeed, vLit, vMark, vId;
void main() { vP = aV + .5; vN = aN; vCell = iCell; vSize = iSize.xyz; vW = iPos.xyz + aV * iSize.xyz; vCol = mix(iA.rgb, iB.rgb, uMix); vLit = mix(iA.a, iB.a, uMix); vSeed = iSize.w; vId = iPos.w; vMark = iPos.w == uMark.x ? 1. : iPos.w == uMark.y ? 2. : 0.;
  gl_Position = (uPass == 1 || uPass == 3) && iB.a < .5 || uPass == 4 && iB.a >= .5 ? vec4(2., 2., 2., 1.) : uM * vec4(vW, 1.); }`;
  const BOX_F = `${HEAD}${LAMP}
in vec3 vP, vN, vW; flat in vec3 vCell, vSize; in vec3 vCol; flat in float vSeed, vLit, vMark, vId; uniform int uPass; uniform vec3 uMain; out vec4 o;
float h2(vec2 p) { p = fract(p * vec2(123.34, 456.21) + vSeed * .137); p += dot(p, p + 45.32); return fract(p.x * p.y); }
void main() {
  if (uPass == 2) { int i = int(vId) + 1; o = vec4(float(i & 255), float(i >> 8 & 255), float(i >> 16 & 255), 255.) / 255.; return; }
  vec3 a = abs(vN); vec2 uv, n; vec2 s; vec3 T, B;
  if (a.y > .5) { uv = vP.zx; n = vCell.zx; s = vSize.zx; T = vec3(0, 0, 1); B = vec3(1, 0, 0); } else if (a.x > .5) { uv = vP.zy; n = vCell.zy; s = vSize.zy; T = vec3(0, 0, 1); B = vec3(0, 1, 0); } else { uv = vP.xy; n = vCell.xy; s = vSize.xy; T = vec3(1, 0, 0); B = vec3(0, 1, 0); }
  float mpp = max(length(dFdx(vW)), length(dFdy(vW))); vec2 rim2 = min(uv, 1. - uv) * s; float rim = min(rim2.x, rim2.y);
  if (uPass == 1) { float line = (1. - smoothstep(.0, .012 + mpp * 1.6, rim)) * smoothstep(9., 26., min(s.x, s.y) / mpp); o = vec4(mix(vCol, uMain, .25 + .75 * line), .42 + .5 * line); return; }
  vec2 c = uv * n, id = floor(min(c, n - .001)), f = fract(c), z = s / n, m = min(f, 1. - f) * z; float e = min(m.x, m.y), near = 1. - smoothstep(.012, .045, mpp), h = h2(id + a.xy * 7.);
  vec3 base = lin(vCol) * (1. + (h - .5) * .2 * mix(.35, 1., near)); vec3 nn = vN;
  vec2 tilt = (1. - smoothstep(vec2(0.), vec2(.018), m)) * sign(f - .5); nn = normalize(vN + (T * tilt.x + B * tilt.y) * .55 * near);
  float tape, fine = 1. - smoothstep(.0012, .0036, mpp);
  if (a.y > .5) tape = 1. - smoothstep(.02, .024 + mpp, abs(f.x - .5) * z.x); else tape = (1. - smoothstep(.02, .024 + mpp, abs(f.x - .5) * z.x)) * step(z.y - .065, f.y * z.y);
  base = mix(base, base * .82 + vec3(.13, .11, .075), tape * .8 * near);
  if (a.x > .5 && h < .75) { vec2 q = (f - vec2(.62, .26)) * z; vec2 k = vec2(min(.13, z.x * .3), min(.085, z.y * .34)); if (q.x > 0. && q.y > 0. && q.x < k.x && q.y < k.y) { vec3 paper = vec3(.8, .8, .77); float bars = step(.45, fract(q.x * 210. + h * 9.)) * step(k.y * .42, q.y) * step(.008, q.x) * step(q.x, k.x - .008) * step(q.y, k.y - .008); float line = step(.5, fract(q.y * 130.)) * step(q.y, k.y * .34) * step(.008, q.x) * step(q.x, k.x * .62); float ink = mix((step(k.y * .42, q.y) * .42 + step(q.y, k.y * .34) * .2), max(bars, line * .7), fine); base = mix(base, mix(paper, vec3(.09), ink), near * .92); } }
  float seam = (1. - smoothstep(.0015, .0065 + mpp, e)) * near; base *= 1. - seam * .62;
  float low = mix(.66, 1., smoothstep(0., .42, vP.y * vSize.y)); vec3 col = lamp(base, nn, vW, low);
  float q = uQuiet * (1. - vLit); vec3 grey = vec3(dot(col, vec3(.3, .55, .15))); col = mix(col, mix(grey, uPaper, .66), q * .86);
  col *= 1. + .16 * uQuiet * vLit; float line = (1. - smoothstep(.006, .012 + mpp * 1.5, rim)) * (vMark > .5 ? 1. : smoothstep(9., 26., min(s.x, s.y) / mpp)); vec3 mark = lin(uMain);
  col = mix(col, mark, line * (vMark > .5 ? 1. : .75 * uQuiet * vLit)); if (vMark > 1.5) col *= 1.1; o = vec4(done(col), 1.); }`;
  /* posts, beams, braces, and lines painted on the floor: a stick from p to q */
  const STICK_V = `${HEAD}
layout(location=0) in vec3 aV; layout(location=1) in vec3 aN; layout(location=2) in vec3 iP; layout(location=3) in vec3 iQ; layout(location=4) in vec3 iW; uniform mat4 uM; out vec3 vN, vW; flat out float vK;
void main() { vec3 d = iQ - iP; float l = length(d); d /= l; vec3 r = abs(d.y) > .99 ? vec3(0, 0, 1) : vec3(0, 1, 0), s = normalize(cross(d, r)), u = cross(s, d); vW = mix(iP, iQ, aV.z + .5) + s * aV.x * iW.x + u * aV.y * iW.y; vN = s * aN.x + u * aN.y + d * aN.z; vK = iW.z; gl_Position = uM * vec4(vW, 1.); }`;
  const STICK_F = `${HEAD}${LAMP}
in vec3 vN, vW; flat in float vK; uniform vec3 uSteel[4]; out vec4 o; void main() { vec3 c = lin(uSteel[int(vK)]); float low = vK > 2.5 ? 1. : mix(.7, 1., smoothstep(0., .8, vW.y)); vec3 col = lamp(c, normalize(vN), vW, low); col = mix(col, uPaper, uQuiet * .62); o = vec4(done(col), 1.); }`;
  const PALLET_V = `${HEAD}
layout(location=0) in vec3 aV; layout(location=1) in vec3 aN; layout(location=2) in vec4 iPos; uniform mat4 uM; out vec3 vN, vW; flat out float vS; void main() { vN = aN; vW = iPos.xyz + aV; vS = iPos.w; gl_Position = uM * vec4(vW, 1.); }`;
  const PALLET_F = `${HEAD}${LAMP}
in vec3 vN, vW; flat in float vS; uniform vec3 uWood; out vec4 o; void main() { float t = fract(sin(vS * 12.9898) * 43758.5453); vec3 col = lamp(lin(uWood) * (.86 + .28 * t), vN, vW, .8); o = vec4(done(mix(col, uPaper, uQuiet * .68)), 1.); }`;
  const FLOOR_V = `${HEAD}
layout(location=0) in vec2 aV; layout(location=1) in vec4 iR; uniform mat4 uM; out vec3 vW; flat out vec4 vR; void main() { vW = vec3(mix(iR.xy - .08, iR.zw + .08, aV), 0.).xzy; vR = iR; gl_Position = uM * vec4(vW, 1.); }`;
  const FLOOR_F = `${HEAD}${LAMP}
in vec3 vW; flat in vec4 vR; uniform vec3 uFloor; out vec4 o; float n2(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f); vec4 h = fract(sin(vec4(dot(i, vec2(12.9, 78.2)), dot(i + vec2(1, 0), vec2(12.9, 78.2)), dot(i + vec2(0, 1), vec2(12.9, 78.2)), dot(i + 1., vec2(12.9, 78.2)))) * 43758.5); return mix(mix(h.x, h.y, f.x), mix(h.z, h.w, f.x), f.y); }
void main() { float mpp = max(length(dFdx(vW)), length(dFdy(vW))); vec2 g = abs(fract((vW.xz - vR.xy) / 5.) - .5) * 5.; float joint = (1. - smoothstep(.008, .014 + mpp, 2.5 - max(g.x, g.y))) * (1. - smoothstep(.02, .12, mpp));
  vec3 c = lin(uFloor) * (.965 + .05 * n2(vW.xz * .7) + .02 * n2(vW.xz * 6.)) * (1. - .16 * joint); vec3 col = lamp(c, vec3(0, 1, 0), vW, 1.); vec2 q = min(vW.xz - vR.xy, vR.zw - vW.xz) + .08;
  float edge = smoothstep(0., mpp * 1.2 + .001, min(q.x, q.y)); col = mix(col, uPaper, uQuiet * .35); o = vec4(done(col), edge); }`;
  /* the walls: one large box for each building, of which only the inside is drawn. So the walls towards the eye are never in the way */
  const WALL_V = `${HEAD}
layout(location=0) in vec3 aV; layout(location=1) in vec3 aN; layout(location=2) in vec4 iR; uniform mat4 uM; uniform float uHigh; out vec3 vN, vW; out float vH;
void main() { vN = -aN; vW = vec3(mix(iR.x, iR.z, aV.x + .5), (aV.y + .5) * uHigh, mix(iR.y, iR.w, aV.z + .5)); vH = vW.y / uHigh; gl_Position = uM * vec4(vW, 1.); }`;
  const WALL_F = `${HEAD}${LAMP}
in vec3 vN, vW; in float vH; uniform vec3 uWall; uniform float uHigh; out vec4 o;
void main() { if (abs(vN.y) > .5) discard; float mpp = max(length(dFdx(vW)), length(dFdy(vW))), t = abs(vN.x) > .5 ? vW.z : vW.x; float rib = abs(fract(t / .6) - .5) * 2.; vec3 c = lin(uWall) * (1. - .07 * smoothstep(.72, .9, rib) * (1. - smoothstep(.03, .12, mpp)));
  c *= vW.y < 1.1 ? .9 : 1.; vec3 col = lamp(c, normalize(vN), vW, mix(.78, 1., smoothstep(0., 1.2, vW.y))); col = mix(col, uPaper, uQuiet * .45); o = vec4(done(col), 1.); }`;
  /* letters: each one a small sheet with its piece of the letter picture. Too small to read is not drawn */
  const TEXT_V = `${HEAD}
layout(location=0) in vec2 aV; layout(location=1) in vec4 iAt; layout(location=2) in vec3 iR; layout(location=3) in vec3 iU; layout(location=4) in vec4 iUv; layout(location=5) in float iK; uniform mat4 uM; uniform float uPx; out vec2 vUv; flat out float vK; out float vA;
void main() { vec3 w = iAt.xyz + iR * aV.x + iU * aV.y; vec4 q = uM * vec4(w, 1.), c = uM * vec4(iAt.xyz, 1.); float px = iAt.w * uPx / max(c.w, .01); vA = iK > 1.5 ? smoothstep(24., 30., px) : smoothstep(6., 9., px); vUv = mix(iUv.xy, iUv.zw, vec2(aV.x, 1. - aV.y)); vK = iK; gl_Position = vA <= 0. ? vec4(2., 2., 2., 1.) : q; }`;
  const TEXT_F = `${HEAD}
in vec2 vUv; flat in float vK; in float vA; uniform sampler2D uText; uniform vec3 uInk, uPlate; uniform float uQuiet2; out vec4 o; void main() { if (vK == 0.) { o = vec4(uPlate, vA * (1. - uQuiet2 * .6)); return; } float t = texture(uText, vUv).a; o = vec4(vK > 1.5 ? uInk : vec3(.1, .12, .12), t * vA * (vK > 1.5 ? .62 : 1.) * (1. - uQuiet2 * .5)); }`;
  const DARK_F = `${HEAD}
void main() {}`;

  const CUBE = (() => { const out = []; for (const [n, a, b] of [[[1, 0, 0], [0, 1, 0], [0, 0, 1]], [[-1, 0, 0], [0, 0, 1], [0, 1, 0]], [[0, 1, 0], [0, 0, 1], [1, 0, 0]], [[0, -1, 0], [1, 0, 0], [0, 0, 1]], [[0, 0, 1], [1, 0, 0], [0, 1, 0]], [[0, 0, -1], [0, 1, 0], [1, 0, 0]]]) for (const [s, t] of [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]]) out.push(...n.map((c, i) => c * .5 + a[i] * s * .5 + b[i] * t * .5), ...n); return out; })();
  const cubeAt = (x, y, z, w, h, d) => { const out = []; for (let i = 0; i < CUBE.length; i += 6) out.push(CUBE[i] * w + x, CUBE[i + 1] * h + y, CUBE[i + 2] * d + z, CUBE[i + 3], CUBE[i + 4], CUBE[i + 5]); return out; };
  const PALLET = [...cubeAt(0, .12, 0, .98, .035, 1.1), ...[-.45, 0, .45].flatMap((x) => cubeAt(x, .052, 0, .1, .1, 1.1))];

  /* ---- names over the picture, for both ways of drawing ---- */
  function css(el, o) { for (const [k, v] of Object.entries(o)) if (k.startsWith("--")) el.style.setProperty(k, v); else el.style[k] = v; return el; }
  const tag = (name, style, parent) => { const el = css(doc.createElement(name), style); parent?.append(el); return el; };
  function palette(el) {
    const s = getComputedStyle(el), get = (n, or) => { const v = s.getPropertyValue(n).trim(); return /^#[0-9a-f]{3,8}$/i.test(v) ? (v.length === 4 ? "#" + [...v.slice(1)].map((c) => c + c).join("") : v.slice(0, 7)) : or; }, dark = dusk();
    return { dark, sheet: get("--sheet", dark ? "#161918" : "#fbfcfb"), ink: get("--ink", dark ? "#eceeed" : "#131716"), mute: get("--mute", dark ? "#a5adab" : "#545c5a"), main: get("--main", dark ? "#5cc9b2" : "#0d6b5c"), lift: get("--lift", dark ? "#212524" : "#ffffff"), line: get("--line-2", dark ? "#434a47" : "#c1c8c5") };
  }

  /* whether this computer draws without a graphics card. Then everything still works, only coarser while it moves */
  let slow_ = null; const slow = () => { if (slow_ === null) { const g = doc.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: true }); const i = g?.getExtension("WEBGL_debug_renderer_info"); slow_ = !g || (!!i && /swiftshader|llvmpipe|softpipe|software|basic render/i.test(g.getParameter(i.UNMASKED_RENDERER_WEBGL))); g?.getExtension("WEBGL_lose_context")?.loseContext(); } return slow_; };

  class Names {
    constructor(el) { this.root = tag("div", { position: "absolute", inset: "0", overflow: "hidden", pointerEvents: "none", fontFamily: "inherit", lineHeight: "1" }, el); this.root.setAttribute("aria-hidden", "true"); this.pool = []; this.shown = 0; this.wide = new Map(); }
    /* list: {text, x, y, kind, must}, the most important first. What does not fit is left out. */
    draw(list, look, w, h) {
      const taken = []; let n = 0; this.shown = 0; this.left = 0;
      for (const one of list) {
        const el = this.pool[n] || (this.pool[n] = tag("span", { position: "absolute", left: "0", top: "0", whiteSpace: "nowrap", borderRadius: "6px", willChange: "transform" }, this.root)), key = one.kind + "|" + one.text;
        if (el.key !== key) { el.textContent = one.text; el.key = key; }
        if (el.mode !== one.kind + look.dark) { el.mode = one.kind + look.dark; css(el, one.kind === "aisle" ? { padding: "5px 7px", background: look.lift, color: look.ink, boxShadow: `0 0 0 1px ${look.line}`, fontSize: "13px", fontWeight: "600" } : one.kind === "building" ? { padding: "2px 4px", background: "none", color: look.mute, boxShadow: "none", fontSize: "13px", fontWeight: "600" } : one.kind === "hover" ? { padding: "7px 9px", background: look.ink, color: look.sheet, boxShadow: "none", fontSize: "13px", fontWeight: "500" } : { padding: "5px 7px", background: look.lift, color: look.ink, boxShadow: `0 0 0 1.5px ${look.main}, 0 3px 10px rgb(0 0 0 / .18)`, fontSize: "12px", fontWeight: "600" }); }
        el.style.display = "block"; let size = this.wide.get(key); if (!size) { size = [el.offsetWidth, el.offsetHeight]; if (this.wide.size > 4000) this.wide.clear(); if (size[0]) this.wide.set(key, size); } [el.w, el.h] = size;
        let x = one.x - el.w / 2, y = one.y - el.h - (one.lift ?? 8); if (one.must) { x = clamp(x, 4, w - el.w - 4); y = clamp(y, 4, h - el.h - 4); }
        const out = x < 2 || y < 2 || x + el.w > w - 2 || y + el.h > h - 2, hit = !out && taken.some((t) => x < t[2] + 4 && t[0] < x + el.w + 4 && y < t[3] + 3 && t[1] < y + el.h + 3);
        if (out || hit) { el.style.display = "none"; if (hit && one.kind === "pin") this.left++; continue; }
        taken.push([x, y, x + el.w, y + el.h]); el.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`; n++; if (one.kind === "pin") this.shown++;
      }
      for (let i = n; i < this.pool.length; i++) this.pool[i].style.display = "none";
    }
  }

  /* ---- the solid view ---- */
  class Solid {
    constructor(el, opt) {
      this.kind = "solid"; this.el = el; this.opt = opt; this.D = { places: [], boxes: [], sides: "both" }; this.L = layout(this.D); this.canvas = tag("canvas", { display: "block", position: "absolute", inset: "0", width: "100%", height: "100%", touchAction: "none", outline: "none", cursor: "grab" }, el);
      const gl = this.gl = this.canvas.getContext("webgl2", { alpha: false, antialias: !(this.soft = slow()), stencil: true, powerPreference: "high-performance" }); if (!gl) { this.canvas.remove(); throw new Error("no WebGL2"); }
      this.tag = new Names(el); this.cam = { x: 0, y: 1, z: 0, yaw: -.6, pitch: .6, dist: 20, fov: .6 }; this.goal = { ...this.cam }; this.v = { yaw: 0, pitch: 0, x: 0, z: 0 }; this.scale = 1; this.quiet = 0; this.quietTo = 0; this.mix = 1; this.pins = []; this.litPlaces = new Set(); this.mark = [-1, -1]; this.count = { frames: 0, draws: 0, cpu: 0, tris: 0 }; this.gaps = []; this.walkIn = null; this.fresh = true;
      this.build(); this.listen(); this.look = palette(el); this.size();
    }
    build() {
      const gl = this.gl; const make = (v, f) => { const p = gl.createProgram(); for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const sh = gl.createShader(t); gl.shaderSource(sh, s); gl.compileShader(sh); gl.attachShader(p, sh); p.log = (p.log || "") + (gl.getShaderInfoLog(sh) || ""); } gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error("a shader was refused: " + p.log + gl.getProgramInfoLog(p)); const at = {}; for (let i = 0, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i < n; i++) { const u = gl.getActiveUniform(p, i).name; at[u.replace("[0]", "")] = gl.getUniformLocation(p, u); } return { p, at }; };
      this.P = { box: make(BOX_V, BOX_F), boxDark: make(BOX_V, DARK_F), stick: make(STICK_V, STICK_F), stickDark: make(STICK_V, DARK_F), pallet: make(PALLET_V, PALLET_F), floor: make(FLOOR_V, FLOOR_F), wall: make(WALL_V, WALL_F), text: make(TEXT_V, TEXT_F) };
      const buf = (data) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); if (data) gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW); return b; };
      this.B = { cube: buf(CUBE), palletMesh: buf(PALLET), quad: buf([0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1]), box: buf(), cell: buf(), tone: buf(), stick: buf(), pallet: buf(), floor: buf(), text: buf(), empty: buf() };
      const vao = (fn) => { const a = gl.createVertexArray(); gl.bindVertexArray(a); fn(); gl.bindVertexArray(null); return a; }, at = (b, i, n, type, stride, off, each, norm_) => { gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, type, !!norm_, stride, off); gl.vertexAttribDivisor(i, each); }, F = gl.FLOAT;
      this.toneAt = (off) => { gl.bindBuffer(gl.ARRAY_BUFFER, this.B.tone); };
      this.A = {
        box: vao(() => { at(this.B.cube, 0, 3, F, 24, 0, 0); at(this.B.cube, 1, 3, F, 24, 12, 0); at(this.B.box, 2, 4, F, 44, 0, 1); at(this.B.box, 3, 4, F, 44, 16, 1); at(this.B.box, 4, 3, F, 44, 32, 1); at(this.B.tone, 5, 4, gl.UNSIGNED_BYTE, 8, 0, 1, true); at(this.B.tone, 6, 4, gl.UNSIGNED_BYTE, 8, 4, 1, true); }),
        empty: vao(() => { at(this.B.cube, 0, 3, F, 24, 0, 0); at(this.B.cube, 1, 3, F, 24, 12, 0); at(this.B.empty, 2, 4, F, 44, 0, 1); at(this.B.empty, 3, 4, F, 44, 16, 1); at(this.B.empty, 4, 3, F, 44, 32, 1); }),
        stick: vao(() => { at(this.B.cube, 0, 3, F, 24, 0, 0); at(this.B.cube, 1, 3, F, 24, 12, 0); at(this.B.stick, 2, 3, F, 36, 0, 1); at(this.B.stick, 3, 3, F, 36, 12, 1); at(this.B.stick, 4, 3, F, 36, 24, 1); }),
        pallet: vao(() => { at(this.B.palletMesh, 0, 3, F, 24, 0, 0); at(this.B.palletMesh, 1, 3, F, 24, 12, 0); at(this.B.pallet, 2, 4, F, 16, 0, 1); }),
        floor: vao(() => { at(this.B.quad, 0, 2, F, 8, 0, 0); at(this.B.floor, 1, 4, F, 16, 0, 1); }),
        wall: vao(() => { at(this.B.cube, 0, 3, F, 24, 0, 0); at(this.B.cube, 1, 3, F, 24, 12, 0); at(this.B.floor, 2, 4, F, 16, 0, 1); }),
        text: vao(() => { at(this.B.quad, 0, 2, F, 8, 0, 0); at(this.B.text, 1, 4, F, 60, 0, 1); at(this.B.text, 2, 3, F, 60, 16, 1); at(this.B.text, 3, 3, F, 60, 28, 1); at(this.B.text, 4, 4, F, 60, 40, 1); at(this.B.text, 5, 1, F, 60, 56, 1); }),
      };
      const n = this.shadeN = Math.min(2048, gl.getParameter(gl.MAX_TEXTURE_SIZE)); this.shadeT = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, this.shadeT); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, n, n); for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE], [gl.TEXTURE_COMPARE_FUNC, gl.LEQUAL]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      this.shadeF = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, this.shadeF); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, this.shadeT, 0); gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      this.idF = gl.createFramebuffer(); this.idC = gl.createRenderbuffer(); this.idD = gl.createRenderbuffer(); this.idSize = ""; this.textT = gl.createTexture();
    }

    data(d) { const first = !this.D.places.length, was = this.D, before = this.L; this.D = d; this.L = layout(d); this.tones = d.boxes.map(() => "card"); this.lit = null; this.carry = null; this.upload(); if (!first && !calm()) this.bring(was, before); if (first && d.places.length) { this.fresh = true; this.fly("whole", true); } this.ask(); }
    /* What was just moved is carried over: it lifts off its old spot, crosses and is set down on the new one. Only for a lot that stands somewhere
       it did not stand before, and only for a few at a time: a whole new list is simply there. */
    bring(was, before) {
      const at = new Map(), by = new Map(); for (const b of was.boxes) if (b[3]) at.set(b[3], [...(at.get(b[3]) || []), b[0]]);
      this.D.boxes.forEach((b, i) => { const from = at.get(b[3]), s = from && !from.includes(b[0]) && before.spots[from[0]], e = this.L.spots[b[0]]; if (s && e) by.set(i, [s.x - e.x, s.y - e.y, s.z - e.z]); });
      if (by.size && by.size <= 12) this.carry = { by, at: performance.now(), for: 1500 };
    }
    carried(now) {
      const gl = this.gl, c = this.carry, k = clamp((now - c.at) / c.for, 0, 1), f = this.boxes, up = clamp(k / .28, 0, 1), over = clamp((k - .16) / .62, 0, 1), down = clamp((k - .7) / .3, 0, 1), ease = (x) => x * x * (3 - 2 * x), go = 1 - ease(over);
      this.L.blocks.forEach((b, i) => { const d = c.by.get(b[0]); if (!d) return; const high = Math.max(d[1], 0) + 1.7; f[i * 11] = b[1] + d[0] * go; f[i * 11 + 1] = b[2] + (k >= 1 ? 0 : k < .5 ? mix(d[1], high, ease(up)) : high * (1 - ease(down))); f[i * 11 + 2] = b[3] + d[2] * go; });
      gl.bindBuffer(gl.ARRAY_BUFFER, this.B.box); gl.bufferSubData(gl.ARRAY_BUFFER, 0, f); this.shadeOld = this.idOld = true; if (k >= 1) this.carry = null;
    }
    upload() {
      const gl = this.gl, L = this.L, put = (b, data) => { gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); };
      const f = new Float32Array(L.blocks.length * 11); L.blocks.forEach((b, i) => f.set([b[1], b[2], b[3], b[0], b[4], b[5], b[6], b[10] % 1000, b[7], b[8], b[9]], i * 11)); put(this.B.box, f); this.boxes = f; this.nBox = L.blocks.length; this.toneData = new Uint8Array(this.nBox * 8); this.tint(true);
      const st = [...L.sticks.flat(), ...L.plates.flatMap(([x0, z0, x1, z1, w]) => [x0, .004, z0, x1, .004, z1, w, .006, 3])]; put(this.B.stick, new Float32Array(st)); this.nStick = st.length / 9; this.nSteel = L.sticks.length;
      put(this.B.pallet, new Float32Array(L.pallets.flat())); this.nPallet = L.pallets.length; put(this.B.floor, new Float32Array(L.floors.flat())); this.nFloor = L.floors.length;
      const e = []; L.spots.forEach((s, i) => { if (s) e.push(s.x, s.y + .03, s.z, this.D.boxes.length + i, s.d, .06, s.floor ? s.w : s.w - .1, 0, 1, 1, 1); }); if (L.spots.some((s) => s?.floor)) for (let k = 0; k < e.length; k += 11) { const s = L.spots[e[k + 3] - this.D.boxes.length]; if (s.floor) { e[k + 4] = s.w; e[k + 6] = s.d; } } put(this.B.empty, new Float32Array(e)); this.nEmpty = e.length / 11;
      this.letters(); this.sunUp(); this.shadeOld = this.idOld = true;
    }
    letters() {
      /* one picture with every letter that is used, and one small sheet for each letter that is written */
      const gl = this.gl, used = [...new Set(this.L.letters.flatMap((l) => [...l.text]))].slice(0, 400), H = used.length <= 120 ? 128 : 64, c = doc.createElement("canvas"), g = c.getContext("2d"), font = `600 ${H * .72}px 'Segoe UI', system-ui, sans-serif`; g.font = font; const W = 2048, at = new Map(); let x = 8, y = 0;
      for (const ch of used) { const w = Math.ceil(g.measureText(ch).width) + 6; if (x + w > W) { x = 0; y += H; } at.set(ch, [x, y, w]); x += w; } c.width = W; c.height = Math.min(4096, 2 ** Math.ceil(Math.log2(y + H))); g.font = font; g.textBaseline = "middle"; g.fillStyle = "#fff"; for (const [ch, [cx, cy]] of at) g.fillText(ch, cx + 3, cy + H * .53);
      gl.bindTexture(gl.TEXTURE_2D, this.textT); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE); const an = gl.getExtension("EXT_texture_filter_anisotropic"); if (an) gl.texParameterf(gl.TEXTURE_2D, an.TEXTURE_MAX_ANISOTROPY_EXT, 8);
      const out = []; for (const l of this.L.letters) {
        const chars = [...l.text].filter((ch) => at.has(ch)); let size = l.size, wide = chars.reduce((n, ch) => n + (at.get(ch)[2] - 6) / H * 1.35, 0) * size; if (l.most && wide > l.most) { size *= l.most / wide; wide = l.most; } const from = l.at.map((v, i) => v - l.right[i] * wide / 2 - l.up[i] * size * .5), S2 = size * 1.35, dy = (S2 - size) / 2; let off = 0;
        const sheet = (o, w, h, down, uv, k, lift = 0) => { const n = cross(l.right, l.up); out.push(...from.map((v, i) => v + l.right[i] * o - l.up[i] * down + n[i] * lift), size, ...l.right.map((v) => v * w), ...l.up.map((v) => v * h), ...uv, k); };
        if (l.plate) sheet(-size * .35, wide + size * .7, size * 1.3, size * .15, [0, 0, 0, 0], 0); for (const ch of chars) { const [cx, cy, cw] = at.get(ch), w = cw / H * S2; sheet(off - 3 / H * S2, w, S2, dy, [cx / W, cy / c.height, (cx + cw) / W, (cy + H) / c.height], l.floor ? 2 : 1, .002); off += (cw - 6) / H * S2; }
      }
      gl.bindBuffer(gl.ARRAY_BUFFER, this.B.text); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(out), gl.STATIC_DRAW); this.nText = out.length / 15;
    }
    sunUp() {
      const { lo, hi } = this.L, c = lo.map((v, i) => (v + hi[i]) / 2), d = this.sun = norm([-.42, 1, .5]), r = Math.hypot(...hi.map((v, i) => v - lo[i])) / 2 + 1, view = lookAt(c.map((v, i) => v + d[i] * r), c); let a = [1e9, 1e9, 1e9], b = [-1e9, -1e9, -1e9];
      for (let i = 0; i < 8; i++) { const p = [i & 1 ? hi[0] : lo[0], i & 2 ? hi[1] : lo[1], i & 4 ? hi[2] : lo[2]]; for (let k = 0; k < 3; k++) { const v = view[k] * p[0] + view[k + 4] * p[1] + view[k + 8] * p[2] + view[k + 12]; a[k] = Math.min(a[k], v); b[k] = Math.max(b[k], v); } } this.shadeStep = clamp(Math.max(b[0] - a[0], b[1] - a[1]) / this.shadeN * 2.4, .03, .16); this.sunM = mul(ortho(a[0], b[0], a[1], b[1], -b[2] - .5, -a[2] + .5), view);
    }

    /* ---- colours ---- */
    paint(tones, soft = true) { this.tones = tones; this.tint(!soft || calm()); this.ask(); }
    tint(now) {
      const t = this.toneData, lit = this.lit; if (!t) return; const m = this.mix, C = {}; for (const [k, v] of Object.entries(this.opt.tones ? { ...TONES, ...this.opt.tones } : TONES)) C[k] = rgb(v);
      this.L.blocks.forEach((b, i) => { const o = i * 8, c = C[this.tones[b[0]]] || C.card, a = !lit || lit.has(b[0]) ? 255 : 0; for (let k = 0; k < 4; k++) { const to = k < 3 ? c[k] : a, from = now ? to : Math.round(mix(t[o + k], t[o + 4 + k], m)); t[o + k] = from; t[o + 4 + k] = to; } });
      const gl = this.gl; gl.bindBuffer(gl.ARRAY_BUFFER, this.B.tone); gl.bufferData(gl.ARRAY_BUFFER, t, gl.DYNAMIC_DRAW); this.mix = now ? 1 : 0;
    }
    light(boxes, places) { this.lit = boxes ? new Set(boxes) : null; this.litPlaces = new Set(places || []); this.quietTo = boxes ? 1 : 0; if (calm()) this.quiet = this.quietTo; this.tint(calm()); this.ask(); }
    names(list) { this.pins = list || []; this.ask(); }
    select(box, place = null) { this.mark[0] = box ?? -1; this.place = box === null || box === undefined ? place : null; this.ask(); }

    /* ---- the eye ---- */
    eye(c = this.cam) { const cp = Math.cos(c.pitch); return [c.x + c.dist * Math.sin(c.yaw) * cp, c.y + c.dist * Math.sin(c.pitch), c.z + c.dist * Math.cos(c.yaw) * cp]; }
    see(c = this.cam) {
      const e = this.eye(c), cp = Math.cos(c.pitch), f = [-Math.sin(c.yaw) * cp, -Math.sin(c.pitch), -Math.cos(c.yaw) * cp], r = Math.hypot(...this.L.hi.map((v, i) => v - this.L.lo[i])) + 5, near = clamp(c.dist * .03, .06, 2); return mul(persp(c.fov, this.w / this.h, near, c.dist + r * 1.6), lookAt(e, [e[0] + f[0], e[1] + f[1], e[2] + f[2]]));
    }
    spot(m, x, y, z) { const w = m[3] * x + m[7] * y + m[11] * z + m[15]; return w <= .05 ? null : [(m[0] * x + m[4] * y + m[8] * z + m[12]) / w * .5 * this.w + this.w / 2, this.h / 2 - (m[1] * x + m[5] * y + m[9] * z + m[13]) / w * .5 * this.h, w]; }
    /* the smallest distance from which all these points are inside the picture */
    fit(points, yaw, pitch, fov, fill = .97) {
      const [pt, pr, pb, pl] = this.opt.pad?.() || [8, 8, 8, 8], wide = Math.max(60, this.w - pl - pr) * fill, tall = Math.max(60, this.h - pt - pb) * fill, mx = (pl + this.w - pr) / 2, my = (pt + this.h - pb) / 2;
      const lo = [0, 1, 2].map((i) => Math.min(...points.map((p) => p[i]))), hi = [0, 1, 2].map((i) => Math.max(...points.map((p) => p[i]))), c = { x: (lo[0] + hi[0]) / 2, y: (lo[1] + hi[1]) / 2, z: (lo[2] + hi[2]) / 2, yaw, pitch, fov, dist: 10 }; let a, b;
      const box = (d) => { c.dist = d; const m = this.see(c); let l = 1e9, r = -1e9, t = 1e9, u = -1e9; for (const p of points) { const s = this.spot(m, ...p); if (!s) return null; l = Math.min(l, s[0]); r = Math.max(r, s[0]); t = Math.min(t, s[1]); u = Math.max(u, s[1]); } return [l, r, t, u]; };
      for (let k = 0; k < 4; k++) { a = .5; b = 900; for (let i = 0; i < 24; i++) { const d = (a + b) / 2, s = box(d); if (s && s[1] - s[0] < wide && s[3] - s[2] < tall) b = d; else a = d; } const s = box(b); if (!s) break; const per = 2 * Math.tan(fov / 2) * b / this.h, dx = ((s[0] + s[1]) / 2 - mx) * per, dy = ((s[2] + s[3]) / 2 - my) * per, cy = Math.cos(yaw), sy = Math.sin(yaw); c.x += dx * cy + dy * sy * Math.sin(pitch); c.z += -dx * sy + dy * cy * Math.sin(pitch); c.y -= dy * Math.cos(pitch) * .999; }
      c.dist = b; return c;
    }
    whole() { return this.L.floors.flatMap(([x0, z0, x1, z1]) => [[x0, 0, z0], [x1, 0, z0], [x0, 0, z1], [x1, 0, z1], [x0, this.L.roof, z0], [x1, this.L.roof, z0], [x1, this.L.roof, z1]]); }   /* the walls in front are never drawn */
    corners(lo = this.L.lo, hi = this.L.hi) { return Array.from({ length: 8 }, (_, i) => [i & 1 ? hi[0] : lo[0], i & 2 ? hi[1] : lo[1], i & 4 ? hi[2] : lo[2]]); }
    fly(to, now) {
      const L = this.L; this.walkIn = null; let c;
      if (to === "above") { c = this.fit(this.whole(), 0, PI / 2 - .02, .2, .94); } else if (to?.aisle !== undefined) { const a = L.aisles[to.aisle]; if (!a) return; this.walkIn = a; c = { x: a.x, y: 1.65, z: a.z0 + 2.7, yaw: 0, pitch: .05, dist: .02, fov: 1.12 }; }
      else if (to?.box !== undefined || to?.place !== undefined) { const p = to.place ?? this.D.boxes[to.box]?.[0], s = L.spots[p]; if (!s) return; c = s.floor ? { x: s.x, y: .7, z: s.z, yaw: -.5, pitch: .5, dist: 7, fov: .75 } : { x: s.x, y: s.y + .62, z: s.z, yaw: s.face * .72, pitch: .1, dist: 4, fov: .86 }; }
      else if (to?.boxes?.length) { const ps = [...new Set(to.boxes.map((b) => this.D.boxes[b]?.[0]))].map((p) => L.spots[p]).filter(Boolean), pts = ps.flatMap((s) => this.corners([s.x - s.d / 2, s.y, s.z - s.w / 2], [s.x + s.d / 2, s.y + 1.4, s.z + s.w / 2])); const around = ps.length < 3 ? 3.5 : 1; pts.push(...pts.map((p) => [p[0] - around, p[1], p[2] - around]), ...pts.map((p) => [p[0] + around, p[1], p[2] + around])); c = this.fit(pts, clamp(this.near(this.goal.yaw), -.75, .75) || -.55, clamp(this.goal.pitch, .5, .8), .6, .8); }
      else c = this.fit(this.whole(), -.52, .6, .5, .97);
      c.yaw = this.cam.yaw + this.near(c.yaw - this.cam.yaw); this.v = { yaw: 0, pitch: 0, x: 0, z: 0 }; this.goal = { ...c }; this.fresh = to === "whole" || to === undefined;
      if (now || calm()) { this.cam = { ...c }; this.tween = null; } else this.tween = { from: { ...this.cam }, at: performance.now(), for: clamp(500 + Math.abs(Math.log(c.dist / this.cam.dist)) * 160, 600, 1100) }; this.opt.moved?.(this.walkIn ? "walk" : "turn"); this.ask();
    }
    near(a) { return ((a + PI) % (2 * PI) + 2 * PI) % (2 * PI) - PI; }
    turn(yaw, pitch) { this.stopFly(); const g = this.goal; g.yaw += yaw; g.pitch = clamp(g.pitch + pitch, this.walkIn ? -.9 : .06, this.walkIn ? .9 : PI / 2 - .02); this.ask(); }
    zoom(times, sx, sy) {
      if (this.walkIn) return this.walk((times > 1 ? -1 : 1) * Math.abs(Math.log(times)) * 5); this.stopFly(); const g = this.goal, was = g.dist, r = Math.hypot(...this.L.hi.map((v, i) => v - this.L.lo[i])); g.dist = clamp(g.dist * times, 1.6, r * 2.2 + 6);
      if (sx !== undefined) { const at = this.ground(sx, sy, g), k = 1 - g.dist / was; if (at) { g.x += (at[0] - g.x) * k; g.z += (at[2] - g.z) * k; this.stay(); } } this.ask();
    }
    walk(m) { if (!this.walkIn) return; this.stopFly(); const g = this.goal; g.x -= Math.sin(g.yaw) * m; g.z -= Math.cos(g.yaw) * m; this.stay(); this.ask(); }
    pan(dx, dy, c = this.goal) { if (this.walkIn) return this.walk(dy * .02); this.stopFly(); const per = 2 * Math.tan(c.fov / 2) * c.dist / this.h, cy = Math.cos(c.yaw), sy = Math.sin(c.yaw), f = dy * per / Math.max(.35, Math.sin(c.pitch)); c.x -= dx * per * cy + f * sy; c.z -= -dx * per * sy + f * cy; this.stay(); this.ask(); }
    stay() { const g = this.goal, { lo, hi } = this.L, w = this.walkIn; if (w) { g.x = clamp(g.x, w.x - S.way / 2 + .45, w.x + S.way / 2 - .45); g.z = clamp(g.z, w.z1 - .2, w.z0 + 3); } else { g.x = clamp(g.x, lo[0], hi[0]); g.z = clamp(g.z, lo[2], hi[2]); } }
    ground(sx, sy, c) { const e = this.eye(c), t = Math.tan(c.fov / 2), nx = (sx / this.w * 2 - 1) * t * this.w / this.h, ny = (1 - sy / this.h * 2) * t, cp = Math.cos(c.pitch), sp = Math.sin(c.pitch), cy = Math.cos(c.yaw), s = Math.sin(c.yaw), f = [-s * cp, -sp, -cy * cp], r = [cy, 0, -s], u = cross(r, f), d = [0, 1, 2].map((i) => f[i] + r[i] * nx + u[i] * ny); if (d[1] > -.02) return null; const k = (e[1] - 1) / -d[1]; return [e[0] + d[0] * k, 1, e[2] + d[2] * k]; }
    stopFly() { if (this.tween) { this.goal = { ...this.cam }; this.tween = null; } this.fresh = false; }

    /* ---- hands and keys ---- */
    listen() {
      const c = this.canvas, held = new Map(), on = (t, k, f, o) => { t.addEventListener(k, f, o); (this.off ||= []).push(() => t.removeEventListener(k, f, o)); }, at = (e) => { const r = c.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }; let moved = 0, last = null, pinch = 0;
      let tapped = 0;   /* two taps with a finger go there, as two clicks do */
      on(c, "pointerdown", (e) => { c.setPointerCapture(e.pointerId); held.set(e.pointerId, at(e)); this.v = { yaw: 0, pitch: 0, x: 0, z: 0 }; if (held.size === 1) moved = 0; last = performance.now(); pinch = 0; this.hold = true; c.style.cursor = "grabbing"; });
      on(c, "pointermove", (e) => {
        const p = at(e), was = held.get(e.pointerId); if (!was) { if (e.pointerType !== "touch") this.over(p); return; } const dx = p[0] - was[0], dy = p[1] - was[1], now = performance.now(), dt = clamp((now - last) / 1000, .004, .1); held.set(e.pointerId, p); moved += Math.hypot(dx, dy); if (moved < (e.pointerType === "touch" ? 10 : 4)) return; this.hover(-1, null); last = now;
        if (held.size === 2) { const [a, b] = [...held.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (this.walkIn) { if (pinch) this.walk((d - pinch) * .03); pinch = d; return; } if (pinch) this.zoom(pinch / Math.max(d, 1), (a[0] + b[0]) / 2, (a[1] + b[1]) / 2); pinch = d; this.pan(dx / 2, dy / 2); return; }
        if (e.shiftKey || e.buttons & 6) { this.pan(dx, dy); return; }
        if (this.walkIn && e.pointerType === "touch" && Math.abs(dy) > Math.abs(dx)) { this.walk(dy * .028); return; }
        const k = this.walkIn ? -.0032 : .0055; this.turn(-dx * k, dy * k * (this.walkIn ? 1 : 1)); this.v.yaw = mix(this.v.yaw, -dx * k / dt, .4); this.v.pitch = mix(this.v.pitch, dy * k / dt, .4);
      });
      const up = (e) => { if (!held.delete(e.pointerId)) return; pinch = 0; if (held.size) return; this.hold = false; c.style.cursor = "grab"; if (performance.now() - last > 70 || calm()) this.v = { yaw: 0, pitch: 0, x: 0, z: 0 }; if (moved < (e.pointerType === "touch" ? 10 : 4) && e.type === "pointerup" && e.button === 0) { const hit = this.pick(at(e)), t = performance.now(), twice = e.pointerType === "touch" && t - tapped < 320; tapped = twice ? 0 : t; if (twice && hit) this.fly(hit.box >= 0 ? { box: hit.box } : { place: hit.place }); else this.opt.press?.(hit); } this.ask(); };
      on(c, "pointerup", up); on(c, "pointercancel", up); on(c, "pointerleave", () => this.hover(-1, null)); on(c, "contextmenu", (e) => e.preventDefault());
      on(c, "dblclick", (e) => { const hit = this.pick(at(e)); if (hit) this.fly(hit.box >= 0 ? { box: hit.box } : { place: hit.place }); });
      on(c, "wheel", (e) => { e.preventDefault(); const step = clamp(e.deltaY * (e.deltaMode ? 16 : 1), -160, 160); if (this.walkIn) this.walk(-step * .012); else this.zoom(Math.exp(step * .0016), ...at(e)); }, { passive: false });
      on(c, "keydown", (e) => {
        if (e.ctrlKey || e.metaKey || e.altKey) return; const w = this.walkIn, k = e.key, go = { ArrowLeft: () => w ? this.turn(.12, 0) : e.shiftKey ? this.pan(60, 0) : this.turn(-.12, 0), ArrowRight: () => w ? this.turn(-.12, 0) : e.shiftKey ? this.pan(-60, 0) : this.turn(.12, 0), ArrowUp: () => w ? this.walk(1.1) : e.shiftKey ? this.pan(0, 60) : this.turn(0, .09), ArrowDown: () => w ? this.walk(-1.1) : e.shiftKey ? this.pan(0, -60) : this.turn(0, -.09), "+": () => this.zoom(.82), "=": () => this.zoom(.82), "-": () => this.zoom(1.22), "0": () => this.fly("whole"), w: () => this.walk(1.1), s: () => this.walk(-1.1), Escape: () => { if (!w) return false; this.fly("whole"); } }[k];
        if (go && go() !== false) { e.preventDefault(); e.stopPropagation(); }
      });
      on(c, "webglcontextlost", (e) => { e.preventDefault(); this.lost = true; }); on(c, "webglcontextrestored", () => { this.lost = false; this.build(); this.upload(); this.ask(); });
      this.watch = new ResizeObserver(() => { this.size(); if (this.fresh && this.D.places.length) this.fly("whole", true); this.ask(); }); this.watch.observe(this.el); const theme = globalThis.matchMedia("(prefers-color-scheme: dark)"); on(theme, "change", () => { this.look = palette(this.el); this.ask(); });
    }
    size() { const r = this.el.getBoundingClientRect(); this.w = Math.max(1, r.width); this.h = Math.max(1, r.height); this.dpr = this.soft ? 1 : Math.min(2, globalThis.devicePixelRatio || 1); this.idOld = true; }
    over(p) { this.overAt = p; if (this.overWait) return; this.overWait = setTimeout(() => { this.overWait = 0; if (!this.canvas.isConnected || this.hold || this.busy) return; const hit = this.pick(this.overAt); this.hover(hit?.box ?? -1, hit); }, 60); }
    hover(box, hit) { const key = hit ? (box >= 0 ? box : "p" + hit.place) : ""; if (this.hoverKey === key) return; this.hoverKey = key; this.mark[1] = box; this.hint = hit ? this.opt.hover?.(hit) || "" : ""; this.hintAt = hit; this.canvas.style.cursor = hit && box >= 0 ? "pointer" : this.hold ? "grabbing" : "grab"; this.ask(); }

    /* ---- which box is under this point: drawn once with numbers for colours, kept until the eye moves ---- */
    pick([x, y]) {
      const gl = this.gl; if (this.lost || !this.D.places.length) return null; const w = Math.max(1, Math.round(this.w / 1.5)), h = Math.max(1, Math.round(this.h / 1.5));
      if (this.idOld) {
        if (this.idSize !== w + "x" + h) { this.idSize = w + "x" + h; for (const [r, f] of [[this.idC, gl.RGBA8], [this.idD, gl.DEPTH_COMPONENT16]]) { gl.bindRenderbuffer(gl.RENDERBUFFER, r); gl.renderbufferStorage(gl.RENDERBUFFER, f, w, h); } gl.bindFramebuffer(gl.FRAMEBUFFER, this.idF); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, this.idC); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, this.idD); this.ids = new Uint8Array(w * h * 4); }
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.idF); gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE); gl.disable(gl.BLEND); gl.depthMask(true); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); const P = this.P.box; gl.useProgram(P.p); gl.uniformMatrix4fv(P.at.uM, false, this.see()); gl.uniform1i(P.at.uPass, 2); gl.uniform1i(P.at.uShade, 0); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.shadeT);
        if (this.nBox) { gl.bindVertexArray(this.A.box); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, this.nBox); } if (this.nEmpty) { gl.bindVertexArray(this.A.empty); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, this.nEmpty); } gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, this.ids); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.bindVertexArray(null); this.idOld = false;
      }
      const px = clamp(Math.floor(x / this.w * w), 0, w - 1), py = clamp(h - 1 - Math.floor(y / this.h * h), 0, h - 1), o = (py * w + px) * 4, n = this.ids[o] + this.ids[o + 1] * 256 + this.ids[o + 2] * 65536 - 1; if (n < 0) return null; const boxes = this.D.boxes.length; return n < boxes ? { box: n, place: this.D.boxes[n][0] } : { box: -1, place: n - boxes };
    }

    /* ---- one frame ---- */
    ask() { if (this.waiting || this.dead) return; this.waiting = true; requestAnimationFrame((t) => { this.waiting = false; this.frame(t); }); }
    frame(t) {
      if (this.dead || this.lost || this.w < 40 || this.h < 40) return; if (!this.canvas.isConnected) { this.last = 0; if (this.was) this.destroy(); return; } this.was = true; const cpu = performance.now(), gap = this.last ? t - this.last : 16, dt = clamp(gap / 1000, .001, .05); this.last = t; let going = false; const c = this.cam, g = this.goal;
      if (this.tween) { const k = clamp((cpu - this.tween.at) / this.tween.for, 0, 1), e = k < .5 ? 4 * k ** 3 : 1 - (-2 * k + 2) ** 3 / 2, f = this.tween.from; for (const p of ["x", "y", "z", "yaw", "pitch", "fov"]) c[p] = mix(f[p], g[p], e); c.dist = Math.exp(mix(Math.log(f.dist), Math.log(g.dist), e)); if (k >= 1) this.tween = null; going = true; }
      else {
        if (!this.hold && (Math.abs(this.v.yaw) > .02 || Math.abs(this.v.pitch) > .02)) { g.yaw += this.v.yaw * dt; g.pitch = clamp(g.pitch + this.v.pitch * dt, this.walkIn ? -.9 : .06, this.walkIn ? .9 : PI / 2 - .02); const d = Math.exp(-4.5 * dt); this.v.yaw *= d; this.v.pitch *= d; going = true; }
        const k = calm() ? 1 : 1 - Math.exp(-16 * dt); let far = 0; for (const p of ["x", "y", "z", "yaw", "pitch", "fov"]) { const d = g[p] - c[p]; c[p] += d * k; far = Math.max(far, Math.abs(d) / (p[0] === "y" || p[0] === "p" || p[0] === "f" ? 1 : Math.max(1, c.dist * .3))); } const d = Math.log(g.dist / c.dist); c.dist *= Math.exp(d * k); far = Math.max(far, Math.abs(d)); if (far > .0004) going = true; else Object.assign(c, g);
      }
      const moving = going; if (this.carry) { this.carried(cpu); going = true; } if (this.mix < 1) { this.mix = Math.min(1, this.mix + dt / .24); going = true; } if (this.quiet !== this.quietTo) { const s = dt / .28; this.quiet = Math.abs(this.quietTo - this.quiet) < s ? this.quietTo : this.quiet + Math.sign(this.quietTo - this.quiet) * s; going = true; }
      this.busy = moving; if (moving) this.idOld = true;
      /* a slow computer gets a coarser picture while it moves, and the sharp one as soon as it stands still */
      if (moving && gap < 4000 && gap !== 16) { this.gaps.push(gap); if (this.gaps.length > 14 || (gap > 120 && this.gaps.length > 2)) { const avg = this.gaps.reduce((a, b) => a + b) / this.gaps.length; if (avg > 30 && this.scale > .35) this.scale = Math.max(.35, this.scale * (avg > 120 ? .5 : .8)); this.gaps = []; } } const scale = moving ? this.scale : 1;
      const W = Math.round(this.w * this.dpr * scale), H = Math.round(this.h * this.dpr * scale); if (this.canvas.width !== W || this.canvas.height !== H) { this.canvas.width = W; this.canvas.height = H; }
      this.draw(W, H); this.over_(); const n = this.count; n.frames++; n.cpu = n.cpu ? mix(n.cpu, performance.now() - cpu, .1) : performance.now() - cpu; n.gap = n.gap ? mix(n.gap, gap, .1) : gap; if (going) this.ask(); else { this.last = 0; if (scale < 1) this.ask(); }
    }
    draw(W, H) {
      const gl = this.gl, k = this.look, dark = k.dark, lin = (hex) => rgb(hex).map((v) => (v / 255) ** 2.2), srgb = (hex) => rgb(hex).map((v) => v / 255); let draws = 0, tris = 0; const inst = (n, v) => { gl.drawArraysInstanced(gl.TRIANGLES, 0, v, n); draws++; tris += n * v / 3; };
      gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE); gl.disable(gl.BLEND); gl.depthMask(true); gl.depthFunc(gl.LEQUAL);
      if (this.shadeOld) { this.shadeOld = false; gl.bindFramebuffer(gl.FRAMEBUFFER, this.shadeF); gl.viewport(0, 0, this.shadeN, this.shadeN); gl.clear(gl.DEPTH_BUFFER_BIT); gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1.5, 2); let P = this.P.boxDark; gl.useProgram(P.p); gl.uniformMatrix4fv(P.at.uM, false, this.sunM); gl.uniform1i(P.at.uPass, 0); if (this.nBox) { gl.bindVertexArray(this.A.box); inst(this.nBox, 36); } P = this.P.stickDark; gl.useProgram(P.p); gl.uniformMatrix4fv(P.at.uM, false, this.sunM); if (this.nSteel) { gl.bindVertexArray(this.A.stick); inst(this.nSteel, 36); } gl.disable(gl.POLYGON_OFFSET_FILL); gl.bindFramebuffer(gl.FRAMEBUFFER, null); }
      const M = this.M = this.see(); gl.viewport(0, 0, W, H); gl.clearColor(...srgb(k.sheet), 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT); if (!this.D.places.length) { this.count.draws = 0; return; } gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.shadeT);
      const use = (P) => { gl.useProgram(P.p); const a = P.at; gl.uniformMatrix4fv(a.uM, false, M); if (a.uShade !== undefined) { gl.uniform1i(a.uShade, 0); gl.uniformMatrix4fv(a.uSunM, false, this.sunM); gl.uniform3fv(a.uSun, this.sun); gl.uniform3fv(a.uSunC, dark ? [.78, .74, .68] : [1.02, .97, .88]); gl.uniform3fv(a.uSky, dark ? [.27, .3, .31] : [.52, .55, .57]); gl.uniform3fv(a.uLow, dark ? [.12, .13, .13] : [.3, .3, .3]); gl.uniform3fv(a.uPaper, lin(dark ? "#2a302e" : "#e6eae8")); gl.uniform1f(a.uQuiet, this.quiet); gl.uniform1f(a.uTexel, 1 / this.shadeN); gl.uniform1f(a.uStep, this.shadeStep); } return a; };
      const through = this.quiet > 0 && this.lit?.size > 0 && this.nBox > 0; let a = use(this.P.stick); gl.uniform3fv(a.uSteel, [dark ? "#7d8b88" : "#6b7b77", dark ? "#98a5a2" : "#8b9a97", dark ? "#6d7a77" : "#7f8d8a", dark ? "#6f7a77" : "#b9c3bf"].flatMap(srgb)); gl.bindVertexArray(this.A.stick); inst(this.nStick, 36);
      a = use(this.P.wall); gl.uniform1f(a.uHigh, this.L.roof); gl.uniform3fv(a.uWall, srgb(dark ? "#2d3432" : "#e4e8e6")); gl.cullFace(gl.FRONT); gl.bindVertexArray(this.A.wall); inst(this.nFloor, 36); gl.cullFace(gl.BACK);
      if (this.nBox) { a = use(this.P.box); gl.uniform1i(a.uPass, 0); gl.uniform1f(a.uMix, this.mix); gl.uniform2f(a.uMark, ...this.mark); gl.uniform3fv(a.uMain, srgb(k.main)); gl.bindVertexArray(this.A.box); if (through) { gl.uniform1i(a.uPass, 4); inst(this.nBox, 36); gl.enable(gl.STENCIL_TEST); gl.stencilFunc(gl.ALWAYS, 1, 1); gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE); gl.uniform1i(a.uPass, 3); inst(this.nBox, 36); gl.disable(gl.STENCIL_TEST); } else inst(this.nBox, 36); a = use(this.P.pallet); gl.uniform3fv(a.uWood, srgb("#b99a6e")); gl.bindVertexArray(this.A.pallet); inst(this.nPallet, PALLET.length / 6); }
      gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); a = use(this.P.floor); gl.uniform3fv(a.uFloor, srgb(dark ? "#3a413f" : "#c9cecc")); gl.disable(gl.CULL_FACE); gl.bindVertexArray(this.A.floor); inst(this.nFloor, 6);
      gl.depthMask(false); gl.disable(gl.CULL_FACE); a = use(this.P.text); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, this.textT); gl.uniform1i(a.uText, 1); gl.uniform1f(a.uPx, this.h / (2 * Math.tan(this.cam.fov / 2))); gl.uniform3fv(a.uInk, srgb(k.mute)); gl.uniform3fv(a.uPlate, dark ? [.78, .8, .79] : [.97, .98, .97]); gl.uniform1f(a.uQuiet2, this.quiet); if (this.nText) { gl.bindVertexArray(this.A.text); inst(this.nText, 6); } gl.enable(gl.CULL_FACE);
      /* what is lit is also seen through what stands in front of it */
      if (through) { gl.enable(gl.STENCIL_TEST); gl.stencilFunc(gl.EQUAL, 0, 1); gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.shadeT); a = use(this.P.box); gl.uniform1i(a.uPass, 1); gl.uniform1f(a.uMix, 1); gl.uniform2f(a.uMark, -1, -1); gl.uniform3fv(a.uMain, srgb(k.main)); gl.depthFunc(gl.GREATER); gl.bindVertexArray(this.A.box); inst(this.nBox, 36); gl.depthFunc(gl.LEQUAL); gl.disable(gl.STENCIL_TEST); }
      gl.depthMask(true); gl.bindVertexArray(null); this.count.draws = draws; this.count.tris = tris;
    }
    top(i) { const p = this.D.boxes[i]?.[0], s = this.L.spots[p]; if (!s) return null; if (!this.tops) this.tops = new WeakMap(); let m = this.tops.get(this.L); if (!m) { m = new Map(); for (const b of this.L.blocks) { const y = b[2] + b[5] / 2, was = m.get(b[0]); if (!was || y > was[1]) m.set(b[0], [b[1], y, b[3]]); } this.tops.set(this.L, m); } return m.get(i) || [s.x, s.y + .3, s.z]; }
    over_() {
      const M = this.M, list = [], put = (p, o) => { const s = p && this.spot(M, ...p); if (s) list.push({ ...o, x: s[0], y: s[1], far: s[2] }); }, px = this.h / (2 * Math.tan(this.cam.fov / 2));
      if (this.hint && this.hintAt) { const p = this.hintAt.box >= 0 ? this.top(this.hintAt.box) : this.above(this.hintAt.place); put(p, { text: this.hint, kind: "hover", must: true }); }
      if (this.place !== null && this.place !== undefined && this.D.places[this.place]) put(this.above(this.place), { text: this.D.places[this.place][0], kind: "pin", must: true }); const pins = []; for (const n of this.pins) { const p = n.box !== undefined ? this.top(n.box) : this.above(n.place), s = p && this.spot(M, ...p); if (s && s[0] > -40 && s[1] > -40 && s[0] < this.w + 40 && s[1] < this.h + 40) pins.push({ text: n.text, kind: "pin", x: s[0], y: s[1], far: s[2], first: n.first ? 0 : 1 }); } pins.sort((a, b) => a.first - b.first || a.far - b.far); list.push(...pins.slice(0, 60));
      if (!this.walkIn) { if (this.L.buildings.length > 1) for (const b of this.L.buildings) if (b.name) put([(b.x0 + b.x1) / 2, 0, b.z0 + .9], { text: b.name, kind: "building", lift: -14 }); for (const a of this.L.aisles) { const at = [a.x, .1, a.z0 + .75], s = this.spot(M, ...at); if (s && 1.5 * px / s[2] < 27) put(at, { text: a.name, kind: "aisle", lift: -8 }); } }
      this.tag.draw(list, this.look, this.w, this.h); if (this.opt.named && (this.toldNames !== this.tag.left)) { this.toldNames = this.tag.left; this.opt.named(this.tag.shown, this.tag.left); }
    }
    above(i) { const s = this.L.spots[i]; return s && [s.x + s.face * .3, s.y + (s.floor ? .1 : .5), s.z]; }
    stats() { const n = this.count; return { kind: this.kind, draws: n.draws, triangles: Math.round(n.tris), blocks: this.nBox, sticks: this.nStick, letters: this.nText, frames: n.frames, cpu: n.cpu, gap: n.gap, scale: this.scale, soft: this.soft, spots: this.D.places.length, boxes: this.D.boxes.length }; }
    shot() { this.frame(performance.now()); return this.canvas.toDataURL("image/png"); }
    destroy() { if (this.dead) return; this.dead = true; this.off?.forEach((f) => f()); this.watch?.disconnect(); clearTimeout(this.overWait); this.gl.getExtension("WEBGL_lose_context")?.loseContext(); this.canvas.remove(); this.tag.root.remove(); }
  }

  /* ---- the flat view: every aisle from the front, drawn as an elevation. For a browser without WebGL2, and for whoever likes it better ---- */
  class Flat {
    constructor(el, opt) {
      this.kind = "flat"; this.el = el; this.opt = opt; this.D = { places: [], boxes: [], sides: "both" }; this.look = palette(el); this.lit = null; this.litPlaces = new Set(); this.sel = [null, null]; this.pins = []; this.count = { frames: 0, cpu: 0 }; this.cells = []; this.tones = [];
      this.wrap = tag("div", { position: "absolute", inset: "0", overflow: "auto" }, el); this.canvas = tag("canvas", { display: "block", cursor: "pointer", outline: "none" }, this.wrap); this.tag = new Names(el); const on = (t, k, f) => { t.addEventListener(k, f); (this.off ||= []).push(() => t.removeEventListener(k, f)); };
      const at = (e) => { const r = this.canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }; on(this.canvas, "click", (e) => this.opt.press?.(this.pick(at(e)))); on(this.canvas, "pointermove", (e) => { if (e.pointerType === "touch") return; const hit = this.pick(at(e)), key = hit ? hit.box + "/" + hit.place : ""; if (key !== this.hoverKey) { this.hoverKey = key; this.hintAt = hit; this.hint = hit ? this.opt.hover?.(hit) || "" : ""; this.ask(); } }); on(this.canvas, "pointerleave", () => { this.hoverKey = ""; this.hint = ""; this.ask(); });
      on(this.wrap, "scroll", () => this.ask()); this.watch = new ResizeObserver(() => { this.place(); this.ask(); }); this.watch.observe(el); on(globalThis.matchMedia("(prefers-color-scheme: dark)"), "change", () => { this.look = palette(el); this.ask(); });
    }
    data(d) { this.D = d; this.tones = d.boxes.map(() => "card"); this.place(); this.ask(); }
    place() {
      const { places, boxes, sides } = this.D, w = this.el.clientWidth || 300, by = new Map(), on = places.map(() => []); boxes.forEach((b, i) => on[b[0]]?.push(i)); this.on = on;
      places.forEach((p, i) => { const k = p[6] === "rack" ? `${p[1]}\u0000${p[2]}` : "\u0001floor"; if (!by.has(k)) by.set(k, []); by.get(k).push([p, i]); });
      const rows = [], widest = Math.max(8, ...[...by].filter(([k]) => k !== "\u0001floor").map(([, l]) => { const s = Math.max(...l.map(([p]) => p[5])), b = Math.max(...l.map(([p]) => sides === "one" ? p[3] : Math.ceil(p[3] / 2))); return b * (s + .35); })), cell = clamp((w - 54) / widest, 9, 46), ch = clamp(cell * .8, 12, 30); let y = this.opt.above || 14; this.cells = []; this.heads = [];
      for (const [k, list] of [...by].sort((a, b) => nat(a[0], b[0]))) {
        if (k === "\u0001floor") continue; const [b, a] = k.split("\u0000"), s = Math.max(...list.map(([p]) => p[5])), sideList = sides === "one" ? [0] : [1, 0]; this.heads.push({ text: `Aisle ${a}` + (b ? `, ${b}` : ""), x: 14, y: y + 6, big: true }); y += 24;
        for (const odd of sideList) { const mine = list.filter(([p]) => sides === "one" || p[3] % 2 === odd); if (!mine.length) continue; const high = Math.max(...mine.map(([p]) => p[4])); if (sides !== "one") { this.heads.push({ text: odd ? "Left" : "Right", x: 14, y: y + high * (ch + 3) / 2 }); } for (const [p, i] of mine) { const slot = sides === "one" ? p[3] - 1 : Math.ceil(p[3] / 2) - 1; this.cells.push([i, 50 + (slot * (s + .35) + p[5] - 1) * cell, y + (high - p[4]) * (ch + 3), cell - 3, ch]); } y += high * (ch + 3) + 12; }
        rows.push(y); y += 14;
      }
      const floor = by.get("\u0001floor"); if (floor) { this.heads.push({ text: "On the floor", x: 14, y: y + 6, big: true }); y += 24; let x = 14; for (const [p, i] of floor) { const cw = Math.max(90, Math.min(w - 28, on[i].length * 34 + 30)); if (x + cw > w - 10 && x > 14) { x = 14; y += 66; } this.cells.push([i, x, y, cw, 40]); this.heads.push({ text: p[0], x: x, y: y + 52 }); x += cw + 12; } y += 70; }
      this.H = Math.max(y + (this.opt.below || 10), this.el.clientHeight); this.W = Math.max(w - (this.H > this.el.clientHeight ? 14 : 0), widest * cell + 60 > w ? widest * cell + 60 : 0); this.dpr = Math.min(2, globalThis.devicePixelRatio || 1); const most = 16000 / this.dpr; this.H = Math.min(this.H, most); this.canvas.width = this.W * this.dpr; this.canvas.height = this.H * this.dpr; css(this.canvas, { width: this.W + "px", height: this.H + "px" });
    }
    paint(tones) { this.tones = tones; this.ask(); } light(b, p) { this.lit = b ? new Set(b) : null; this.litPlaces = new Set(p || []); this.ask(); } names(l) { this.pins = l || []; this.ask(); } select(b, p) { this.sel = [b ?? null, p ?? null]; this.ask(); }
    pick([x, y]) { const c = this.cells.find(([, a, b, w, h]) => x >= a && y >= b && x <= a + w && y <= b + h); if (!c) return null; const on = this.on[c[0]]; if (!on.length) return { box: -1, place: c[0] }; const share = this.parts(c), k = share.findIndex((s) => y >= s[2] && x >= s[1] && x <= s[1] + s[3]); return { box: k >= 0 ? share[k][0] : on[0], place: c[0] }; }
    parts([i, x, y, w, h]) { const on = this.on[i], boxes = this.D.boxes; if (this.D.places[i][6] !== "rack") return on.map((b, k) => { const hh = clamp(boxes[b][1], .12, 1) * (h - 4); return [b, x + 5 + k * 34, y + h - 2 - hh, 28, hh]; }); const all = on.reduce((n, b) => n + boxes[b][1], 0), fit = Math.min(1, 1 / (all || 1)); let at = y + h - 1.5; return on.map((b) => { const hh = Math.max(2.5, boxes[b][1] * fit * (h - 3)); at -= hh; return [b, x + 1.5, at, w - 3, hh]; }); }
    ask() { if (this.waiting || this.dead) return; this.waiting = true; requestAnimationFrame(() => { this.waiting = false; this.draw(); }); }
    draw() {
      if (this.dead) return; const t = performance.now(), g = this.canvas.getContext("2d"), k = this.look; g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0); g.clearRect(0, 0, this.W, this.H); g.textBaseline = "middle"; const T = { ...TONES, ...this.opt.tones }, font = getComputedStyle(this.el).fontFamily;
      for (const x of this.heads) { g.font = (x.big ? "600 14px " : "500 12px ") + font; g.fillStyle = x.big ? k.ink : k.mute; g.fillText(x.text, x.x, x.y); }
      for (const c of this.cells) { const [i, x, y, w, h] = c, bright = !this.lit || this.litPlaces.has(i) || this.on[i].some((b) => this.lit.has(b)); g.globalAlpha = bright ? 1 : .45; g.strokeStyle = this.litPlaces.has(i) ? k.main : k.line; g.lineWidth = this.litPlaces.has(i) ? 2 : 1; g.strokeRect(x + .5, y + .5, w - 1, h - 1); for (const [b, a, d, e, f] of this.parts(c)) { const on = !this.lit || this.lit.has(b); g.globalAlpha = on ? 1 : .22; g.fillStyle = T[this.tones[b]] || T.card; g.fillRect(a, d, e, f); if (this.lit && on || this.sel[0] === b) { g.globalAlpha = 1; g.strokeStyle = k.main; g.lineWidth = this.sel[0] === b ? 3 : 2; g.strokeRect(x, y, w, h); } } if (this.sel[1] === i && this.sel[0] === null) { g.globalAlpha = 1; g.strokeStyle = k.main; g.lineWidth = 3; g.strokeRect(x, y, w, h); } } g.globalAlpha = 1;
      const list = [], at = (i) => { const c = this.cells.find((c) => c[0] === i); return c && [c[1] + c[3] / 2 - this.wrap.scrollLeft, c[2] - this.wrap.scrollTop]; }; if (this.hint && this.hintAt) { const p = at(this.hintAt.place); if (p) list.push({ text: this.hint, kind: "hover", x: p[0], y: p[1], must: true, lift: 4 }); } if (this.pins.length <= 12) for (const n of this.pins) { const p = at(n.place ?? this.D.boxes[n.box]?.[0]); if (p) list.push({ text: n.text, kind: "pin", x: p[0], y: p[1], lift: 3 }); } this.tag.draw(list, k, this.el.clientWidth, this.el.clientHeight); this.opt.named?.(this.tag.shown, this.tag.left); this.count.frames++; this.count.cpu = performance.now() - t;
    }
    fly(to) { const p = to?.place ?? this.D.boxes[to?.box ?? to?.boxes?.[0]]?.[0], c = p !== undefined && this.cells.find((c) => c[0] === p), y = c ? c[2] - this.el.clientHeight / 2 : to?.aisle !== undefined ? 0 : 0; if (c || typeof to === "string") this.wrap.scrollTo({ top: Math.max(0, y), behavior: calm() ? "auto" : "smooth" }); this.opt.moved?.("flat"); }
    walk() {} turn() {} zoom() {} stats() { return { kind: "flat", draws: 0, ...this.count, spots: this.D.places.length, boxes: this.D.boxes.length }; } shot() { this.draw(); return this.canvas.toDataURL("image/png"); } destroy() { this.dead = true; this.off?.forEach((f) => f()); this.watch.disconnect(); this.wrap.remove(); this.tag.root.remove(); }
  }

  function mount(el, opt = {}) {
    if (getComputedStyle(el).position === "static") el.style.position = "relative";
    if (!opt.flat) { try { return new Solid(el, opt); } catch (e) { if (!/WebGL2/.test(e.message)) globalThis.console?.warn("The shelves are drawn flat: " + e.message); } }
    return new Flat(el, opt);
  }
  /* A read-only picture from the JSON of stock.picture(). Names are shown on hover or press; what is lit in the JSON is lit here. */
  function picture(el, json, opt = {}) {
    const say = (hit) => { if (!hit) return ""; const at = json.places[hit.place]?.[0] || "", b = json.boxes[hit.box]; return b ? [b[3], at, b[4]].filter(Boolean).join(", ") : at + ", empty"; }, view = mount(el, { ...opt, hover: say, press: (hit) => { view.select(hit?.box >= 0 ? hit.box : null, hit?.place ?? null); view.names(hit ? [{ ...(hit.box >= 0 ? { box: hit.box } : { place: hit.place }), text: say(hit), first: true }] : []); opt.press?.(hit); } });
    view.data({ places: json.places, boxes: json.boxes.map((b) => [b[0], b[1], b[6]]), sides: json.sides }); view.paint(json.boxes.map((b) => b[2]), false); const lit = json.boxes.flatMap((b, i) => b[5] ? [i] : []); if (lit.length) view.light(lit);
    view.canvas.setAttribute("role", "img"); view.canvas.setAttribute("aria-label", `${json.name || "The shelves"}: ${json.places.length} spots, ${new Set(json.boxes.map((b) => b[0])).size} with something in them.`); view.canvas.tabIndex = 0; return view;
  }
  return { mount, picture, layout, slow, TONES, S };
})();
