import * as THREE from "three";

import type { BuddyState } from "./buddy.ts";

interface Pose {
  amp: number;
  bob: number;
  grey?: number;
  hop?: boolean;
  open: number;
  roll: number;
  shake?: number;
  sweep?: number;
  wag: number;
  y: number;
  yaw: number;
  zip?: boolean;
}

interface Current {
  amp: number;
  bob: number;
  grey: number;
  open: number;
  roll: number;
  y: number;
  yaw: number;
  zip: number;
}

export interface ClayDash {
  dispose(): void;
  setOh(stage: number): void;
  setRoam(roam: boolean): void;
  setSkin(color: string, eye: string): void;
  setState(state: BuddyState): void;
}

const POSES: Record<BuddyState, Pose> = {
  idle: { yaw: -0.55, roll: 0, y: 0, wag: 3, amp: 0.35, bob: 0.08, open: 1 },
  thinking: { yaw: -0.25, roll: 0.22, y: 0.1, wag: 1.4, amp: 0.25, bob: 0.05, open: 1 },
  searching: { yaw: -0.55, roll: 0, y: 0, wag: 7, amp: 0.4, bob: 0.06, open: 1, sweep: 0.5 },
  reading: { yaw: -0.4, roll: -0.12, y: 0, wag: 2, amp: 0.2, bob: 0.03, open: 0.8 },
  tool: { yaw: -0.5, roll: 0, y: 0, wag: 5, amp: 0.3, bob: 0.04, open: 0.55, shake: 0.12 },
  writing: { yaw: -0.2, roll: 0, y: 0, wag: 16, amp: 0.5, bob: 0.03, open: 1, zip: true },
  waiting: { yaw: -1.4, roll: 0, y: 0, wag: 4, amp: 0.3, bob: 0, open: 1.2, hop: true },
  done: { yaw: -0.8, roll: 0, y: 0.1, wag: 5, amp: 0.4, bob: 0.1, open: 0.3 },
  error: { yaw: -0.5, roll: Math.PI, y: 0.25, wag: 0, amp: 0, bob: 0.04, open: 0.5, grey: 0.5 },
  offline: { yaw: -0.7, roll: 0.12, y: -0.72, wag: 0, amp: 0, bob: 0, open: 0.08, grey: 1 },
};

const EASED: ("amp" | "bob" | "open" | "roll" | "y" | "yaw")[] = ["yaw", "roll", "y", "amp", "bob", "open"];
const BLINK_EVERY = 4.6;
const BLINK_FOR = 0.15;
const ROAM_SCALE = 0.45;
const ROAM_REACH = 1.7;
const ROAM_EVERY = 2.6;
function deform(v: THREE.Vector3): THREE.Vector3 {
  const t = Math.max(0, v.x);
  const narrow = 1 - 0.45 * t * t;
  return new THREE.Vector3(v.x * 1.15 + 0.3 * t * t * t, v.y * 0.9 * narrow, v.z * 0.78 * narrow);
}

function thumbprints(): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 256;
  const draw = canvas.getContext("2d") as CanvasRenderingContext2D;
  draw.fillStyle = "#808080";
  draw.fillRect(0, 0, 256, 256);
  Array.from({ length: 900 }).forEach(() => {
    const grey = Math.round(110 + Math.random() * 40);
    draw.fillStyle = `rgba(${grey},${grey},${grey},.35)`;
    draw.beginPath();
    draw.ellipse(
      Math.random() * 256,
      Math.random() * 256,
      2 + Math.random() * 9,
      1 + Math.random() * 4,
      Math.random() * 3,
      0,
      Math.PI * 2,
    );
    draw.fill();
  });
  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(3, 2);
  return texture;
}

function part(geometry: THREE.BufferGeometry, material: THREE.Material, x: number, y: number, z: number): THREE.Mesh {
  const mesh = new THREE.Mesh(geometry, material);
  mesh.scale.set(x, y, z);
  mesh.castShadow = true;
  return mesh;
}

function bodyGeometry(): THREE.SphereGeometry {
  const geometry = new THREE.SphereGeometry(1, 128, 96);
  const position = geometry.attributes.position as THREE.BufferAttribute;
  Array.from({ length: position.count }).forEach((_, index) => {
    const moved = deform(new THREE.Vector3().fromBufferAttribute(position, index));
    position.setXYZ(index, moved.x, moved.y, moved.z);
  });
  geometry.computeVertexNormals();
  return geometry;
}

interface FigureFrame {
  amp: number;
  phase: number;
}

interface Figure {
  eyeBase: { x: number; y: number };
  eyes: THREE.Mesh[];
  materials: THREE.Material[];
  owned: THREE.BufferGeometry[];
  root: THREE.Group;
  swing(frame: FigureFrame): void;
}

interface Materials {
  ball: THREE.SphereGeometry;
  clay: THREE.MeshStandardMaterial;
  ink: THREE.MeshStandardMaterial;
}

