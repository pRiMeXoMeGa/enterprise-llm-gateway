// The 3D pictures of the LLM Gateway screens, version 5.
// A page marks a picture with <canvas data-3d="loom | spool | gate | cut">. This file finds it and draws into it.
// One 3D view does all pictures of a page and is given back when nothing moves, so many screens can be open at once.
import {
  WebGLRenderer, Scene, Group, Mesh, InstancedMesh, Object3D, Color, Fog, Vector3, Quaternion, Matrix4, Plane, Euler,
  PerspectiveCamera, OrthographicCamera, HemisphereLight, DirectionalLight, MeshStandardMaterial, ShadowMaterial,
  BoxGeometry, CylinderGeometry, SphereGeometry, TorusGeometry, CapsuleGeometry, PlaneGeometry, ExtrudeGeometry, TubeGeometry,
  Shape, Path, CatmullRomCurve3, CubicBezierCurve3,
} from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const C = { ink: '#0F1D2E', blue: '#1F4FBF', blueL: '#A9C4F2', sky: '#6E9BE6', pale: '#B9CDEC', paleD: '#3F6BB8', deep: '#17397F', red: '#C4261D', amber: '#F0A51E', honey: '#A5670B', copper: '#AD7420', wood: '#6E430C', cream: '#FBE6B4', white: '#FFFFFF' };
const still = matchMedia('(prefers-reduced-motion: reduce)');
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const ease = (t) => 1 - (1 - clamp(t, 0, 1)) ** 3;
const mix = (a, b, k) => a + (b - a) * k;
const mat = (color, o = {}) => new MeshStandardMaterial({ color, roughness: 0.85, metalness: 0, ...o });
const shade = (m) => { m.castShadow = m.receiveShadow = true; return m; };
const flatways = (m) => { m.rotation.z = Math.PI / 2; return m; };

function lights(scene, size, at = [-0.7, 1.1, 1.3], map = 2048) {
  scene.add(new HemisphereLight('#DCE9F5', '#5A4632', 1.5));
  const sun = new DirectionalLight('#FFF1DC', 3.1);
  sun.position.set(size * at[0], size * at[1], size * at[2]);
  sun.castShadow = true;
  sun.shadow.mapSize.set(map, map);
  Object.assign(sun.shadow, { radius: 5, bias: -0.0006, normalBias: 0.02 * size / 9 });
  Object.assign(sun.shadow.camera, { left: -size, right: size, top: size, bottom: -size, near: size * 0.02, far: size * 5 });
  scene.add(sun);
  return sun;
}

