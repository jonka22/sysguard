'use strict';
// Сцена с VRM-моделью. Python вызывает stage.load(), stage.set(), stage.look() и stage.say(),
// а о загрузке узнаёт из заголовка страницы: ready или failed.

const renderer = new KIT.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' });
document.body.appendChild(renderer.domElement);
const scene = new KIT.Scene();
const camera = new KIT.PerspectiveCamera(18, 1, 0.1, 20);
const sun = new KIT.DirectionalLight(0xffffff, 2);
sun.position.set(-0.6, 1.2, 1.6);
const ambient = new KIT.AmbientLight(0xffffff, 0.55);
scene.add(sun, ambient);
const eyes = new KIT.Object3D();       // точка, на которую смотрит модель
scene.add(eyes);

const rand = (a, b) => a + Math.random() * (b - a);
const pick = list => list[Math.floor(Math.random() * list.length)];

class Spring {   // догоняет цель без рывков
  constructor(rate, damp = 1) { this.k = (2 * Math.PI * rate) ** 2; this.d = 4 * Math.PI * rate * damp; this.x = this.v = 0; }
  step(goal, dt) { this.v += ((goal - this.x) * this.k - this.v * this.d) * dt; this.x += this.v * dt; return this.x; }
}

// Повороты костей в радианах от T-позы: модель смотрит на нас, x вперёд-вниз, y вбок, z наклон.
const REST = {
  leftUpperArm: [0.05, 0, -1.27], rightUpperArm: [0.05, 0, 1.27],
  leftLowerArm: [0, -0.25, 0], rightLowerArm: [0, 0.25, 0],
};
const POSES = {
  calm: {},
  sleep: { neck: [0.22, 0, 0.06], head: [0.26, 0, 0.12], spine: [0.06, 0, 0] },
  tired: { neck: [0.16, 0, 0], head: [0.12, 0, 0.08], spine: [0.1, 0, 0], leftShoulder: [0, 0, -0.08], rightShoulder: [0, 0, 0.08] },
  scan: { rightUpperArm: [-0.45, 0.35, 1.15], rightLowerArm: [0, 2.25, 0], rightHand: [0, 0.3, 0], head: [0.05, 0, -0.1] },
  warn: { leftUpperArm: [-0.35, -0.3, -1.2], rightUpperArm: [-0.35, 0.3, 1.2], leftLowerArm: [0, -2.1, 0], rightLowerArm: [0, 2.1, 0], head: [0.04, 0, 0.05] },
  critical: { leftUpperArm: [-0.1, 0, -1.0], rightUpperArm: [-0.1, 0, 1.0], leftLowerArm: [0, -1.9, 0], rightLowerArm: [0, 1.9, 0], spine: [0.08, 0, 0], head: [0.06, 0, 0] },
  happy: { head: [-0.04, 0, 0.1] },
};
const FACES = {
  calm: { happy: 0.12 }, sleep: { blink: 1 }, tired: { sad: 0.45, blink: 0.35 }, scan: { surprised: 0.12 },
  warn: { sad: 0.55 }, critical: { angry: 0.85 }, happy: { happy: 1 },
};
const TINT = { critical: 0xffc4c4, sleep: 0xb8c0ff }   // только рассеянный свет;
// Взгляд: сколько держать (с) и размах
const GLANCE = { calm: [1.5, 5, 0.5], sleep: [6, 9, 0.05], tired: [2, 4, 0.3], scan: [0.9, 1.8, 0.55],
                 warn: [0.8, 2, 0.5], critical: [1.5, 3, 0.2], happy: [1.5, 3, 0.2] };