function dashFigure(shared: Materials): Figure {
  const body = bodyGeometry();
  const root = new THREE.Group();
  root.add(part(body, shared.clay, 1, 1, 1));

  const eyes = [1, -1].map((side) => {
    const normal = new THREE.Vector3(0.55, 0.22, 0.8 * side).normalize();
    const surface = deform(normal);
    const eye = part(shared.ball, shared.ink, 0.075, 0.2, 0.035);
    eye.castShadow = false;
    eye.position.copy(surface).multiplyScalar(1.005);
    eye.lookAt(surface.clone().add(new THREE.Vector3(normal.x / 1.15, normal.y / 0.9, normal.z / 0.78)));
    root.add(eye);
    return eye;
  });

  const tail = new THREE.Group();
  tail.position.set(-1, 0, 0);
  const upper = part(shared.ball, shared.clay, 0.52, 0.2, 0.11);
  const lower = part(shared.ball, shared.clay, 0.52, 0.2, 0.11);
  upper.position.set(-0.32, 0.27, 0);
  upper.rotation.z = -0.69;
  lower.position.set(-0.32, -0.27, 0);
  lower.rotation.z = 0.69;
  tail.add(upper, lower);
  root.add(tail);

  const crest = part(shared.ball, shared.clay, 0.36, 0.26, 0.07);
  crest.position.set(-0.15, 0.84, 0);
  crest.rotation.z = 0.5;
  root.add(crest);

  const fins = [1, -1].map((side) => {
    const fin = part(shared.ball, shared.clay, 0.26, 0.07, 0.2);
    fin.position.set(0.1, -0.32, 0.74 * side);
    root.add(fin);
    return fin;
  });

  return {
    eyeBase: { x: 0.075, y: 0.2 },
    eyes,
    materials: [],
    owned: [body],
    root,
    swing({ amp, phase }) {
      tail.rotation.y = Math.sin(phase) * amp;
      const finSwing = Math.sin(phase * 0.7) * 0.4;
      (fins[0] as THREE.Mesh).rotation.x = finSwing;
      (fins[1] as THREE.Mesh).rotation.x = -finSwing;
    },
  };
}