// ---------------- Signing in: the loom ----------------
// data-from, data-to: how much of the cloth is there at the start and at the end, 0 to 1. data-yaw: the first angle.
const COLS = 49, ROWS = 56, S = 0.12;
function pattern() {
  const bands = [[10, 'green'], [1], [3, 'amber'], [1], [8, 'steel'], [1], [2, 'red'], [1], [13, 'blue'], [1], [3, 'amber'], [1], [8, 'blue2'], [1], [2, 'red'], [1]];
  const out = []; let y = 0, i = 0; const mid = (COLS - 1) / 2;
  while (y < ROWS) {
    const [n, name] = bands[i++ % bands.length];
    for (let k = 0; k < n && y < ROWS; k++, y++) for (let x = 0; x < COLS; x++) {
      const d = Math.abs(x - mid), m = k < n / 2 ? k : n - 1 - k; let c = C.ink, t;
      if (name === 'amber') c = (Math.floor(d / 2) + k) % 2 ? C.amber : C.honey;
      if (name === 'red') c = (d + k) % 4 < 2 ? C.deep : C.cream;
      if (name === 'blue2') { t = (d + m) % 8; c = t < 2 ? C.sky : t === 4 && m === 1 ? C.amber : C.blue; }
      if (name === 'steel') { t = Math.abs(d % 8 - 3.5) + Math.abs(k - 3.5); c = t <= 1 ? C.white : t <= 3 ? C.paleD : C.pale; }
      if (name === 'green') { t = Math.abs(d % 10 - 4.5) + Math.abs(k - 4.5); c = t <= 1 ? C.amber : t >= 3 && t <= 4 ? C.sky : t >= 8 ? C.pale : C.deep; }
      if (name === 'blue') { t = Math.abs(d % 14 - 6.5) + Math.abs(k - 6); c = t < 1 ? C.amber : t >= 2 && t < 3.4 ? C.cream : t >= 5 && t < 6.4 ? C.blueL : t >= 9 && t < 10.4 ? C.amber : C.blue; }
      out.push({ x, y, c, up: !name || [C.blue, C.deep, C.pale].includes(c) ? 0 : 0.035 });
    }
  }
  return out;
}
function loom(el) {
  const scene = new Scene(), cam = new PerspectiveCamera(30, 1, 0.1, 90), all = new Group(); scene.add(all);
  scene.background = new Color(C.ink); scene.fog = new Fog(C.ink, 17, 34); lights(scene, 9, undefined, el.clientWidth > 500 ? 2048 : 1024);
  const W = COLS * S, H = ROWS * S, y0 = -H / 2, wood = mat(C.copper, { roughness: 0.6 }), dark = mat(C.wood, { roughness: 0.6 }), o = new Object3D();
  const add = (g, m, x, y, z = 0) => { const b = shade(new Mesh(g, m)); b.position.set(x, y, z); all.add(b); return b; };
  const top = H / 2 + 1.2, low = y0 - 0.42, side = W / 2 + 0.5;
  for (const s of [-1, 1]) {
    add(new RoundedBoxGeometry(0.36, H + 3, 0.36, 2, 0.05), wood, s * side, 0.3);
    add(new RoundedBoxGeometry(0.44, 0.3, 2.6, 2, 0.05), wood, s * side, y0 - 1.1);
    add(new RoundedBoxGeometry(0.2, 2.2, 0.2, 2, 0.05), wood, s * side, y0 - 0.25, -0.7).rotation.x = 0.6;
    for (const y of [top, low]) flatways(add(new CylinderGeometry(0.34, 0.34, 0.14, 8), mat(C.amber, { roughness: 0.5 }), s * (W / 2 + 0.98), y));
  }
  flatways(add(new CylinderGeometry(0.24, 0.24, W + 1.9, 28), dark, 0, top)); flatways(add(new CylinderGeometry(0.3, 0.3, W + 1.9, 28), dark, 0, low));
  const warp = new InstancedMesh(new BoxGeometry(0.024, top - low, 0.024), mat('#D5E0EA'), COLS);
  for (let x = 0; x < COLS; x++) { o.position.set((x - (COLS - 1) / 2) * S, (top + low) / 2, x % 2 ? 0.02 : -0.02); o.updateMatrix(); warp.setMatrixAt(x, o.matrix); }
  warp.castShadow = true; all.add(warp);
  const st = pattern(), cloth = shade(new InstancedMesh(new RoundedBoxGeometry(S * 0.96, S * 0.96, 0.1, 1, 0.032), mat(C.white, { roughness: 0.95 }), st.length)), col = new Color();
  st.forEach((q, i) => cloth.setColorAt(i, col.set(q.c).multiplyScalar(0.94 + ((q.x * 7 + q.y * 13) % 10) / 80)));
  cloth.frustumCulled = false; all.add(cloth);
  // the comb
  const reed = new Group(); all.add(reed);
  for (const [y, m] of [[0.09, mat('#E9EFF4', { roughness: 0.4 })], [0.74, wood]]) { const b = new Mesh(new RoundedBoxGeometry(W + 0.5, 0.13, 0.3, 2, 0.04), m); b.position.y = y; b.castShadow = true; reed.add(b); }
  const teeth = new InstancedMesh(new BoxGeometry(0.03, 0.56, 0.12), mat('#AEC0D0', { roughness: 0.4 }), COLS + 1);
  for (let x = 0; x <= COLS; x++) { o.position.set((x - COLS / 2) * S, 0.42, 0); o.updateMatrix(); teeth.setMatrixAt(x, o.matrix); }
  teeth.castShadow = true; reed.add(teeth);
  // the shuttle and its thread
  const shape = new Shape(); shape.moveTo(-0.95, 0); shape.quadraticCurveTo(-0.4, 0.26, 0, 0.26); shape.quadraticCurveTo(0.4, 0.26, 0.95, 0); shape.quadraticCurveTo(0.4, -0.26, 0, -0.26); shape.quadraticCurveTo(-0.4, -0.26, -0.95, 0);
  const hole = new Path(); hole.absellipse(0, 0, 0.46, 0.13, 0, Math.PI * 2); shape.holes.push(hole);
  const hull = new Mesh(new ExtrudeGeometry(shape, { depth: 0.16, bevelEnabled: true, bevelSize: 0.03, bevelThickness: 0.03, bevelSegments: 2 }), mat(C.amber, { roughness: 0.45 })); hull.position.z = -0.08; hull.castShadow = true;
  const boat = new Group(); boat.add(hull, flatways(new Mesh(new CapsuleGeometry(0.1, 0.6, 4, 14), mat(C.white)))); all.add(boat);
  const yarn = new Mesh(new BoxGeometry(1, 0.05, 0.05), mat(C.white)); yarn.castShadow = true; all.add(yarn);
  // the floor, and a ball of yarn for each model
  const floor = new Mesh(new PlaneGeometry(90, 60), mat('#12304F', { roughness: 1 })); floor.rotation.x = -Math.PI / 2; floor.position.y = y0 - 1.25; floor.receiveShadow = true; scene.add(floor);
  const balls = [[C.blue, -2.5, 2.5, 0.72], [C.sky, -0.95, 3.1, 0.56], [C.pale, 2.9, 2.3, 0.6]].map(([c, x, z, R]) => {
    const g = new Group(), m = mat(c, { roughness: 0.95 }), core = new Mesh(new SphereGeometry(R * 0.97, 32, 20), m), loops = shade(new InstancedMesh(new TorusGeometry(R, R * 0.055, 7, 54), m, 54)), t = new Object3D();
    for (let i = 0; i < 54; i++) { const k = Math.floor(i / 9); t.rotation.set(k * 1.13 + (i % 9) * 0.085, k * 2.1 + (i % 9) * 0.05, k * 0.7); t.scale.setScalar(1 + (k % 3) * 0.012); t.updateMatrix(); loops.setMatrixAt(i, t.matrix); }
    core.castShadow = true; g.add(core, loops); g.position.set(x, y0 - 1.25 + R, z); all.add(g); return g;
  });
  const major = Array.from({ length: ROWS }, (_, y) => { const n = {}; for (const s of st) if (s.y === y) n[s.c] = (n[s.c] || 0) + 1; return Object.entries(n).sort((a, b) => b[1] - a[1])[0][0]; });
  const goal = () => Math.round(ROWS * clamp(+(el.dataset.to || 1), 0.1, 1)), first = Math.round(ROWS * +(el.dataset.from || el.dataset.to || 1));
  let pos = first, rest = pos >= goal() ? 1 : 0, yaw = +(el.dataset.yaw || -0.42), pitch = 0.06, drawn = -1;
  const m4 = new Matrix4(), q0 = new Quaternion(), p = new Vector3(), sc = new Vector3();
  function place() {
    const to = goal(), row = Math.floor(pos), f = pos - row, ltr = row % 2 === 0, done = pos >= to, head = (ltr ? Math.min(1, f / 0.86) : 1 - Math.min(1, f / 0.86)) * COLS;
    if (drawn !== pos) {
      st.forEach((s, i) => {
        const k = s.y < row ? 1 : s.y === row && !done ? clamp((ltr ? head - s.x : s.x - head) / 3, 0, 1) : 0;
        p.set((s.x - (COLS - 1) / 2) * S, y0 + (s.y + 0.5) * S, ((s.x + s.y) % 2 ? 0.016 : -0.016) + s.up + (1 - k) * 0.5); sc.setScalar(k ? 0.4 + 0.6 * ease(k) : 0.0001);
        cloth.setMatrixAt(i, m4.compose(p, q0, sc));
      });
      cloth.instanceMatrix.needsUpdate = true; drawn = pos;
    }
    const fell = y0 + Math.min(row, ROWS) * S, hx = (head / COLS - 0.5) * (W + 1.5), beat = f > 0.86 ? Math.sin((f - 0.86) / 0.14 * Math.PI) : 0;
    reed.position.y = done ? Math.min(top - 1.05, fell + 0.62 + (to === ROWS ? rest * 1.4 : 0)) : fell + 0.62 - beat * 0.5;
    const r = done ? ease(rest) : 0, end = (ltr ? -1 : 1) * (W / 2 + 0.75);
    boat.position.set(done ? mix(end, 1.4, r) : hx, done ? mix(fell, y0 - 1.1, r) : fell + 0.1, 0.42 + r * 2.9); boat.rotation.set(done ? mix(0.25, -1.5, r) : 0.25, 0, 0.35 * r);
    yarn.visible = !done;
    if (!done) { const e = (ltr ? -1 : 1) * W / 2; yarn.scale.x = Math.max(0.01, Math.abs(hx - e)); yarn.position.set((hx + e) / 2, fell + 0.08, 0.3); yarn.material.color.set(major[row] === C.ink ? '#5D7B97' : major[row]); }
    balls.forEach((b, i) => { b.rotation.z = -pos * 0.1 * (i % 2 ? 1 : -1); });
  }
  return {
    scene, cam,
    again() { pos = first; rest = pos >= goal() ? 1 : 0; },
    finish() { pos = goal(); rest = 1; },
    step(dt) {
      const to = goal();
      if (pos > to) { pos = to; rest = 1; } else if (pos < to) { rest = 0; pos = Math.min(to, pos + dt / 0.13); } else rest = Math.min(1, rest + dt / 1.1);
      return pos < to || rest < 1;
    },
    frame(w, h) {
      place(); cam.aspect = w / h;
      const far = Math.max(21.5, 17.6 / cam.aspect); scene.fog.near = far + 2; scene.fog.far = far + 22;
      cam.position.set(Math.sin(yaw) * Math.cos(pitch) * far, 1 + Math.sin(pitch) * far, Math.cos(yaw) * Math.cos(pitch) * far); cam.lookAt(0, -0.1, 0.3); cam.updateProjectionMatrix();
    },
    turn(dx, dy) { yaw = clamp(yaw - dx * 0.006, -1.25, 1.25); pitch = clamp(pitch + dy * 0.004, -0.02, 0.7); },
  };
}