const BREATH = { calm: 4, sleep: 5.6, tired: 2, scan: 3.6, warn: 2.6, critical: 2.2, happy: 2.8 };
// Короткие жесты: длительность и поза в момент t
const GESTURES = {
  wave: [2.6, t => ({ rightUpperArm: [-0.35, 0.3, 1.08], rightLowerArm: [0, 0.5, -2.45 + 0.32 * Math.sin(t * 11)],
                      rightHand: [0, 0, 0.18 * Math.sin(t * 11 - 0.6)], head: [0, 0, 0.13], spine: [0, 0, 0.03] })],
  tilt: [2.4, () => ({ head: [0.02, 0.1, 0.24], neck: [0, 0, 0.08] })],
  stretch: [3.2, t => ({ leftUpperArm: [0, 0, 1.05], rightUpperArm: [0, 0, -1.05], leftLowerArm: [0, 0, 0.75], rightLowerArm: [0, 0, -0.75],
                         head: [-0.16, 0, 0.05 * Math.sin(t * 2)], spine: [-0.08, 0, 0.05 * Math.sin(t * 2)] })],
  cheer: [1.9, t => ({ leftUpperArm: [-0.2, 0, -0.8], rightUpperArm: [-0.2, 0, 0.8], leftLowerArm: [0, -0.4, 2.1], rightLowerArm: [0, 0.4, -2.1],
                       spine: [0, 0, 0.04 * Math.sin(t * 9)], head: [-0.05, 0, 0.07 * Math.sin(t * 9)] })],
  nod: [1.3, t => ({ head: [0.16 * Math.max(0, Math.sin(t * 9)), 0, 0] })],
};
const BONES = ['hips', 'spine', 'chest', 'upperChest', 'neck', 'head', 'leftShoulder', 'rightShoulder', 'leftUpperArm',
               'rightUpperArm', 'leftLowerArm', 'rightLowerArm', 'leftHand', 'rightHand'];

let vrm = null, flip = 1, hipsHeight = 1, focus = null;
let mood = 'calm', fps = 60, gaze = null, gesture = null, gestureAt = 0, nextGesture = rand(6, 12);
let hold = 0, side = 1, goal = [0, 0], blinkAt = 2, blinkT = -1, phase = 0, clock = 0, talkUntil = 0, last = 0;
const joints = {}, face = {}, turn = [new Spring(0.8), new Spring(0.8)], look = [new Spring(2.4), new Spring(2.4)];
const weight = new Spring(0.35), hop = new Spring(2, 0.5), rate = new Spring(0.4);
rate.x = 1 / BREATH.calm;
const grip = new Spring(1), fingers = [];
const wish = new KIT.Vector3();

function resize() {
  renderer.setPixelRatio(Math.max(2, devicePixelRatio));   // сглаживание: рисуем с запасом
  renderer.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / Math.max(1, innerHeight);
  if (focus) {
    const height = Math.max(focus.size, focus.size / camera.aspect * 0.92);
    camera.position.set(0, focus.y, height / 2 / Math.tan(camera.fov * Math.PI / 360));
    camera.lookAt(0, focus.y, 0);
  }
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize);

function start(name) {
  if (gesture) return;
  gesture = name; gestureAt = clock;
}

