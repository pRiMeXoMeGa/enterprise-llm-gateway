// The 3D pictures of the LLM Gateway screens, version 7: the Sorter.
// A page marks a picture with <canvas data-3d="machine | tube | tracks">. This file finds it and draws into it.
// One 3D view does all pictures of a page and is given back when nothing moves, so many screens can be open at once.
import {
  WebGLRenderer, Scene, Group, Mesh, InstancedMesh, Color, Vector2, Vector3, Matrix4, PerspectiveCamera, DirectionalLight, PMREMGenerator, NeutralToneMapping, DoubleSide,
  MeshStandardMaterial, MeshPhysicalMaterial, MeshBasicMaterial, ShadowMaterial, BufferGeometry, Float32BufferAttribute,
  CylinderGeometry, SphereGeometry, TorusGeometry, PlaneGeometry, CircleGeometry, LatheGeometry, CatmullRomCurve3, LineCurve3,
} from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const C = { ink: '#17191C', mid: '#8B9098', pale: '#F4F5F6', orange: '#FF5510', white: '#E6E8EB' };
const still = matchMedia('(prefers-reduced-motion: reduce)'), V = (x, y, z) => new Vector3(x, y, z);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v)), mix = (a, b, k) => a + (b - a) * k, ease = (t) => 1 - (1 - clamp(t, 0, 1)) ** 3;
const dice = (seed) => () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const glossy = (color, o = {}) => new MeshPhysicalMaterial({ color, roughness: 0.22, clearcoat: 1, clearcoatRoughness: 0.12, ...o });
const clay = (o = {}) => new MeshStandardMaterial({ color: C.white, roughness: 0.46, ...o });
const glass = () => { // clear in the middle, bright at the edges
  const m = new MeshPhysicalMaterial({ color: '#FFFFFF', transparent: true, roughness: 0.04, clearcoat: 1, side: DoubleSide, depthWrite: false });
  m.onBeforeCompile = (s) => { s.fragmentShader = s.fragmentShader.replace('#include <opaque_fragment>', 'diffuseColor.a = mix(0.05, 0.62, pow(1.0 - abs(dot(normalize(normal), normalize(vViewPosition))), 2.4));\n#include <opaque_fragment>'); }; return m;
};
const both = (m) => { m.castShadow = m.receiveShadow = true; return m; };
const adder = (to) => (g, m, x = 0, y = 0, z = 0) => { const b = both(new Mesh(g, m)); b.position.set(x, y, z); to.add(b); return b; };
function light(scene, size, map) {
  const sun = new DirectionalLight('#FFFFFF', 1.9); sun.position.set(-size * 0.55, size * 1.25, size * 0.7); sun.castShadow = true; sun.shadow.mapSize.set(map, map); Object.assign(sun.shadow, { radius: 7, bias: -0.0005, normalBias: 0.03 });
  Object.assign(sun.shadow.camera, { left: -size, right: size, top: size, bottom: -size, near: 0.1, far: size * 4 }); scene.add(sun);
  const floor = new Mesh(new PlaneGeometry(200, 200), new ShadowMaterial({ opacity: 0.17 })); floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; scene.add(floor);
}
// balls packed in a round tube, from the bottom up: rings from the wall to the middle, turned a little in each layer
function pack(count, R, r) {
  const out = [];
  for (let y = 0; out.length < count; y++) for (let q = R - r, ring = 0; q > -r * 0.5 && out.length < count; q -= r * 2.02, ring++) {
    const one = q < r * 0.95, n = one ? 1 : Math.floor(Math.PI / Math.asin(Math.min(1, r / q)) + 0.02);
    for (let i = 0; i < n && out.length < count; i++) { const t = (i + y * 0.5 + ring * 0.3) * Math.PI * 2 / n; out.push(V(one ? 0 : Math.cos(t) * q, r + y * r * 1.74, one ? 0 : Math.sin(t) * q)); }
    if (one) break;
  }
  return out;
}
// a round gutter along a curve; the curve is the path of the middle of a ball
function gutter(curve, n, R) {
  const a0 = Math.PI * 0.98, a1 = Math.PI * 2.02, prof = [], K = 14, inn = R * 1.25, outr = R * 1.75, pos = [], idx = [], up0 = V(0, 1, 0);
  for (let i = 0; i <= K; i++) { const a = mix(a0, a1, i / K); prof.push([Math.cos(a) * inn, Math.sin(a) * inn]); } for (let i = K; i >= 0; i--) { const a = mix(a0, a1, i / K); prof.push([Math.cos(a) * outr, Math.sin(a) * outr]); }
  const m = prof.length;
  for (let i = 0; i <= n; i++) { const p = curve.getPointAt(i / n), t = curve.getTangentAt(i / n), side = t.clone().cross(up0).normalize(), up = side.clone().cross(t); for (const [x, y] of prof) pos.push(p.x + side.x * x + up.x * y, p.y + side.y * x + up.y * y, p.z + side.z * x + up.z * y); }
  for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) { const a = i * m + j, b = i * m + (j + 1) % m, c = a + m, d = b + m; idx.push(a, c, b, b, c, d); }
  for (const e of [0, n * m]) for (let j = 0; j < K; j++) { const a = e + j, b = e + j + 1, c = e + m - 1 - j, d = e + m - 2 - j; idx.push(a, b, c, b, d, c); } // the two ends
  const g = new BufferGeometry(); g.setAttribute('position', new Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals(); return both(new Mesh(g, new MeshStandardMaterial({ color: C.white, roughness: 0.42, side: DoubleSide })));
}
const lathe = (pts, m) => both(new Mesh(new LatheGeometry(pts.map(([x, y]) => new Vector2(x, y)), 72), m));

