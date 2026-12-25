/**
 * Camera quaternion SLERP, easing, PCA principal-axis Orient alignment, and frustum fitting.
 */

export type Quat4 = [number, number, number, number];
export type View8 = [number, number, number, number, number, number, number, number];

/**
 * Camera to persist (undo, scenes, sessions): a queued restore first, then the end point of a
 * running animation, then the live view. Never a mid-flight frame.
 */
export function resolveTargetCameraView(
  queued: readonly number[] | null | undefined,
  animationTarget: readonly number[] | null | undefined,
  live: readonly number[] | null | undefined
): number[] | undefined {
  const view = queued ?? animationTarget ?? live;
  return view && view.length >= 8 ? view.slice(0, 8) : undefined;
}

export interface Vec3Like {
  x: number;
  y: number;
  z: number;
}

export function easeOutCubic(t: number): number {
  const c = Math.max(0, Math.min(1, t));
  return 1 - Math.pow(1 - c, 3);
}

export function normalizeQuat(q: Quat4): Quat4 {
  const norm = Math.hypot(q[0], q[1], q[2], q[3]);
  if (!Number.isFinite(norm) || norm < 1e-12) {
    return [0, 0, 0, 1];
  }
  return [q[0] / norm, q[1] / norm, q[2] / norm, q[3] / norm];
}

export function slerpQuaternion(q0: Quat4, q1: Quat4, t: number): Quat4 {
  const clamped = Math.max(0, Math.min(1, t));
  const a = normalizeQuat(q0);
  let b = normalizeQuat(q1);

  if (clamped <= 0) return a;
  let dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];

  // Ensure shortest-path rotation along the hypersphere
  if (dot < 0) {
    b = [-b[0], -b[1], -b[2], -b[3]];
    dot = -dot;
  }

  if (clamped >= 1) return b;

  if (dot > 0.9995) {
    return normalizeQuat([
      a[0] + clamped * (b[0] - a[0]),
      a[1] + clamped * (b[1] - a[1]),
      a[2] + clamped * (b[2] - a[2]),
      a[3] + clamped * (b[3] - a[3]),
    ]);
  }

  const clampedDot = Math.min(1, Math.max(-1, dot));
  const theta0 = Math.acos(clampedDot);
  const sinTheta0 = Math.sin(theta0);
  if (Math.abs(sinTheta0) < 1e-12) {
    return a;
  }
  const theta = theta0 * clamped;
  const sinTheta = Math.sin(theta);
  const cosTheta = Math.cos(theta);
  const s0 = cosTheta - (clampedDot * sinTheta) / sinTheta0;
  const s1 = sinTheta / sinTheta0;

  return normalizeQuat([
    s0 * a[0] + s1 * b[0],
    s0 * a[1] + s1 * b[1],
    s0 * a[2] + s1 * b[2],
    s0 * a[3] + s1 * b[3],
  ]);
}

export function interpolateView(startView: View8, targetView: View8, t: number): View8 {
  const u = Math.max(0, Math.min(1, t));
  const q = slerpQuaternion(
    [startView[4], startView[5], startView[6], startView[7]],
    [targetView[4], targetView[5], targetView[6], targetView[7]],
    u
  );
  return [
    startView[0] + (targetView[0] - startView[0]) * u,
    startView[1] + (targetView[1] - startView[1]) * u,
    startView[2] + (targetView[2] - startView[2]) * u,
    startView[3] + (targetView[3] - startView[3]) * u,
    q[0],
    q[1],
    q[2],
    q[3],
  ];
}

export function rotatePointByQuat(p: Vec3Like, qRaw: Quat4): [number, number, number] {
  const [qx, qy, qz, qw] = normalizeQuat(qRaw);
  const tx = 2 * (qy * p.z - qz * p.y);
  const ty = 2 * (qz * p.x - qx * p.z);
  const tz = 2 * (qx * p.y - qy * p.x);
  return [
    p.x + qw * tx + (qy * tz - qz * ty),
    p.y + qw * ty + (qz * tx - qx * tz),
    p.z + qw * tz + (qx * ty - qy * tx),
  ];
}