function animate(dt) {
  clock += dt;
  // куда смотреть
  hold -= dt;
  if (hold <= 0) {
    const [from, to, reach] = GLANCE[mood];
    hold = rand(from, to); side = -side;
    const x = mood === 'scan' ? side * rand(0.6, 1) * reach : Math.random() < 0.4 ? 0 : rand(-reach, reach);
    goal = [x, rand(-0.18, 0.18)];
    if (Math.abs(x - look[0].x) > 0.4 && Math.random() < 0.6 && blinkT < 0) blinkT = 0;
  }
  const follow = gaze && mood !== 'sleep' && mood !== 'scan';
  const [gx, gy] = follow ? gaze : goal;
  const lx = look[0].step(gx, dt), ly = look[1].step(gy, dt);       // глаза быстрее головы
  const tx = turn[0].step(gx, dt), ty = turn[1].step(gy, dt);

  // жесты
  if (gesture && clock - gestureAt > GESTURES[gesture][0]) { gesture = null; nextGesture = clock + rand(9, 20); }
  if (!gesture && mood === 'calm' && clock > nextGesture) start(pick(['tilt', 'tilt', 'stretch', 'nod']));
  const moved = gesture ? GESTURES[gesture][1](clock - gestureAt) : {};

  // дыхание: вдох короче выдоха
  phase = (phase + rate.step(1 / BREATH[mood], dt) * dt) % 1;
  const air = phase < 0.4 ? (1 - Math.cos(Math.PI * phase / 0.4)) / 2 : (1 + Math.cos(Math.PI * (phase - 0.4) / 0.6)) / 2;
  const deep = mood === 'sleep' || mood === 'tired' ? 1.8 : 1;
  const shift = weight.step(Math.sin(clock * 0.45) + 0.4 * Math.sin(clock * 0.19 + 1), dt);   // перенос веса

  const extra = {
    hips: [0, tx * 0.08, shift * 0.02],
    spine: [air * 0.012 * deep, tx * 0.1, -shift * 0.03],
    chest: [-air * 0.03 * deep, tx * 0.08, -shift * 0.012],
    neck: [ty * 0.12 + air * 0.012, tx * 0.2, shift * 0.012],
    head: [ty * 0.2 + 0.012 * Math.sin(clock * 0.7), tx * 0.32, shift * 0.02 - tx * 0.05],
    leftShoulder: [0, 0, air * 0.035 * deep], rightShoulder: [0, 0, -air * 0.035 * deep],
    leftUpperArm: [0, 0, air * 0.015 + shift * 0.012], rightUpperArm: [0, 0, -air * 0.015 + shift * 0.012],
  };
  for (const name of BONES) {
    const node = vrm.humanoid.getNormalizedBoneNode(name);
    if (!node) continue;
    const base = moved[name] || POSES[mood][name] || REST[name] || [0, 0, 0], plus = extra[name] || [0, 0, 0];
    const quick = gesture && moved[name] ? 2.2 : 1.1;
    const j = joints[name] ||= [0, 1, 2].map(i => { const s = new Spring(1); s.x = base[i]; return s; });
    j.forEach((s, i) => { s.k = (2 * Math.PI * quick) ** 2; s.d = 4 * Math.PI * quick; s.step(base[i], dt); });
    node.rotation.set((j[0].x + plus[0]) * flip, j[1].x + plus[1], (j[2].x + plus[2]) * flip);
  }
  const hips = vrm.humanoid.getNormalizedBoneNode('hips');
  const jump = gesture === 'cheer' ? 0.02 * Math.abs(Math.sin((clock - gestureAt) * 9)) : 0;
  for (const [node, bend, sign] of fingers)                          // при угрозе сжимает кулаки
    node.rotation.z = sign * (bend + (1.25 - bend) * grip.x) * flip;
  grip.step(mood === 'critical' ? 1 : 0, dt);
  hips.position.y = hipsHeight + hop.step(jump, dt) + air * 0.002;

  // лицо
  if (blinkT >= 0) { blinkT += dt; if (blinkT > 0.3) blinkT = -1; }
  if (clock > blinkAt) { blinkT = 0; blinkAt = clock + (Math.random() < 0.15 ? 0.4 : rand(2, 6)); }
  const lid = blinkT < 0 ? 0 : blinkT < 0.08 ? blinkT / 0.08 : blinkT < 0.12 ? 1 : Math.max(0, 1 - (blinkT - 0.12) / 0.16);
  const want = { ...FACES[mood] };
  if (gesture === 'cheer' || gesture === 'wave') want.happy = Math.max(want.happy || 0, 0.75);
  const talk = clock < talkUntil ? Math.max(0, 0.35 + 0.35 * Math.sin(clock * 17) + 0.25 * Math.sin(clock * 27.3)) : 0;
  for (const name of ['happy', 'angry', 'sad', 'relaxed', 'surprised', 'blink', 'aa', 'oh']) {
    const s = face[name] ||= new Spring(name === 'aa' || name === 'oh' ? 5 : 1.6);
    let goalValue = want[name] || 0;
    if (name === 'aa') goalValue = talk * 0.7;
    if (name === 'oh') goalValue = talk * 0.25 * (1 + Math.sin(clock * 6));
    let value = s.step(goalValue, dt);
    if (name === 'blink') value = Math.max(value, lid) * (1 - Math.min(1, face.happy.x));   // радость уже щурит глаза
    vrm.expressionManager?.setValue(name, KIT.MathUtils.clamp(value, 0, 1));
  }
  eyes.position.set(lx * 1.3, focus.eye - ly * 0.8, camera.position.z);
  vrm.update(dt);                       // волосы, одежда, взгляд, мимика
}