// ---------------- The machine ----------------
// data-state: "open" or "shut". data-only: show the calls of one model (0, 1 or 2). data-parts: 1 the spiral, 2 with the gate, 3 everything. data-labels: room for words on the left. data-near: close to the gate.
function machine(el) {
  const scene = new Scene(), cam = new PerspectiveCamera(26, 1, 1, 140); light(scene, 11, el.clientWidth > 820 ? 2048 : 1024);
  const gateG = new Group(), outG = new Group(); scene.add(gateG, outG); const add = adder(scene), addG = adder(gateG), addO = adder(outG), white = clay(), dark = glossy(C.ink, { roughness: 0.35 }), orange = glossy(C.orange, { roughness: 0.28 }), rnd = dice(11);
  const R = 0.2, HX = -3.9, HZ = -0.95, HR = 1.65, D = V(0.6, 3.9, HZ + HR), P = [], top = 7.5, low = 4.55;
  for (let i = 0; i <= 56; i++) { const u = i / 56, a = Math.PI / 2 + (1 - u) * 3.5 * Math.PI; P.push(V(HX + Math.cos(a) * HR, mix(top, low, u), HZ + Math.sin(a) * HR)); }
  for (const x of [-3, -2, -1, 0, 0.6]) P.push(V(x, mix(low, D.y, (x - HX) / (D.x - HX)), D.z));
  const inlet = new CatmullRomCurve3(P, false, 'centripetal'); inlet.arcLengthDivisions = 600; scene.add(gutter(inlet, 420, R)); const LIN = inlet.getLength(), GATE = LIN - 1.95;
  const bins = [{ x: 4.5, z: -3.3, c: C.ink, fill: 150 }, { x: 5.7, z: 0.7, c: C.mid, fill: 48 }, { x: 4.5, z: 4.7, c: C.pale, fill: 19 }], BH = 3.1, BR = 1.02;
  const outs = bins.map((b) => { const e = V(b.x, 3.72, b.z), dir = e.clone().sub(D).setY(0).normalize(), q = e.clone().addScaledVector(dir, -0.25), c = new CatmullRomCurve3([D.clone(), D.clone().addScaledVector(dir, 1.3).setY(3.86), D.clone().lerp(q, 0.68).setY(3.78), q]); outG.add(gutter(c, 50, R)); return c; });
  const DISH = V(0.4, 0, 5.1), drop = new CatmullRomCurve3([D.clone(), V(0.56, 3.72, 1.9), V(0.5, 3.05, 2.9), V(0.44, 1.95, 3.75), V(0.42, 1.3, 4.35)]); outG.add(gutter(drop, 60, R)); outs.push(drop);
  // posts and funnel
  add(new CylinderGeometry(0.34, 0.34, 8.1, 40), white, HX, 4.05, HZ); add(new SphereGeometry(0.34, 32, 16), white, HX, 8.1, HZ); add(new CylinderGeometry(1.5, 1.6, 0.22, 64), white, HX, 0.11, HZ); add(new CylinderGeometry(0.09, 0.09, 4.1, 16), white, -1.9, 2.05, D.z);
  for (let i = 0; i < 6; i++) { const u = 0.08 + i * 0.165, p = P[Math.round(u * 56)], arm = add(new CylinderGeometry(0.07, 0.07, HR - 0.25, 12), white, (p.x + HX) / 2, p.y - 0.36, (p.z + HZ) / 2); arm.lookAt(HX, p.y - 0.36, HZ); arm.rotateX(Math.PI / 2); }
  const cup = lathe([[0.3, 0], [0.34, 0.22], [0.95, 0.85], [1.02, 1.0], [0.96, 1.0], [0.88, 0.87], [0.26, 0.24], [0.24, 0]], new MeshStandardMaterial({ color: C.white, roughness: 0.42, side: DoubleSide })); cup.position.set(P[0].x, P[0].y + 0.12, P[0].z); scene.add(cup);
  // the gate
  addG(new CylinderGeometry(0.52, 0.52, 3, 48), white, D.x, 1.5, D.z); addG(new CylinderGeometry(1.5, 1.6, 0.22, 64), white, D.x, 0.11, D.z);
  const sh = [[0, -0.75]], rr = 0.32, GR = 1.32, GH = 1.5; for (let i = 0; i <= 8; i++) { const a = -Math.PI / 2 + i / 16 * Math.PI; sh.push([GR - rr + Math.cos(a) * rr, -GH / 2 + rr + Math.sin(a) * rr]); } for (let i = 0; i <= 8; i++) { const a = i / 16 * Math.PI; sh.push([GR - rr + Math.cos(a) * rr, GH / 2 - rr + Math.sin(a) * rr]); } sh.push([0, GH / 2]);
  const drum = lathe(sh, orange); drum.position.set(D.x, D.y + 0.05, D.z); gateG.add(drum);
  const dial = new Group(); dial.position.set(D.x, D.y + 0.05 + GH / 2, D.z); gateG.add(dial); const addD = adder(dial); addD(new CylinderGeometry(0.74, 0.78, 0.16, 64), dark, 0, 0.08, 0); addD(new RoundedBoxGeometry(0.62, 0.1, 0.16, 3, 0.05), clay(), 0.34, 0.2, 0);
  const port = (dir) => { const t = both(new Mesh(new TorusGeometry(0.44, 0.09, 16, 48), dark)); t.position.copy(D).addScaledVector(dir, GR - 0.06).setY(D.y); t.lookAt(t.position.clone().add(dir)); const h = new Mesh(new CircleGeometry(0.43, 40), new MeshBasicMaterial({ color: '#0B0C0E' })); h.position.copy(t.position).addScaledVector(dir, 0.015); h.quaternion.copy(t.quaternion); gateG.add(t, h); };
  port(V(-1, 0, 0)); for (const c of outs) port(c.getPointAt(0.3).sub(D).setY(0).normalize());
  const bar = addG(new RoundedBoxGeometry(0.16, 1.15, 0.86, 3, 0.07), orange); for (const s of [-1, 1]) addG(new CylinderGeometry(0.07, 0.07, 1.9, 16), dark, D.x - 1.72, 4.7, D.z + s * 0.52); addG(new CylinderGeometry(0.07, 0.07, 1.04, 16), dark, D.x - 1.72, 5.65, D.z).rotation.x = Math.PI / 2;
  // glass tubes and the dish
  const ballG = new SphereGeometry(R, 28, 18), m4 = new Matrix4(), col = new Color();
  for (const b of bins) {
    addO(new CylinderGeometry(BR + 0.16, BR + 0.2, 0.26, 64), white, b.x, 0.13, b.z); const g = new Mesh(new CylinderGeometry(BR, BR, BH, 64, 1, true), glass()); g.position.set(b.x, BH / 2 + 0.26, b.z); g.renderOrder = 2; outG.add(g); addO(new TorusGeometry(BR, 0.06, 14, 72), white, b.x, BH + 0.26, b.z).rotation.x = Math.PI / 2;
    const L = pack(b.fill, BR - 0.02, R), im = both(new InstancedMesh(ballG, glossy(b.c, { roughness: 0.14 }), L.length)); L.forEach((p, i) => im.setMatrixAt(i, m4.makeTranslation(b.x + p.x, 0.26 + p.y, b.z + p.z))); outG.add(im); b.top = 0.26 + Math.max(...L.map((p) => p.y)) + R * 0.6;
  }
  const dish = lathe([[0, 0], [1.05, 0], [1.3, 0.34], [1.22, 0.38], [0.98, 0.1], [0, 0.1]], new MeshStandardMaterial({ color: C.white, roughness: 0.42, side: DoubleSide })); dish.position.set(DISH.x, 0, DISH.z); outG.add(dish);
  const caught = both(new InstancedMesh(ballG, glossy(C.orange, { roughness: 0.14 }), 17)); let k = 0; for (const [rad, n, y] of [[0, 1, 0.3], [0.44, 6, 0.3], [0.86, 10, 0.36]]) for (let i = 0; i < n; i++) { const a = i / n * 6.283 + rad; caught.setMatrixAt(k++, m4.makeTranslation(DISH.x + Math.cos(a) * rad, y, DISH.z + Math.sin(a) * rad)); } outG.add(caught);
  // the rolling balls
  const MAX = 90, roll = both(new InstancedMesh(ballG, glossy('#FFFFFF', { roughness: 0.14 }), MAX)); roll.frustumCulled = false; roll.setColorAt(0, col); scene.add(roll);
  const parts = () => +(el.dataset.parts || 3) || 3, shutNow = () => el.dataset.state === 'shut' || parts() < 3, lens = outs.map((c) => c.getLength()), p = V(0, 0, 0), colours = [C.ink, C.mid, C.pale, C.orange];
  let list = [], next = 0, down = shutNow() ? 1 : 0, aim = 0, count = 0, yaw = +(el.dataset.yaw || -0.42), pitch = 0.4, drift = 0, touched = false, inG = parts() > 1 ? 1 : 0, inO = parts() > 2 ? 1 : 0;
  const pick = () => { if (el.dataset.only) return +el.dataset.only; if (++count % 13 === 6) return 3; const r = rnd(); return r < 0.66 ? 0 : r < 0.9 ? 1 : 2; };
  function step(dt) {
    const shut = shutNow(); down = clamp(down + (shut ? dt : -dt) * 4, 0, 1); drift += dt; inG = clamp(inG + (parts() > 1 ? dt : -dt) * 1.1, 0, 1); inO = clamp(inO + (parts() > 2 ? dt : -dt) * 0.9, 0, 1);
    const last = list.reduce((m, b) => (b.in ? Math.min(m, b.s) : m), 99); if (last > next && list.length < MAX) { list.push({ in: true, s: 0, v: 1.2, to: pick() }); next = 0.55 + rnd() * 1.15; }
    let ahead = Infinity;
    for (const b of list.filter((b) => b.in).sort((a, c) => c.s - a.s)) {
      let lim = ahead - R * 2.04; if ((shut || inO < 1) && b.s <= GATE + 0.02) lim = Math.min(lim, GATE); b.v = Math.min(3.1, b.v + dt * 2.4); const s = Math.min(b.s + b.v * dt, Math.max(b.s, lim)); b.v = Math.min(b.v, (s - b.s) / dt + 0.35); b.s = s; ahead = s;
      if (b.s > LIN - 0.5) { b.in = false; b.s = 0.3; b.v = 2.2; aim = b.to; }
    }
    for (const b of list) if (!b.in) {
      if (!b.air) { b.v = Math.min(b.to === 3 ? 5 : 3, b.v + dt * (b.to === 3 ? 4 : 1.4)); b.s += b.v * dt; if (b.s >= lens[b.to]) { b.air = outs[b.to].getPointAt(1); b.vel = outs[b.to].getTangentAt(1).multiplyScalar(b.v * 0.5); } }
      else { b.vel.y -= 11 * dt; b.air.addScaledVector(b.vel, dt); const fl = b.to === 3 ? 0.66 : bins[b.to].top; if (b.air.y < fl) { b.air.y = fl; if (Math.abs(b.vel.y) < 1.2) b.gone = (b.gone || 0) + dt * 4; b.vel.set(b.vel.x * 0.3, Math.abs(b.vel.y) * 0.32, b.vel.z * 0.3); if (Math.abs(b.vel.y) < 0.5) b.gone = (b.gone || 0) + dt * 5; } }
    }
    list = list.filter((b) => !(b.gone > 1));
    const d = outs[aim].getPointAt(0.3).sub(D), want = -Math.atan2(d.z, d.x); dial.rotation.y += Math.atan2(Math.sin(want - dial.rotation.y), Math.cos(want - dial.rotation.y)) * Math.min(1, dt * 9); return true;
  }
  const jump = (n) => { for (let i = 0; i < n; i++) step(1 / 50); };
  const tags = [...el.parentElement.querySelectorAll('.tag')], spots = [...bins.slice(0, 2).map((b) => V(b.x, BH + 0.3, b.z)), V(bins[2].x, 0, bins[2].z + 1.3), V(DISH.x - 1.35, 0, DISH.z)];
  jump(el.dataset.state === 'shut' ? 900 : parts() < 3 ? 420 : 700);
  return {
    scene, cam, step, again() { list = []; next = 0; }, finish() { jump(300); }, changed() { if (still.matches) jump(300); },
    frame(w, h) {
      list.forEach((b, i) => { if (b.in) inlet.getPointAt(clamp(b.s / LIN, 0, 1), p); else if (b.air) p.copy(b.air); else outs[b.to].getPointAt(clamp(b.s / lens[b.to], 0, 1), p); const s = 1 - clamp(b.gone || 0, 0, 1); roll.setMatrixAt(i, m4.makeScale(s, s, s).setPosition(p)); roll.setColorAt(i, col.set(colours[b.to])); });
      roll.count = list.length; roll.instanceMatrix.needsUpdate = true; roll.instanceColor.needsUpdate = true; bar.position.set(D.x - 1.72, mix(5.35, 4.5, 1 - (1 - down) ** 3), D.z);
      gateG.visible = inG > 0; gateG.position.y = (1 - ease(inG)) * 11; outG.visible = inO > 0; outG.position.y = (1 - ease(inO)) * 11;
      const a = w / h, words = el.dataset.labels && w > 820, near = el.dataset.near && a > 1.6, far = near ? 20 : Math.max(words ? 28.5 : 27.5, (words ? 48 : 32.5) / a), sway = touched || still.matches ? 0 : Math.sin(drift * 0.22) * 0.06, y = yaw + sway - (w < 700 ? 0.22 : 0), tx = near ? 0.3 : 0.9, ty = near ? 4.1 : 3.1; cam.aspect = a;
      cam.position.set(tx + Math.sin(y) * Math.cos(pitch) * far, ty + Math.sin(pitch) * far, 0.6 + Math.cos(y) * Math.cos(pitch) * far); cam.lookAt(tx, ty, 0.6); if (words) cam.setViewOffset(w, h, -w * 0.15, 0, w, h); else cam.clearViewOffset(); cam.updateProjectionMatrix(); cam.updateMatrixWorld();
      tags.forEach((t, i) => { const tw = t.offsetWidth, th = t.offsetHeight; if (!tw) return; p.copy(spots[i]).project(cam); const x = (p.x + 1) / 2 * w - (i === 3 ? tw + 12 : tw / 2), q = (1 - p.y) / 2 * h + [-th - 22, -th - 22, 6, -th / 2][i]; t.style.transform = `translate(${clamp(x, 6, w - tw - 24).toFixed(1)}px,${clamp(q, 0, h - th - 4).toFixed(1)}px)`; });
    },
    turn(dx, dy) { touched = true; yaw = clamp(yaw - dx * 0.006, -1.4, 0.9); pitch = clamp(pitch + dy * 0.004, 0.12, 1.1); },
  };
}