// ---------------- Budgets: a spool ----------------
// data-left: the part of the money that is left, 0 to 1. data-c: the colour of the yarn.
function spool(el) {
  const scene = new Scene(), cam = new PerspectiveCamera(22, 1, 0.1, 60), g = new Group(), body = new Group(); scene.add(g); g.add(body); lights(scene, 4, undefined, 1024);
  const R = 1.18, FULL = R - 0.12, CORE = 0.26, L = 2.9, ROUNDS = 31, c = el.dataset.c, c2 = el.dataset.c2, rad = CORE + (FULL - CORE) * +el.dataset.left;
  const ink = mat('#1B324B', { roughness: 0.55 }), copper = mat(C.wood, { roughness: 0.6 }), amber = mat(C.amber, { roughness: 0.5 });
  const put = (r, l, m, x, y = 0, z = 0) => { const d = flatways(shade(new Mesh(new CylinderGeometry(r, r, l, 44), m))); d.position.set(x, y, z); body.add(d); return d; };
  for (const x of [-L / 2 - 0.1, L / 2 + 0.1]) { put(R, 0.2, ink, x); put(0.42, 0.26, copper, x); for (let i = 0; i < 6; i++) put(0.1, 0.24, amber, x, Math.cos(i * Math.PI / 3) * 0.8, Math.sin(i * Math.PI / 3) * 0.8); }
  put(0.13, L + 0.9, copper, 0);
  const yarn = shade(new InstancedMesh(new TorusGeometry(1, 0.062, 10, 60), mat(C.white, { roughness: 0.95 }), ROUNDS)), col = new Color(), o = new Object3D();
  for (let i = 0; i < ROUNDS; i++) yarn.setColorAt(i, c2 && i % 4 === 2 ? col.set(c2) : col.set(c).multiplyScalar(i % 2 ? 1 : 0.84));
  yarn.frustumCulled = false; body.add(yarn);
  const inner = put(1, L, mat(c), 0), tail = new Mesh(new BoxGeometry(0.01, 0.01, 0.01), mat(c, { roughness: 0.95 })); tail.castShadow = true; g.add(tail);
  const floor = new Mesh(new PlaneGeometry(20, 20), new ShadowMaterial({ opacity: 0.22 })); floor.rotation.x = -Math.PI / 2; floor.position.y = -R; floor.receiveShadow = true; scene.add(floor);
  let t = 0, spin = 0, v = 0, yaw = +(el.dataset.yaw || -0.5), was = 0;
  const k = () => ease(t / 2.4);
  return {
    scene, cam, clear: true, again() { t = 0; }, finish() { t = 9; v = 0; },
    step(dt) { const a = k(); t += dt; v *= 0.96; spin += v * dt + (1 - a) * 9 * dt; return a < 1 || Math.abs(v) > 0.05; },
    frame(w, h) {
      const now = mix(FULL, rad, k()); body.rotation.x = spin; g.rotation.y = yaw;
      for (let i = 0; i < ROUNDS; i++) { o.position.x = -L / 2 + (i + 0.5) * L / ROUNDS; o.rotation.y = Math.PI / 2; o.scale.set(now, now, 1); o.updateMatrix(); yarn.setMatrixAt(i, o.matrix); }
      yarn.instanceMatrix.needsUpdate = true; inner.scale.set(now * 0.99, 1, now * 0.99);
      if (Math.abs(now - was) > 0.01) {
        was = now; const e = L / 2 - 0.25, P = (x, y, z) => new Vector3(x, y, z); tail.geometry.dispose();
        tail.geometry = new TubeGeometry(new CatmullRomCurve3([P(e, 0, now + 0.02), P(e + 0.02, -R * 0.55, now + 0.06), P(e - 0.05, -R + 0.1, now + 0.2), P(e - 0.4, -R + 0.06, now + 0.5), P(e - 1, -R + 0.06, now + 0.38)]), 40, 0.055, 8);
      }
      cam.aspect = w / h; const far = Math.max(7.9, 11.2 / cam.aspect); cam.position.set(0, far * 0.22, far); cam.lookAt(0, -0.13, 0); cam.updateProjectionMatrix();
    },
    turn(dx, dy) { yaw += dx * 0.008; v = clamp(v + dy * 0.12 + dx * 0.03, -9, 9); },
  };
}