function frame(now) {
  requestAnimationFrame(frame);
  if (!vrm || !fps || now - last < 1000 / fps - 3) return;
  const dt = Math.min(0.1, (now - last) / 1000);
  last = now;
  const parts = Math.max(1, Math.ceil(dt * 60 - 0.2));
  for (let i = 0; i < parts; i++) animate(dt / parts);
  renderer.render(scene, camera);
}

window.stage = {
  load(url) {
    const request = new XMLHttpRequest();
    const fail = error => { document.title = 'failed'; console.error(String(error)); };
    request.open('GET', url);
    request.responseType = 'arraybuffer';
    request.onerror = () => fail('нет файла');
    request.onload = () => {
      const loader = new KIT.GLTFLoader();
      loader.register(parser => new KIT.VRMLoaderPlugin(parser));
      loader.parse(request.response, '', gltf => {
        try {
          const model = gltf.userData.vrm;
          if (!model) throw new Error('это не VRM');
          KIT.VRMUtils.removeUnnecessaryVertices(gltf.scene);
          KIT.VRMUtils.combineSkeletons(gltf.scene);
          KIT.VRMUtils.rotateVRM0(model);
          flip = model.meta.metaVersion === '0' ? -1 : 1;
          model.scene.traverse(item => { item.frustumCulled = false; });
          scene.add(model.scene);
          if (model.lookAt) model.lookAt.target = eyes;
          vrm = model;
          hipsHeight = model.humanoid.getNormalizedBoneNode('hips').position.y;
          for (const [hand, sign] of [['left', -1], ['right', 1]])     // пальцы чуть согнуты
            for (const finger of ['Index', 'Middle', 'Ring', 'Little'])
              for (const [part, bend] of [['Proximal', 0.22], ['Intermediate', 0.35], ['Distal', 0.2]]) {
                const node = model.humanoid.getNormalizedBoneNode(hand + finger + part);
                if (node) fingers.push([node, bend, sign]);
              }
          model.scene.updateMatrixWorld(true);
          const head = model.humanoid.getNormalizedBoneNode('head').getWorldPosition(wish.clone());
          const neck = model.humanoid.getNormalizedBoneNode('leftUpperArm').getWorldPosition(wish.clone());
          const unit = Math.max(0.08, head.y - neck.y);                // масштаб под рост модели
          focus = { y: head.y - unit * 0.35, eye: head.y + unit * 0.45, size: unit * 5.2 };
          resize();
          for (let i = 0; i < 90; i++) animate(1 / 60);                 // выходит из T-позы до показа
          model.springBoneManager?.reset();
          for (let i = 0; i < 60; i++) animate(1 / 60);
          renderer.render(scene, camera);
          document.title = 'ready';
        } catch (error) { fail(error); }
      }, fail);
    };
    request.send();
  },
  set(state) {
    if (state.fps !== undefined) fps = state.fps;
    if (state.mood && state.mood !== mood) {
      const old = mood;
      mood = state.mood; hold = 0; gesture = null; blinkT = 0;
      if (mood === 'happy') start(pick(['wave', 'cheer']));
      if (mood === 'calm' && old === 'sleep') start('stretch');
      sun.intensity = mood === 'sleep' ? 1.3 : 2;
      ambient.color.set(TINT[mood] || 0xffffff);
    }
  },
  look(x, y) { gaze = x === null ? null : [x, y]; },
  say(length) { talkUntil = clock + Math.min(3.5, 0.6 + length * 0.055); },
  play(name) { gesture = null; start(name); },
  skip(seconds) { for (let i = 0; i < seconds * 60; i++) animate(1 / 60); renderer.render(scene, camera); },   // для проверки
};
resize();
requestAnimationFrame(frame);