// ---------------- A tube of balls ----------------
// data-all: how many balls fit. data-left: how many are in it. data-low: nearly empty. data-c: the colour of the balls. data-fit: fill the picture.
function tube(el, n) {
  const scene = new Scene(), cam = new PerspectiveCamera(22, 1, 1, 90); light(scene, 6, 1024);
  const all = +el.dataset.all, left = +el.dataset.left, low = !!el.dataset.low, R = 0.35, TR = all > 60 ? 1.75 : 1.1, full = pack(all, TR - 0.02, R), h = full.at(-1).y + R + 0.12, g = new Group(), add = adder(g); scene.add(g);
  const dark = el.dataset.bg === '#17191C', base = low ? glossy(C.orange, { roughness: 0.28 }) : clay(), tint = low ? C.orange : ({ '#17191C': C.ink, '#8B9098': C.mid, '#C9CDD3': C.pale }[el.dataset.c] || (dark ? '#FFFFFF' : C.ink));
  add(new CylinderGeometry(TR + 0.22, TR + 0.28, 0.28, 64), base, 0, 0.14, 0); const gl = new Mesh(new CylinderGeometry(TR, TR, h, 64, 1, true), glass()); gl.position.y = h / 2 + 0.28; gl.renderOrder = 2; g.add(gl); const rim = add(new TorusGeometry(TR, 0.06, 14, 72), clay(), 0, h + 0.28, 0); rim.rotation.x = Math.PI / 2; rim.castShadow = false;
  const many = Math.ceil(left - 0.001), part = (left - 0.001) % 1 || 1, im = both(new InstancedMesh(new SphereGeometry(R, 32, 20), glossy(tint, { roughness: 0.14 }), Math.max(1, many))), m4 = new Matrix4(), gap = Math.min(0.09, 2.4 / many); im.frustumCulled = false; g.add(im);
  let t = -(n % 6) * 0.2, spin = 0.4, v = 0;
  return {
    scene, cam, again() { t = -(n % 6) * 0.2; }, finish() { t = 99; v = 0; },
    step(dt) { t += dt; v *= 0.965; spin += v * dt; return t < many * gap + 1.6 || Math.abs(v) > 0.03; },
    frame(w, h2) {
      g.rotation.y = spin; for (let i = 0; i < many; i++) { const u = clamp((t - i * gap) / 0.55, 0, 2.2), q = full[i], s = i === many - 1 ? Math.cbrt(part) : 1; let y = 6 * (1 - u * u); if (u >= 1) { const k = (u - 1) / 0.9; y = k < 1 ? 1.4 * k * (1 - k) : 0; } m4.makeScale(s, s, s).setPosition(q.x, 0.28 + q.y - R * (1 - s) + Math.max(0, y), q.z); im.setMatrixAt(i, m4); }
      im.count = t < 0 ? 0 : Math.min(many, Math.floor(Math.max(0, t) / gap) + 1); im.instanceMatrix.needsUpdate = true;
      const a = w / h2, fit = el.dataset.fit, mid = fit ? h / 2 + 0.2 : 2.7, far = fit ? Math.max((h + 2.1) / 0.389, 4.2 / 0.389 / a) : Math.max(17.4, (TR + 0.35) * 2 / 0.389 / a * 1.04); cam.aspect = a; cam.position.set(0, mid + far * 0.2, far); cam.lookAt(0, mid, 0); cam.updateProjectionMatrix();
    },
    turn(dx) { v = clamp(v + dx * 0.05, -7, 7); },
  };
}