// ---------------- Overview: every thread goes through one gate ----------------
// data-gate: the same numbers as the flat picture: heights of the threads at both ends, and a colour for each group.
function gate(el) {
  const D = JSON.parse(el.dataset.gate), css = getComputedStyle(el), from = (n, d) => css.getPropertyValue(n).trim() || d;
  const scene = new Scene(), cam = new OrthographicCamera(-1, 1, 1, -1, 1, 4000), all = new Group(); scene.add(all);
  const sun = lights(scene, 700, [-0.25, 1, 0.9]); sun.shadow.normalBias = 0.6; sun.shadow.bias = -0.0004;
  const YAW = -0.52, PITCH = 0.16, H = D.h, left = D.left.flat(), right = D.right.flatMap((g) => g.y.map((y) => [y, g.c])), n = right.length, DEEP = 5, TALL = Math.ceil(n / DEEP);
  const at = (i) => [(TALL - 1) / 2 * 5.4 - Math.floor(i / DEEP) * 5.4, (i % DEEP - (DEEP - 1) / 2) * 13];
  const knife = new Plane(new Vector3(-1, 0, 0), 0), ends = { side: 2 }, made = [], ropes = []; let W = 0, run = 0, t = 0, yaw = YAW, pitch = PITCH, held = false, drag = false;
  const ring = new Group(); scene.add(ring); all.add(ring);
  const ink = mat(from('--ink', C.ink) === C.ink ? '#1B324B' : from('--ink', C.ink), { roughness: 0.5 }), h = TALL * 5.4 + 44, d = DEEP * 13 + 34;
  const bar = (w, hh, dd, y, z, m = ink) => { const b = shade(new Mesh(new RoundedBoxGeometry(w, hh, dd, 2, 2.5), m)); b.position.set(0, y, z); ring.add(b); };
  bar(20, h + 40, 20, 0, d / 2); bar(20, h + 40, 20, 0, -d / 2); bar(20, 20, d, h / 2 + 2, 0); bar(20, 20, d, -h / 2 - 2, 0);
  for (const y of [h / 2 + 24, -h / 2 - 24]) for (const z of [d / 2, -d / 2]) bar(28, 10, 28, y, z, mat(C.amber, { roughness: 0.5 }));
  const P = (x, y, z) => new Vector3(x, y, z), beads = new InstancedMesh(new CapsuleGeometry(2, 9, 4, 10), mat(C.white, { roughness: 0.3, emissive: '#FFFFFF', emissiveIntensity: 0.35 }), 64); beads.frustumCulled = false; all.add(beads);
  const lean = Math.sin(YAW) * Math.sin(PITCH), tall = Math.cos(PITCH), onto = (x, y) => (y + x * lean) / tall; // so the ends stay beside their labels
  function build(w) {
    W = w; for (const m of made.splice(0)) { all.remove(m); m.geometry.dispose(); } ropes.length = 0;
    const X = W / 2, gx = (D.gate - 0.5) * W, by = {}; const lift = onto(gx, 0); ring.position.set(gx, lift, 0);
    const keep = (c, curve) => (by[c] = by[c] || []).push(new TubeGeometry(curve, 30, 1.02, 5));
    right.forEach(([y, c], i) => {
      let [gy, gz] = at(i); gy += lift; const ya = onto(-X, H / 2 - left[i]), yb = onto(X, H / 2 - y), a = new CubicBezierCurve3(P(-X, ya, 0), P(mix(-X, gx, 0.5), ya + lean / tall * W * 0.2, 0), P(mix(-X, gx, 0.55), gy, gz), P(gx, gy, gz)), b = new CubicBezierCurve3(P(gx, gy, gz), P(mix(gx, X, 0.5), gy, gz), P(mix(gx, X, 0.45), yb - lean / tall * W * 0.2, 0), P(X, yb, 0));
      keep(D.sand + (i % 3 ? '' : '*'), a); keep(c + (i % 4 ? '' : '*'), b); if (i % 8 === 4) ropes.push([a, b]);
    });
    const low = at(n - 1)[0] + lift; keep(C.red, new CatmullRomCurve3([P(gx, low - 4, 20), P(gx + 26, low - 8, 34), P(gx + 46, low - 34, 44), P(gx + 44, low - 62, 46)]));
    const knot = new SphereGeometry(7, 20, 14); knot.translate(gx + 44, low - 66, 46);
    for (const [c, list] of Object.entries(by)) {
      const col = new Color(c === D.sand || c === D.sand + '*' ? from('--thread', D.sand) : c.replace('*', '')); if (c.endsWith('*')) col.lerp(new Color(C.white), 0.28);
      const m = shade(new Mesh(mergeGeometries(list), mat(col, { roughness: 0.9, ...ends }))); list.forEach((g) => g.dispose()); made.push(m); all.add(m);
    }
    const k = shade(new Mesh(knot, mat(C.red))); made.push(k); all.add(k);
  }
  const o = new Object3D(), up = P(0, 1, 0);
  return {
    scene, cam, clear: true, slow: true, again() { t = 0; }, finish() { t = 9; },
    hold(h) { held = h; if (h) t = 9; },
    step(dt) { t += dt; run += dt; if (!drag) { yaw = mix(yaw, YAW, Math.min(1, dt * 5)); pitch = mix(pitch, PITCH, Math.min(1, dt * 5)); } return !held || Math.abs(yaw - YAW) > 0.004 || t < 2.4; },
    frame(w, hh) {
      const wide = w / hh * H; if (Math.abs(wide / Math.cos(YAW) - W) > 1) build(wide / Math.cos(YAW));
      const e = clamp(t / 2.2, 0, 1); knife.constant = mix(-wide / 2, wide / 2 + 5, e); // the threads are pulled in from the left
      for (const m of made) m.material.clippingPlanes = e < 1 ? [knife] : null;
      let i = 0; beads.visible = e >= 1;
      for (const [r, pair] of ropes.entries()) for (const s of [0, 0.5]) {
        const u = (run * 0.14 + s + r * 0.37) % 1, c = u < D.gate ? pair[0] : pair[1], q = clamp(u < D.gate ? u / D.gate : (u - D.gate) / (1 - D.gate), 0.01, 0.99);
        if (i >= 64) break; c.getPoint(q, o.position); o.quaternion.setFromUnitVectors(up, c.getTangent(q)); const z = Math.min(1, u * 14, (1 - u) * 14); o.scale.setScalar(z + 0.001); o.updateMatrix(); beads.setMatrixAt(i++, o.matrix);
      }
      beads.count = i; beads.instanceMatrix.needsUpdate = true;
      Object.assign(cam, { left: -wide / 2, right: wide / 2, top: H / 2, bottom: -H / 2 });
      cam.position.set(Math.sin(yaw) * Math.cos(pitch) * 1500, Math.sin(pitch) * 1500, Math.cos(yaw) * Math.cos(pitch) * 1500); cam.lookAt(0, 0, 0); cam.updateProjectionMatrix();
    },
    turn(dx, dy) { drag = true; yaw = clamp(yaw - dx * 0.005, -1.2, 1.2); pitch = clamp(pitch + dy * 0.004, -0.5, 0.9); },
    drop() { drag = false; },
  };
}