export function computeGeometricCenter(points: ReadonlyArray<Vec3Like>): [number, number, number] {
  if (points.length === 0) return [0, 0, 0];
  let sx = 0;
  let sy = 0;
  let sz = 0;
  for (let i = 0; i < points.length; i += 1) {
    sx += points[i].x;
    sy += points[i].y;
    sz += points[i].z;
  }
  const n = points.length;
  return [sx / n, sy / n, sz / n];
}

function normalizeVec3(v: [number, number, number]): [number, number, number] {
  const len = Math.hypot(v[0], v[1], v[2]);
  if (len < 1e-12) return [1, 0, 0];
  return [v[0] / len, v[1] / len, v[2] / len];
}

function crossVec3(
  a: [number, number, number],
  b: [number, number, number]
): [number, number, number] {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

function enforcePositiveDominantComponent(v: [number, number, number]): [number, number, number] {
  const ax = Math.abs(v[0]);
  const ay = Math.abs(v[1]);
  const az = Math.abs(v[2]);
  const dom = ax >= ay && ax >= az ? v[0] : ay >= az ? v[1] : v[2];
  return dom < 0 ? [-v[0], -v[1], -v[2]] : v;
}

function rotationMatrixRowsToQuat(
  r0: [number, number, number],
  r1: [number, number, number],
  r2: [number, number, number]
): Quat4 {
  const r00 = r0[0], r01 = r0[1], r02 = r0[2];
  const r10 = r1[0], r11 = r1[1], r12 = r1[2];
  const r20 = r2[0], r21 = r2[1], r22 = r2[2];
  const trace = r00 + r11 + r22;

  if (trace > 0) {
    const s = Math.sqrt(trace + 1.0) * 2;
    return normalizeQuat([(r21 - r12) / s, (r02 - r20) / s, (r10 - r01) / s, 0.25 * s]);
  }
  if (r00 > r11 && r00 > r22) {
    const s = Math.sqrt(1.0 + r00 - r11 - r22) * 2;
    return normalizeQuat([0.25 * s, (r01 + r10) / s, (r02 + r20) / s, (r21 - r12) / s]);
  }
  if (r11 > r22) {
    const s = Math.sqrt(1.0 + r11 - r00 - r22) * 2;
    return normalizeQuat([(r01 + r10) / s, 0.25 * s, (r12 + r21) / s, (r02 - r20) / s]);
  }
  const s = Math.sqrt(1.0 + r22 - r00 - r11) * 2;
  return normalizeQuat([(r02 + r20) / s, (r12 + r21) / s, 0.25 * s, (r10 - r01) / s]);
}

/**
 * Compute a quaternion orienting the point cloud along its principal axes (PCA):
 * longest axis horizontally (+X) and second-longest vertically (+Y).
 */
export function computeOrientQuaternion(points: ReadonlyArray<Vec3Like>): Quat4 {
  const n = points.length;
  if (n < 2) return [0, 0, 0, 1];

  const [mx, my, mz] = computeGeometricCenter(points);
  let cxx = 0;
  let cxy = 0;
  let cxz = 0;
  let cyy = 0;
  let cyz = 0;
  let czz = 0;

  for (let i = 0; i < n; i += 1) {
    const dx = points[i].x - mx;
    const dy = points[i].y - my;
    const dz = points[i].z - mz;
    cxx += dx * dx;
    cxy += dx * dy;
    cxz += dx * dz;
    cyy += dy * dy;
    cyz += dy * dz;
    czz += dz * dz;
  }

  const trace = cxx + cyy + czz;
  if (!Number.isFinite(trace) || trace < 1e-9) {
    return [0, 0, 0, 1];
  }

  const A = [
    [cxx / n, cxy / n, cxz / n],
    [cxy / n, cyy / n, cyz / n],
    [cxz / n, cyz / n, czz / n],
  ];
  const V = [
    [1, 0, 0],
    [0, 1, 0],
    [0, 0, 1],
  ];

  // 3x3 Jacobi symmetric eigensolver
  for (let sweep = 0; sweep < 32; sweep += 1) {
    let p = 0;
    let q = 1;
    let maxOff = Math.abs(A[0][1]);
    if (Math.abs(A[0][2]) > maxOff) {
      maxOff = Math.abs(A[0][2]);
      p = 0;
      q = 2;
    }
    if (Math.abs(A[1][2]) > maxOff) {
      maxOff = Math.abs(A[1][2]);
      p = 1;
      q = 2;
    }
    if (maxOff <= 1e-12 * (trace / n)) break;

    const app = A[p][p];
    const aqq = A[q][q];
    const apq = A[p][q];
    const phi = 0.5 * Math.atan2(2 * apq, aqq - app);
    const c = Math.cos(phi);
    const s = Math.sin(phi);

    A[p][p] = c * c * app - 2 * s * c * apq + s * s * aqq;
    A[q][q] = s * s * app + 2 * s * c * apq + c * c * aqq;
    A[p][q] = 0;
    A[q][p] = 0;

    for (let r = 0; r < 3; r += 1) {
      if (r === p || r === q) continue;
      const arp = A[r][p];
      const arq = A[r][q];
      const nrp = c * arp - s * arq;
      const nrq = s * arp + c * arq;
      A[r][p] = nrp;
      A[p][r] = nrp;
      A[r][q] = nrq;
      A[q][r] = nrq;
    }

    for (let r = 0; r < 3; r += 1) {
      const vrp = V[r][p];
      const vrq = V[r][q];
      V[r][p] = c * vrp - s * vrq;
      V[r][q] = s * vrp + c * vrq;
    }
  }

  const order = [0, 1, 2].sort((i, j) => A[j][j] - A[i][i]);
  let v1: [number, number, number] = normalizeVec3([
    V[0][order[0]],
    V[1][order[0]],
    V[2][order[0]],
  ]);
  const v2Raw: [number, number, number] = [V[0][order[1]], V[1][order[1]], V[2][order[1]]];

  // Deterministic sign along chain N->C span for v1
  const spanX = points[n - 1].x - points[0].x;
  const spanY = points[n - 1].y - points[0].y;
  const spanZ = points[n - 1].z - points[0].z;
  const spanDot = v1[0] * spanX + v1[1] * spanY + v1[2] * spanZ;
  if (Math.abs(spanDot) > 1e-4) {
    if (spanDot < 0) v1 = [-v1[0], -v1[1], -v1[2]];
  } else {
    v1 = enforcePositiveDominantComponent(v1);
  }

  // Re-orthogonalize v2 against v1 and enforce deterministic orientation
  const d12 = v2Raw[0] * v1[0] + v2Raw[1] * v1[1] + v2Raw[2] * v1[2];
  let v2 = normalizeVec3([v2Raw[0] - d12 * v1[0], v2Raw[1] - d12 * v1[1], v2Raw[2] - d12 * v1[2]]);
  if (Math.abs(v2[1]) > 1e-4) {
    if (v2[1] < 0) v2 = [-v2[0], -v2[1], -v2[2]];
  } else {
    v2 = enforcePositiveDominantComponent(v2);
  }

  const v3 = normalizeVec3(crossVec3(v1, v2));
  return rotationMatrixRowsToQuat(v1, v2, v3);
}

/**
 * Compute target 3Dmol view [tx, ty, tz, rz, qx, qy, qz, qw] fitting all points
 * under the supplied orientation quaternion within the perspective frustum.
 */
export function computeCameraFitView(
  points: ReadonlyArray<Vec3Like>,
  quat: Quat4,
  opts: { fovDeg?: number; cameraZ?: number; aspect?: number; pad?: number } = {}
): { view: View8; maxSpan: number } {
  const nq = normalizeQuat(quat);
  const fovDeg = opts.fovDeg ?? 20;
  const cameraZ = opts.cameraZ ?? 150;
  const aspect = Math.max(0.35, opts.aspect ?? 1.35);
  const pad = opts.pad ?? 2.4;

  if (points.length === 0) {
    return { view: [0, 0, 0, 0, nq[0], nq[1], nq[2], nq[3]], maxSpan: 50 };
  }

  let xmin = Infinity;
  let xmax = -Infinity;
  let ymin = Infinity;
  let ymax = -Infinity;
  let zmin = Infinity;
  let zmax = -Infinity;

  const rotated: Array<[number, number, number]> = new Array(points.length);
  for (let i = 0; i < points.length; i += 1) {
    const r = rotatePointByQuat(points[i], nq);
    rotated[i] = r;
    if (r[0] < xmin) xmin = r[0];
    if (r[0] > xmax) xmax = r[0];
    if (r[1] < ymin) ymin = r[1];
    if (r[1] > ymax) ymax = r[1];
    if (r[2] < zmin) zmin = r[2];
    if (r[2] > zmax) zmax = r[2];
  }

  const midRot: Vec3Like = {
    x: (xmin + xmax) * 0.5,
    y: (ymin + ymax) * 0.5,
    z: (zmin + zmax) * 0.5,
  };
  const invQ: Quat4 = [-nq[0], -nq[1], -nq[2], nq[3]];
  const worldCenter = rotatePointByQuat(midRot, invQ);

  const tanHalfV = Math.tan((fovDeg * Math.PI) / 360) * 0.9;
  const tanHalfH = tanHalfV * aspect;

  let reqDist = 18;
  for (let i = 0; i < rotated.length; i += 1) {
    const ux = rotated[i][0] - midRot.x;
    const uy = rotated[i][1] - midRot.y;
    const uz = rotated[i][2] - midRot.z;
    const dV = uz + (Math.abs(uy) + pad) / Math.max(1e-4, tanHalfV);
    const dH = uz + (Math.abs(ux) + pad) / Math.max(1e-4, tanHalfH);
    if (dV > reqDist) reqDist = dV;
    if (dH > reqDist) reqDist = dH;
  }

  const rz = Math.min(cameraZ - 1, cameraZ - reqDist);
  const maxSpan = Math.max(5, Math.hypot(xmax - xmin, ymax - ymin, zmax - zmin));
  return {
    view: [-worldCenter[0], -worldCenter[1], -worldCenter[2], rz, nq[0], nq[1], nq[2], nq[3]],
    maxSpan,
  };
}

export function multiplyQuat(a: Quat4, b: Quat4): Quat4 {
  const [ax, ay, az, aw] = a;
  const [bx, by, bz, bw] = b;
  return [
    ax * bw + aw * bx + ay * bz - az * by,
    ay * bw + aw * by + az * bx - ax * bz,
    az * bw + aw * bz + ax * by - ay * bx,
    aw * bw - ax * bx - ay * by - az * bz,
  ];
}

export function conjugateQuat(q: Quat4): Quat4 {
  return [-q[0], -q[1], -q[2], q[3]];
}

export function axisAngleToQuat(axis: [number, number, number], angleRad: number): Quat4 {
  const [ux, uy, uz] = normalizeVec3(axis);
  const half = angleRad * 0.5;
  const s = Math.sin(half);
  return normalizeQuat([ux * s, uy * s, uz * s, Math.cos(half)]);
}

export interface QuatSample {
  t: number;
  q: Quat4;
}

export interface FlickSpinVelocity {
  axis: [number, number, number];
  speedRadPerSec: number;
}

export const DEFAULT_FLICK_MIN_SPEED_RAD_S = 0.9;
export const DEFAULT_FLICK_MAX_SPEED_RAD_S = 12.0;
export const DEFAULT_FLICK_MAX_IDLE_MS = 90;
export const DEFAULT_FLICK_WINDOW_MS = 100;
/** Exponential angular friction rate (1/s): decelerates flick spins naturally to rest in ~2–4 s. */
export const DEFAULT_FLICK_DAMPING_PER_SEC = 1.45;
/** Angular speed threshold (rad/s) below which damped spin terminates cleanly (~2.3 deg/s). */
export const DEFAULT_FLICK_STOP_SPEED_RAD_S = 0.04;

/**
 * Computes screen-space inertial spin velocity (damped flick-to-spin) from recent rotation
 * quaternion samples collected during a left-button drag. Initial angular velocity scales
 * proportionally to the user's pointer flick speed up to `maxSpeedRadPerSec`.
 * Returns null when the drag was slow, paused before release, or did not rotate the scene.
 */
export function computeFlickSpinVelocity(
  samples: ReadonlyArray<QuatSample>,
  releaseTimeMs: number,
  opts?: {
    minSpeedRadPerSec?: number;
    maxSpeedRadPerSec?: number;
    maxIdleBeforeReleaseMs?: number;
    windowMs?: number;
    velocityGain?: number;
  }
): FlickSpinVelocity | null {
  if (samples.length < 2) return null;
  const minSpeed = opts?.minSpeedRadPerSec ?? DEFAULT_FLICK_MIN_SPEED_RAD_S;
  const maxSpeed = opts?.maxSpeedRadPerSec ?? DEFAULT_FLICK_MAX_SPEED_RAD_S;
  const maxIdleMs = opts?.maxIdleBeforeReleaseMs ?? DEFAULT_FLICK_MAX_IDLE_MS;
  const windowMs = opts?.windowMs ?? DEFAULT_FLICK_WINDOW_MS;
  const gain = opts?.velocityGain ?? 1.0;

  const last = samples[samples.length - 1];
  if (releaseTimeMs - last.t > maxIdleMs) return null;

  // Pick the earliest sample within `windowMs` before the final sample (or fall back to previous).
  let first = samples[samples.length - 2];
  for (let i = samples.length - 2; i >= 0; i -= 1) {
    if (last.t - samples[i].t <= windowMs) {
      first = samples[i];
    } else {
      break;
    }
  }

  const dtSec = (last.t - first.t) / 1000;
  if (!Number.isFinite(dtSec) || dtSec < 0.008 || dtSec > 0.25) return null;

  const qStart = normalizeQuat(first.q);
  const qEnd = normalizeQuat(last.q);
  let dq = multiplyQuat(qEnd, conjugateQuat(qStart));
  if (dq[3] < 0) {
    dq = [-dq[0], -dq[1], -dq[2], -dq[3]];
  }
  const sinHalf = Math.hypot(dq[0], dq[1], dq[2]);
  if (sinHalf < 1e-6) return null;

  const angleRad = 2 * Math.atan2(sinHalf, dq[3]);
  const rawSpeed = (angleRad / dtSec) * gain;
  if (!Number.isFinite(rawSpeed) || rawSpeed < minSpeed) return null;

  return {
    axis: [dq[0] / sinHalf, dq[1] / sinHalf, dq[2] / sinHalf],
    speedRadPerSec: Math.min(rawSpeed, maxSpeed),
  };
}

/**
 * Advances a 3Dmol View8 quaternion by one constant-velocity spin frame around a screen-space axis.
 */
export function stepSpinView(
  view: View8,
  axis: [number, number, number],
  speedRadPerSec: number,
  dtSec: number
): View8 {
  const stepQ = axisAngleToQuat(axis, speedRadPerSec * dtSec);
  const nextQ = normalizeQuat(multiplyQuat(stepQ, [view[4], view[5], view[6], view[7]]));
  return [view[0], view[1], view[2], view[3], nextQ[0], nextQ[1], nextQ[2], nextQ[3]];
}

export interface DampedSpinStepResult {
  view: View8;
  nextSpeedRadPerSec: number;
  stopped: boolean;
}

/**
 * Analytical stopping time (seconds) for exponential angular damping `w(t) = w0 * exp(-lambda * t)`
 * to decay from `initialSpeedRadPerSec` down to `stopSpeedRadPerSec`.
 */
export function estimateDampedSpinDurationSec(
  initialSpeedRadPerSec: number,
  dampingPerSec = DEFAULT_FLICK_DAMPING_PER_SEC,
  stopSpeedRadPerSec = DEFAULT_FLICK_STOP_SPEED_RAD_S
): number {
  if (
    !Number.isFinite(initialSpeedRadPerSec) ||
    !Number.isFinite(dampingPerSec) ||
    dampingPerSec <= 0 ||
    initialSpeedRadPerSec <= stopSpeedRadPerSec
  ) {
    return 0;
  }
  return Math.log(initialSpeedRadPerSec / Math.max(1e-6, stopSpeedRadPerSec)) / dampingPerSec;
}

/**
 * Frame-rate-independent exponentially damped spin step (`w(t) = w0 * exp(-lambda * t)`).
 * Integrates `int_0^dt w0 * exp(-lambda * u) du = w0 * (1 - exp(-lambda * dt)) / lambda`
 * exactly over `dtSec`, decays angular velocity, and signals `stopped` once below `stopSpeedRadPerSec`.
 */
export function stepDampedSpin(
  view: View8,
  axis: [number, number, number],
  speedRadPerSec: number,
  dtSec: number,
  opts?: {
    dampingPerSec?: number;
    stopSpeedRadPerSec?: number;
  }
): DampedSpinStepResult {
  const damping = Math.max(0, opts?.dampingPerSec ?? DEFAULT_FLICK_DAMPING_PER_SEC);
  const stopSpeed = Math.max(1e-5, opts?.stopSpeedRadPerSec ?? DEFAULT_FLICK_STOP_SPEED_RAD_S);
  if (!Number.isFinite(speedRadPerSec) || speedRadPerSec <= stopSpeed) {
    return { view, nextSpeedRadPerSec: 0, stopped: true };
  }
  const dt = Number.isFinite(dtSec) && dtSec > 0 ? dtSec : 0;
  if (dt === 0) {
    return { view, nextSpeedRadPerSec: speedRadPerSec, stopped: false };
  }
  const decay = damping > 1e-9 ? Math.exp(-damping * dt) : 1;
  const deltaAngle =
    damping > 1e-9 ? (speedRadPerSec * (1 - decay)) / damping : speedRadPerSec * dt;
  const nextView = stepSpinView(view, axis, deltaAngle, 1);
  const nextSpeed = speedRadPerSec * decay;
  if (nextSpeed <= stopSpeed) {
    return { view: nextView, nextSpeedRadPerSec: 0, stopped: true };
  }
  return { view: nextView, nextSpeedRadPerSec: nextSpeed, stopped: false };
}

export interface ProjectedAxis {
  id: "x" | "y" | "z";
  vec: [number, number, number];
}

/**
 * Projects world X/Y/Z unit basis vectors through the viewer quaternion and returns them
 * sorted back-to-front by camera Z (painter's algorithm).
 */
export function projectOrientationAxes(qRaw: Quat4): ProjectedAxis[] {
  const q = normalizeQuat(qRaw);
  const axes: ProjectedAxis[] = [
    { id: "x", vec: rotatePointByQuat({ x: 1, y: 0, z: 0 }, q) },
    { id: "y", vec: rotatePointByQuat({ x: 0, y: 1, z: 0 }, q) },
    { id: "z", vec: rotatePointByQuat({ x: 0, y: 0, z: 1 }, q) },
  ];
  axes.sort((a, b) => a.vec[2] - b.vec[2]);
  return axes;
}

/**
 * Computes a multiplicative 3Dmol zoom factor from a DOM WheelEvent delta.
 * Scroll UP / forward (`deltaY < 0`) zooms IN (`factor > 1`);
 * Scroll DOWN / toward user (`deltaY > 0`) zooms OUT (`factor < 1`).
 */
export function computeWheelZoomFactor(deltaY: number, deltaMode = 0): number {
  if (!Number.isFinite(deltaY) || deltaY === 0) return 1;
  const unitScale = deltaMode === 1 ? 33 : deltaMode === 2 ? 300 : 1;
  const clampedPx = Math.max(-240, Math.min(240, deltaY * unitScale));
  return Math.exp((-clampedPx / 120) * 0.16);
}