// ---------------- Fallback: the second track ----------------
function tracks(el) {
  const scene = new Scene(), cam = new PerspectiveCamera(24, 1, 1, 140); light(scene, 13, el.clientWidth > 820 ? 2048 : 1024); const add = adder(scene), white = clay(), dark = glossy(C.ink, { roughness: 0.35 }), orange = glossy(C.orange, { roughness: 0.28 }), R = 0.34;
  const A = new LineCurve3(V(-13, 4.3, 0), V(-1.5, 3.75, 0)), A2 = new LineCurve3(V(2.3, 3.6, 0), V(13, 3.1, 0)), B = new LineCurve3(V(-4.6, 1.75, 0), V(13, 0.95, 0)); for (const c of [A, A2, B]) scene.add(gutter(c, 40, R));
  const post = (x, y) => { add(new CylinderGeometry(0.13, 0.13, y, 20), white, x, y / 2, 0); add(new CylinderGeometry(0.55, 0.6, 0.14, 40), white, x, 0.07, 0); };
  for (const x of [-11.5, -8, -5.400]) post(x, mix(4.3, 3.75, (x + 13) / 11.5) - 0.55); for (const x of [-3.8, 0.5, 4.5, 8.5, 12]) post(x, mix(1.75, 0.95, (x + 4.6) / 17.6) - 0.5);
  for (const x of [3.400, 7, 11]) { const y = mix(3.6, 3.1, (x - 2.3) / 10.7) - 0.5; add(new CylinderGeometry(0.13, 0.13, y, 20), white, x, y / 2, -1); add(new CylinderGeometry(0.13, 0.13, 1.1, 20), white, x, y, -0.5).rotation.x = Math.PI / 2; add(new CylinderGeometry(0.55, 0.6, 0.14, 40), white, x, 0.07, -1); }
  add(new RoundedBoxGeometry(0.2, 1.3, 1.5, 3, 0.08), orange, 2.45, 4.15, 0); // the closed end of the broken track
  const MAX = 40, roll = both(new InstancedMesh(new SphereGeometry(R, 32, 20), glossy('#FFFFFF', { roughness: 0.14 }), MAX)), col = new Color(), m4 = new Matrix4(), p = V(0, 0, 0); roll.frustumCulled = false; roll.setColorAt(0, col); scene.add(roll);
  const la = A.getLength(), lb = B.getLength(); let list = [], wait = 0, n = 0, yaw = -0.3, pitch = 0.3, rnd = dice(5);
  function step(dt) {
    wait -= dt; if (wait <= 0) { list.push({ on: A, s: 0, v: 3.6, miss: ++n % 9 === 5 }); wait = 0.75 + rnd() * 0.6; }
    for (const b of list) {
      if (b.on) { b.v = Math.min(4.4, b.v + dt * 0.8); b.s += b.v * dt; if (b.on === A && b.s > la) { b.pos = A.getPointAt(1); b.vel = V(b.v * 0.78, 0, b.miss ? 1.7 : 0); b.on = null; } else if (b.on === B && b.s > lb) b.gone = 2; }
      else if (b.pos) { b.vel.y -= 11 * dt; b.pos.addScaledVector(b.vel, dt); const y = b.miss ? R : mix(1.75, 0.95, (b.pos.x + 4.6) / 17.6); if (b.pos.y < y && b.vel.y < 0) { b.pos.y = y; if (b.miss) { b.vel.set(b.vel.x * 0.72, -b.vel.y * 0.42, b.vel.z * 0.7); b.rest = (b.rest || 0) + 1; if (b.rest > 3) b.gone = (b.gone || 0) + dt * 1.2; } else if (-b.vel.y > 1.4) b.vel.y *= -0.3; else { b.on = B; b.s = (b.pos.x + 4.6) / 17.6 * lb; b.v = b.vel.x; } } }
    }
    list = list.filter((b) => !(b.gone > 1)); return true;
  }
  for (let i = 0; i < 560; i++) step(1 / 50);
  const tags = [...el.parentElement.querySelectorAll('.tag')], spots = [V(-7.5, 5.1, 0), V(8.5, 0.2, 1.4)];
  return {
    scene, cam, step, again() { list = []; wait = 0; }, finish() {},
    frame(w, h) {
      list.forEach((b, i) => { if (b.on) b.on.getPointAt(clamp(b.s / (b.on === A ? la : lb), 0, 1), p); else p.copy(b.pos); const s = 1 - clamp(b.gone || 0, 0, 1); roll.setMatrixAt(i, m4.makeScale(s, s, s).setPosition(p)); roll.setColorAt(i, col.set(b.miss && !b.on && b.pos.x > -0.6 ? C.orange : C.ink)); }); roll.count = list.length; roll.instanceMatrix.needsUpdate = true; roll.instanceColor.needsUpdate = true;
      const a = w / h, far = Math.max(17.5, 25 / a); cam.aspect = a; cam.position.set(0.6 + Math.sin(yaw) * Math.cos(pitch) * far, 2.3 + Math.sin(pitch) * far, Math.cos(yaw) * Math.cos(pitch) * far); cam.lookAt(0.6, 2.3, 0); cam.updateProjectionMatrix(); cam.updateMatrixWorld();
      tags.forEach((t, i) => { const tw = t.offsetWidth; if (!tw) return; p.copy(spots[i]).project(cam); t.style.transform = `translate(${clamp((p.x + 1) / 2 * w - tw / 2, 6, w - tw - 40).toFixed(1)}px,${clamp((1 - p.y) / 2 * h - t.offsetHeight / 2, 0, h - 44).toFixed(1)}px)`; });
    },
    turn(dx, dy) { yaw = clamp(yaw - dx * 0.005, -0.9, 0.9); pitch = clamp(pitch + dy * 0.004, 0.08, 0.9); },
  };
}