// ---------------- Emergency stop: scissors and a cloth ----------------
// data-state: "whole" or "cut"
function cut(el) {
  const scene = new Scene(), cam = new PerspectiveCamera(9, 1, 1, 200); scene.background = new Color(C.ink);
  const sun = lights(scene, 9, [-0.35, 0.9, 1.3]); sun.shadow.radius = 6;
  const N = 150, R = 13, CUT = 105, c0 = (N - 1) / 2, cx = (CUT - c0) * S, y0 = -1.5, o = new Object3D();
  const wall = new Mesh(new PlaneGeometry(60, 20), mat('#14283E', { roughness: 1 })); wall.position.z = -1.5; wall.receiveShadow = true; scene.add(wall);
  const lines = new InstancedMesh(new BoxGeometry(0.022, 9, 0.022), mat('#4A6480'), N);
  for (let i = 0; i < N; i++) { o.position.set((i - c0) * S, 0, i % 2 ? -0.5 : -0.56); o.updateMatrix(); lines.setMatrixAt(i, o.matrix); } lines.castShadow = true; scene.add(lines);
  const st = [], BITS = 26; let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let y = 0; y < R; y++) { const jag = Math.floor(rnd() * 3); for (let x = 0; x < N; x++) { const d = Math.abs(x % 8 - 3.5) + Math.abs((y + 1) % 8 - 3.5); st.push({ x, y, c: d >= 2.5 && d <= 3.5 ? '#4A7AD2' : '#7AA5EC', s: x < CUT ? -1 : 1, red: Math.abs(x + 0.5 - CUT) < 1 + jag }); } }
  const g = new RoundedBoxGeometry(S * 0.96, S * 0.96, 0.1, 1, 0.032), cloth = shade(new InstancedMesh(g, mat(C.white, { roughness: 0.95 }), st.length)), bits = shade(new InstancedMesh(g, mat(C.white, { roughness: 0.95 }), BITS)), col = new Color();
  const paint = (k) => { st.forEach((q, i) => cloth.setColorAt(i, col.set(q.red && k > 0.02 ? C.red : q.c).multiplyScalar(0.94 + ((q.x * 7 + q.y * 13) % 10) / 80))); cloth.instanceColor.needsUpdate = true; }; paint(0);
  cloth.frustumCulled = bits.frustumCulled = false; scene.add(cloth, bits);
  const fly = Array.from({ length: BITS }, (_, i) => { bits.setColorAt(i, col.set([C.red, '#7AA5EC', '#4A7AD2'][i % 3])); return { x: cx + (rnd() - 0.5) * 0.5, y: y0 + rnd() * R * S, vx: (rnd() - 0.5) * 2.4, vy: 0.6 + rnd() * 1.8, vz: 0.6 + rnd() * 1.6, r: rnd() * 9, at: rnd() * 0.5 }; });
  // the scissors: two halves that turn on one screw
  const sc = new Group(), steel = mat('#F2F6F9', { roughness: 0.28, metalness: 0.25 }), amber = mat(C.amber, { roughness: 0.45 }), halves = [];
  for (const s of [-1, 1]) {
    const h = new Group(), b = new Shape(); b.moveTo(-0.16 * s, 0.25); b.lineTo(0.16 * s, 0.25); b.lineTo(0.21 * s, -0.3); b.quadraticCurveTo(0.19 * s, -1.4, -0.08 * s, -2.15); b.lineTo(-0.12 * s, -2.1); b.closePath();
    const blade = shade(new Mesh(new ExtrudeGeometry(b, { depth: 0.05, bevelEnabled: true, bevelSize: 0.012, bevelThickness: 0.012, bevelSegments: 2 }), steel)); blade.position.z = s * 0.045 - 0.025;
    const arm = shade(new Mesh(new TubeGeometry(new CatmullRomCurve3([new Vector3(0, 0.15, 0), new Vector3(-0.05 * s, 0.5, 0), new Vector3(-0.1 * s, 0.85, 0)]), 20, 0.1, 12), amber)), grip = shade(new Mesh(new TorusGeometry(0.36, 0.1, 14, 40), amber)); grip.position.set(-0.3 * s, 1.18, 0); grip.scale.set(0.9, 1.15, 1);
    arm.position.z = grip.position.z = s * 0.045; h.add(blade, arm, grip); sc.add(h); halves.push([h, s]);
  }
  const screw = shade(new Mesh(new CylinderGeometry(0.085, 0.085, 0.24, 24), mat(C.copper, { roughness: 0.4 }))); screw.rotation.x = Math.PI / 2; sc.add(screw); sc.scale.set(0.84, 0.8, 1.1); scene.add(sc);
  const want = () => (el.dataset.state === 'cut' ? 1 : 0); let t = want() * 9, k = want(), dir = want(), yaw = 0.09, pitch = 0.1, red = k > 0.02;
  if (red) paint(1);
  const m4 = new Matrix4(), q = new Quaternion(), e = new Euler(), p = new Vector3(), one = new Vector3(1, 1, 1);
  return {
    scene, cam, again() {}, finish() { dir = want(); k = dir; t = dir * 9; },
    changed() { dir = want(); if (dir) t = 0; },
    step(dt) { if (dir) t += dt; k = dir ? ease((t - 0.75) / 1.3) : Math.max(0, k - dt / 0.9); if (!dir && !k) t = 0; return dir ? t < 3 : k > 0; },
    frame(w, h) {
      if (red !== k > 0.02) { red = k > 0.02; paint(k); }
      const wave = (x) => 0.1 * Math.sin(x * 0.85 + 1), down = dir ? clamp(t / 0.8, 0, 1) : 0, up = dir ? ease((t - 1) / 1) : 0; // three quick snips on the way down
      st.forEach((a, i) => {
        const x = (a.x - c0) * S, d = Math.abs(x + S / 2 - cx), near = Math.exp(-d * 1.15) * k, slope = a.s * near * 1.5;
        p.set(x + a.s * k * (0.5 + near * 0.05), y0 + (a.y + 0.5) * S - near * (0.34 + (R - a.y) * 0.012), wave(x) + 0.05 + ((a.x + a.y) % 2 ? 0.016 : -0.016) + near * 1.1);
        cloth.setMatrixAt(i, m4.compose(p, q.setFromEuler(e.set(0, slope * 0.6, -a.s * near * 0.3)), one));
      });
      cloth.instanceMatrix.needsUpdate = true;
      bits.visible = dir === 1 && t > 0.5 && t < 3;
      if (bits.visible) { fly.forEach((f, i) => { const u = Math.max(0, t - 0.5 - f.at); p.set(f.x + f.vx * u, f.y + f.vy * u - 4.2 * u * u, 0.3 + f.vz * u); bits.setMatrixAt(i, m4.compose(p, q.setFromEuler(e.set(f.r * u, f.r * u * 0.7, 0)), one)); }); bits.instanceMatrix.needsUpdate = true; }
      const open = dir ? (t < 0.9 ? 0.34 * Math.abs(Math.cos(t / 0.8 * Math.PI * 2.5)) + 0.02 : mix(0.02, 0.34, up)) : 0.34;
      for (const [half, s] of halves) half.rotation.z = s * open;
      sc.position.set(cx - S / 2, 0.42 - down * 0.6 + up * 0.7, wave(cx) + 0.05); sc.rotation.set(0, -0.62, 0);
      const A = w / h, far = 23.5; cam.aspect = A; const tx = A < 2.6 ? cx : 0;
      cam.position.set(tx + Math.sin(yaw) * far, 0.05 + Math.sin(pitch) * far, Math.cos(yaw) * far); cam.lookAt(tx, 0.1, 0); cam.updateProjectionMatrix();
    },
    turn(dx, dy) { yaw = clamp(yaw - dx * 0.005, -0.8, 0.8); pitch = clamp(pitch + dy * 0.004, -0.15, 0.6); },
  };
}