export function mountClay(host: HTMLElement): ClayDash {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  host.append(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 50);
  camera.position.set(0, 0.7, 7.4);
  camera.lookAt(0, -0.1, 0);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f9c, 2.4));
  const sun = new THREE.DirectionalLight(0xffffff, 2.6);
  sun.position.set(2.5, 5, 4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -4, right: 4, top: 4, bottom: -4 });
  scene.add(sun);

  const ground = new THREE.Mesh(new THREE.PlaneGeometry(30, 30), new THREE.ShadowMaterial({ opacity: 0.2 }));
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -1.3;
  ground.receiveShadow = true;
  scene.add(ground);

  const bump = thumbprints();
  const clay = new THREE.MeshStandardMaterial({ color: 0xff7a3c, roughness: 0.84, metalness: 0, bumpMap: bump, bumpScale: 1.2 });
  const ink = new THREE.MeshStandardMaterial({ color: 0x15110f, roughness: 0.3 });
  const zipMaterial = new THREE.MeshBasicMaterial({ color: 0x9a9a9a, transparent: true, opacity: 0 });
  const ball = new THREE.SphereGeometry(1, 28, 20);
  const shared: Materials = { ball, clay, ink };

  const pose = new THREE.Group();
  const holder = new THREE.Group();
  pose.add(holder);
  scene.add(pose);

  const figure = dashFigure(shared);
  holder.add(figure.root);

  const zips = [0.45, -0.05, -0.5].map((y, index) => {
    const zip = new THREE.Mesh(ball, zipMaterial);
    zip.scale.set(0.34, 0.035, 0.035);
    zip.position.set(-2 - index * 0.5, y, 0);
    pose.add(zip);
    return zip;
  });

  let state: BuddyState = "idle";
  const current: Current = { yaw: -0.55, roll: 0, y: 0, amp: 0.35, bob: 0.08, open: 1, grey: 0, zip: 0 };
  const skin = new THREE.Color(0xff7a3c);
  const grey = new THREE.Color(0x9a9a9a);
  const pointer = { x: 0, y: 0 };
  let phase = 0;
  let flip = 0;
  let ohStage = 0;
  let roaming = false;
  let roamMix = 0;
  let roamX = 0;
  let roamGoal = 0;
  let roamYaw = 0;
  let roamNext = 0;
  let jolt = 0;
  let visible = true;
  let last = performance.now();
  let frame = 0;

  const onMove = (event: PointerEvent) => {
    const box = host.getBoundingClientRect();
    pointer.x = ((event.clientX - box.left) / box.width - 0.5) * 2;
    pointer.y = ((event.clientY - box.top) / box.height - 0.5) * 2;
  };
  const onLeave = () => {
    pointer.x = 0;
    pointer.y = 0;
  };
  host.addEventListener("pointermove", onMove);
  host.addEventListener("pointerleave", onLeave);

  const fit = () => {
    const width = host.clientWidth;
    const height = host.clientHeight;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  };
  fit();
  const resize = new ResizeObserver(fit);
  resize.observe(host);
  const seen = new IntersectionObserver((entries) => {
    visible = entries.some((entry) => entry.isIntersecting);
  });
  seen.observe(host);

  const tick = (now: number) => {
    frame = requestAnimationFrame(tick);
    if (!visible) {
      last = now;
      return;
    }
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    const seconds = now / 1000;
    const target = POSES[state];
    const ease = 1 - Math.pow(0.002, dt);
    const motion = still ? 0 : 1;
    EASED.forEach((key) => {
      current[key] += (target[key] - current[key]) * ease;
    });
    current.grey += ((target.grey ?? 0) - current.grey) * ease;
    current.zip += ((target.zip ? 1 : 0) - current.zip) * ease;

    phase += dt * target.wag * motion;
    figure.swing({ amp: current.amp, phase });

    const hop = target.hop && motion ? Math.max(0, Math.sin(seconds * 5.2)) * 0.28 : 0;
    const shake = target.shake && motion ? target.shake : 0;
    pose.position.y = current.y + Math.sin(seconds * 1.9) * current.bob * motion + hop;
    pose.position.x = (ohStage === 2 && motion ? Math.sin(seconds * 60) * 0.05 : 0) + Math.sin(seconds * 34) * shake * 0.25 + (target.zip && motion ? Math.sin(seconds * 9) * 0.06 : 0);
    const watching = current.yaw + pointer.x * 0.28 + (target.sweep && motion ? Math.sin(seconds * 3) * target.sweep : 0);
    roamMix += ((roaming ? 1 : 0) - roamMix) * ease;
    if (roaming && seconds >= roamNext) {
      roamGoal = (Math.random() * 2 - 1) * ROAM_REACH;
      roamNext = seconds + ROAM_EVERY * (0.7 + Math.random() * 0.6);
    }
    const roamTravel = roaming && motion ? roamGoal : 0;
    const roamStep = (roamTravel - roamX) * (1 - Math.pow(0.4, dt));
    roamX += roamStep;
    roamYaw += ((roamStep >= 0 ? 0 : Math.PI) - roamYaw) * (1 - Math.pow(0.02, dt));
    pose.position.x += roamX * roamMix;
    pose.position.y += -0.5 * roamMix + Math.abs(Math.sin(seconds * 6)) * 0.05 * roamMix * motion;
    pose.rotation.y = watching + (roamYaw - watching) * roamMix;
    pose.rotation.x = pointer.y * 0.16 * (1 - roamMix);
    pose.scale.setScalar(1 + (ROAM_SCALE - 1) * roamMix);

    flip = Math.max(0, flip - dt * 1.5);
    const spin = flip > 0 ? (1 - Math.pow(flip, 3)) * Math.PI * 2 : 0;
    const dizzy = ohStage === 3 && motion ? Math.sin(seconds * 12) * 0.14 : 0;
    holder.rotation.z = (current.roll + spin + Math.sin(seconds * 9) * shake) + dizzy;
    jolt = Math.max(0, jolt - dt * 2.2);
    const squash = 1 + hop * 0.12 + Math.sin(jolt * Math.PI) * 0.16 * motion;
    holder.scale.set(1 / squash, squash, 1);

    const blink = seconds % BLINK_EVERY > BLINK_EVERY - BLINK_FOR ? 0.1 : 1;
    figure.eyes.forEach((eye, index) => {
      const awake = Math.max(0.06, current.open * blink);
      if (ohStage === 3) {
        const round = figure.eyeBase.y * 0.85;
        eye.scale.set(round, round, eye.scale.z);
        eye.rotation.z = seconds * 14 + index * 2;
        return;
      }
      eye.rotation.z = 0;
      eye.scale.x = figure.eyeBase.x * (ohStage === 1 ? 1.7 : ohStage === 2 ? 1.5 : 1);
      eye.scale.y = figure.eyeBase.y * (ohStage === 1 ? 0.7 : ohStage === 2 ? 0.2 : awake);
    });
    clay.color.copy(skin).lerp(grey, current.grey);
    zipMaterial.opacity = current.zip * 0.8;
    zips.forEach((zip, index) => {
      zip.position.x = -1.9 - ((seconds * 3 + index * 0.6) % 1.8);
    });
    renderer.render(scene, camera);
  };
  frame = requestAnimationFrame(tick);

  return {
    dispose() {
      cancelAnimationFrame(frame);
      resize.disconnect();
      seen.disconnect();
      host.removeEventListener("pointermove", onMove);
      host.removeEventListener("pointerleave", onLeave);
      [...figure.owned, ball, ground.geometry].forEach((geometry) => geometry.dispose());
      [...figure.materials, clay, ink, zipMaterial, ground.material as THREE.Material].forEach((material) => material.dispose());
      bump.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    },
    setSkin(color: string, eye: string) {
      skin.set(color);
      ink.color.set(eye);
    },
    setOh(next: number) {
      if (next > ohStage && !still) jolt = 1;
      ohStage = next;
    },
    setRoam(next: boolean) {
      roaming = next;
    },
    setState(next: BuddyState) {
      if (next === "done" && state !== "done" && !still) flip = 1;
      state = next;
    },
  };
}