// ---------------- One 3D view for the whole page ----------------
const SCENES = { machine, tube, tracks }, items = new Map();
let view = null, env = null, lost = 0, asked = false, last = 0, bye = 0, broken = false, held = false, born = 0;
function open() {
  if (view) return view;
  view = new WebGLRenderer({ canvas: document.createElement('canvas'), antialias: true, alpha: true });
  view.shadowMap.enabled = true; view.setScissorTest(true); view.toneMapping = NeutralToneMapping; view.size = [0, 0]; env = new PMREMGenerator(view).fromScene(new RoomEnvironment(), 0.04).texture;
  view.domElement.addEventListener('webglcontextlost', () => { // too many 3D views are open: finish at once, then leave the still picture
    if (!view) return; view = null; fresh(); if (++lost > 2) broken = true; items.forEach((a) => { a.rest = true; });
  });
  return view;
}
const fresh = () => items.forEach((a) => a.made?.scene.traverse((n) => { if (n.shadow?.map) { n.shadow.map.dispose(); n.shadow.map = null; } }));
function close() { const v = view; if (!v) return; view = null; fresh(); v.dispose(); v.forceContextLoss(); }
function fail() { broken = true; document.documentElement.classList.remove('g3'); items.clear(); } // the flat drawings show again
function ground(a) { const b = a.el.dataset.bg || '#E4E6E9', v = { '#E4E6E9': '--ground', '#17191C': '--deep' }[b]; return (v && getComputedStyle(a.el).getPropertyValue(v).trim()) || b; }
function draw(a) {
  const { el, made } = a, w = el.clientWidth, h = el.clientHeight; if (!w || !h) return;
  const r = Math.min(devicePixelRatio || 1, 2), W = Math.round(w * r), H = Math.round(h * r), v = open();
  if (W > v.size[0] || H > v.size[1]) { v.size = [Math.max(W, v.size[0]), Math.max(H, v.size[1])]; v.setSize(...v.size, false); }
  if (el.width !== W || el.height !== H) { el.width = W; el.height = H; }
  made.scene.environment = env; made.scene.environmentIntensity = 0.5; made.frame(w, h); v.setViewport(0, 0, W, H); v.setScissor(0, 0, W, H); v.setClearColor(ground(a), 1); v.clear(); v.render(made.scene, made.cam);
  el.getContext('2d').drawImage(v.domElement, 0, v.size[1] - H, W, H, 0, 0, W, H);
}
function wake() { if (!asked && !broken) { asked = true; requestAnimationFrame(tick); } }
function tick(ms) {
  asked = false; const dt = clamp(ms / 1000 - last, 0.001, 0.034); let busy = false; last = ms / 1000;
  try {
    for (const a of items.values()) {
      if (!a.seen || document.hidden) continue;
      if (!a.made) { a.made = SCENES[a.el.dataset['3d']](a.el, born++); a.time = 0; if (still.matches || a.rest) a.made.finish(); a.go = a.dirty = true; }
      if (!a.go && !a.dirty) continue;
      const stop = still.matches || a.rest || (held && a.el.dataset['3d'] !== 'tube') || a.time > +(a.el.dataset.run || 1e9);
      if (stop) a.go = false; else { a.time += dt; a.go = a.made.step(dt); }
      if (a.go || a.dirty) draw(a); a.dirty = false; busy = busy || a.go;
    }
  } catch (e) { console.warn('3D is off:', e.message); fail(); return; }
  clearTimeout(bye); if (busy) wake(); else bye = setTimeout(close, 2500);
}
const poke = (a) => { a.dirty = a.go = true; wake(); };
const eye = new IntersectionObserver((l) => { for (const e of l) { const a = items.get(e.target); if (!a) continue; a.seen = e.isIntersecting; if (a.seen) { if (!a.made) a.dirty = true; wake(); } } }, { threshold: 0.05 });
const ruler = new ResizeObserver((l) => { for (const e of l) { const a = items.get(e.target); if (a?.made) { a.dirty = true; wake(); } } });
function add(el) {
  if (items.has(el) || !SCENES[el.dataset['3d']] || broken) return;
  const a = { el, rest: !!el.closest('[inert]') || !!el.dataset.still }; items.set(el, a); eye.observe(el); ruler.observe(el);
  let on = null; // sideways on a phone, so the page still scrolls
  el.addEventListener('pointerdown', (e) => { on = [e.clientX, e.clientY]; try { el.setPointerCapture(e.pointerId); } catch {} });
  el.addEventListener('pointermove', (e) => { if (!on || !a.made) return; if (el.dataset['3d'] === 'tube' && !still.matches) a.rest = false; a.made.turn(e.clientX - on[0], e.pointerType === 'touch' ? 0 : e.clientY - on[1]); a.time = 0; on = [e.clientX, e.clientY]; poke(a); });
  for (const n of ['pointerup', 'pointercancel']) el.addEventListener(n, () => { on = null; });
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
    for (const m of l) if (m.type === 'attributes') { const a = items.get(m.target); if (a?.made) { a.time = 0; a.made.changed?.(); poke(a); } } else found = true;
    if (found) look();
  }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-state', 'data-parts'] });
  look();
  document.addEventListener('visibilitychange', wake);
  still.addEventListener('change', () => items.forEach((a) => a.made && poke(a)));
  document.addEventListener('sorter', (e) => { held = e.detail === 'hold'; items.forEach((a) => { if (!a.made || a.rest) return; a.time = 0; if (e.detail === 'again') a.made.again(); poke(a); }); });
} catch (e) { broken = true; document.documentElement.classList.remove('g3'); }