// ---------------- One 3D view for the whole page ----------------
const SCENES = { loom, spool, gate, cut }, items = new Map();
let view = null, lost = 0, asked = false, last = 0, even = false, bye = 0, broken = false;
function open() {
  if (view) return view;
  view = new WebGLRenderer({ canvas: document.createElement('canvas'), antialias: true, alpha: true });
  view.shadowMap.enabled = true; view.localClippingEnabled = true; view.setScissorTest(true); view.size = [0, 0];
  view.domElement.addEventListener('webglcontextlost', () => { // too many 3D views are open: finish at once, then leave the still picture
    if (!view) return;
    view = null; fresh(); if (++lost > 2) broken = true; items.forEach((a) => { if (a.made) { a.made.finish(); a.made.hold?.(true); } });
  });
  return view;
}
const fresh = () => items.forEach((a) => a.made?.scene.traverse((n) => { if (n.shadow?.map) { n.shadow.map.dispose(); n.shadow.map = null; } }));
function close() { const v = view; if (!v) return; view = null; fresh(); v.dispose(); v.forceContextLoss(); }
function fail() { broken = true; document.documentElement.classList.remove('g3'); items.clear(); } // the flat drawings show again
function draw(a) {
  const { el, made } = a, w = el.clientWidth, h = el.clientHeight; if (!w || !h) return;
  const r = Math.min(devicePixelRatio || 1, 2), W = Math.round(w * r), H = Math.round(h * r), v = open();
  if (W > v.size[0] || H > v.size[1]) { v.size = [Math.max(W, v.size[0]), Math.max(H, v.size[1])]; v.setSize(...v.size, false); }
  if (el.width !== W || el.height !== H) { el.width = W; el.height = H; }
  made.frame(w, h); v.setViewport(0, 0, W, H); v.setScissor(0, 0, W, H); v.setClearColor(0, 0); v.clear(); v.render(made.scene, made.cam);
  const c = el.getContext('2d'); c.clearRect(0, 0, W, H); c.drawImage(v.domElement, 0, v.size[1] - H, W, H, 0, 0, W, H);
}
function wake() { if (!asked && !broken) { asked = true; requestAnimationFrame(tick); } }
function tick(ms) {
  asked = false; const dt = clamp(ms / 1000 - last, 0, 0.05); let busy = false; last = ms / 1000; even = !even;
  try {
    for (const a of items.values()) {
      if (!a.seen || document.hidden) continue;
      if (!a.made) { a.made = SCENES[a.el.dataset['3d']](a.el); if (still.matches || a.quiet) { a.made.finish(); a.made.hold?.(true); } a.go = a.dirty = true; }
      if (!a.go && !a.dirty) continue;
      if (still.matches) { a.made.finish(); a.go = false; } else a.go = a.made.step(dt);
      if (!a.made.slow || even || a.dirty || !a.go) draw(a);
      a.dirty = false; busy = busy || a.go;
    }
  } catch (e) { console.warn('3D is off:', e.message); fail(); return; }
  clearTimeout(bye); if (busy) wake(); else bye = setTimeout(close, 2500);
}
const poke = (a) => { a.dirty = a.go = true; wake(); };
const eye = new IntersectionObserver((l) => { for (const e of l) { const a = items.get(e.target); if (!a) continue; a.seen = e.isIntersecting; if (a.seen) { if (!a.made) a.dirty = true; wake(); } } }, { threshold: 0.05 });
const ruler = new ResizeObserver((l) => { for (const e of l) { const a = items.get(e.target); if (a?.made) { a.dirty = true; wake(); } } });
function add(el) {
  if (items.has(el) || !SCENES[el.dataset['3d']] || broken) return;
  const a = { el, quiet: !!el.closest('[inert]') }; items.set(el, a); eye.observe(el); ruler.observe(el);
  let on = null; // sideways on a phone, so the page still scrolls
  el.addEventListener('pointerdown', (e) => { on = [e.clientX, e.clientY]; try { el.setPointerCapture(e.pointerId); } catch {} });
  el.addEventListener('pointermove', (e) => { if (!on || !a.made) return; a.made.turn(e.clientX - on[0], e.pointerType === 'touch' ? 0 : e.clientY - on[1]); on = [e.clientX, e.clientY]; poke(a); });
  for (const n of ['pointerup', 'pointercancel']) el.addEventListener(n, () => { on = null; if (a.made?.drop) { a.made.drop(); poke(a); } });
}
function look() {
  for (const el of items.keys()) if (!el.isConnected) { eye.unobserve(el); ruler.unobserve(el); items.delete(el); }
  document.querySelectorAll('canvas[data-3d]').forEach(add);
}
try {
  if (!window.WebGL2RenderingContext) throw 0;
  document.documentElement.classList.add('g3'); // hides the flat drawings
  new MutationObserver((l) => {
    let found = false;
    for (const m of l) if (m.type === 'attributes') { const a = items.get(m.target); if (a?.made) { a.made.changed?.(); poke(a); } } else found = true;
    if (found) look();
  }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-state', 'data-to'] });
  look();
  document.addEventListener('visibilitychange', wake);
  still.addEventListener('change', () => items.forEach((a) => a.made && poke(a)));
  document.addEventListener('weave', (e) => items.forEach((a) => { if (!a.made || a.quiet) return; if (e.detail === 'again') { a.made.hold?.(false); a.made.again(); } else a.made.hold?.(e.detail === 'hold'); poke(a); }));
} catch (e) { broken = true; document.documentElement.classList.remove('g3'); }
