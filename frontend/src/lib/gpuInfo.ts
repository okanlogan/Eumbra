/**
 * WebGL GPU diagnostics for the `gpu` / `sysinfo` console command.
 * Pure helpers (no DOM access beyond the passed-in objects) so they run in the Node self-test.
 */

export type GpuHardwareHint = "discrete" | "integrated" | "software" | "unknown";

export interface GpuDiagnosticInfo {
  renderer: string;
  vendor: string;
  unmaskedRenderer: string | null;
  unmaskedVendor: string | null;
  webglVersion: string;
  shadingLanguageVersion: string;
  maxTextureSize: number | null;
  contextType: string;
  hardwareHint: GpuHardwareHint;
}

const SOFTWARE_RE = /swiftshader|llvmpipe|softpipe|software|microsoft basic render|\bwarp\b/i;

const DISCRETE_RE = new RegExp(
  [
    "nvidia",
    "geforce",
    "\\brtx\\b",
    "\\bgtx\\b",
    "quadro",
    "tesla",
    "titan",
    "radeon\\s+rx",
    "radeon\\s+pro",
    "radeon\\s+r[579]\\s",
    "firepro",
    // Intel Arc desktop/laptop dGPUs: "Arc A770", "Arc(TM) A380", "Arc B580"
    "\\barc(\\(tm\\))?\\s+[ab]\\d{3}",
  ].join("|"),
  "i"
);

const INTEGRATED_RE = new RegExp(
  [
    "intel.*(uhd|iris|hd graphics|\\bxe\\b)",
    // Intel Arc on Meteor/Lunar/Arrow Lake SoCs ("Intel(R) Arc(TM) Graphics", "Arc 140V", "Arc 130T")
    "\\barc(\\(tm\\))?\\s+(graphics|1\\d\\d[a-z])",
    "radeon\\(tm\\)\\s+graphics",
    "radeon\\s+graphics",
    // AMD APU iGPUs: Radeon 610M/660M/680M/740M/760M/780M/880M/890M, 8060S
    "radeon\\s+\\d{3,4}[ms]\\b",
    "radeon\\s+vega",
    "\\bvega\\s*\\d*\\b",
    "apple\\s+m\\d",
    "\\badreno\\b",
    "\\bmali\\b",
  ].join("|"),
  "i"
);

export function classifyGpuRenderer(renderer: string | null | undefined): GpuHardwareHint {
  const s = (renderer || "").trim();
  if (!s) return "unknown";
  if (SOFTWARE_RE.test(s)) return "software";
  if (DISCRETE_RE.test(s)) return "discrete";
  if (INTEGRATED_RE.test(s)) return "integrated";
  return "unknown";
}

type AnyGl = WebGLRenderingContext | WebGL2RenderingContext;

function looksLikeGl(x: unknown): x is AnyGl {
  return (
    !!x &&
    typeof (x as any).getParameter === "function" &&
    typeof (x as any).getExtension === "function"
  );
}

/**
 * Locate the 3Dmol viewer's WebGL context. Private renderer fields are tried first; if a 3Dmol
 * upgrade renames them, the public canvas is asked for its context (getContext returns the
 * already-created context of the same type instead of creating a new one).
 */
export function findViewerGlContext(viewer: any): AnyGl | null {
  const candidates = [
    viewer?.renderer?.context,
    viewer?.renderer?._gl,
    viewer?.glrenderer?.context,
    viewer?.glrenderer?._gl,
  ];
  for (const c of candidates) {
    if (looksLikeGl(c)) return c;
  }
  let canvas: any = null;
  try {
    canvas = viewer?.getCanvas?.() ?? viewer?.container?.querySelector?.("canvas") ?? null;
  } catch {
    canvas = null;
  }
  if (!canvas || typeof canvas.getContext !== "function") return null;
  for (const kind of ["webgl2", "webgl", "experimental-webgl"]) {
    try {
      const ctx = canvas.getContext(kind);
      if (looksLikeGl(ctx)) return ctx;
    } catch {
      // a canvas already bound to another context type throws or returns null
    }
  }
  return null;
}

export function readGpuInfo(gl: AnyGl | null): GpuDiagnosticInfo | null {
  if (!gl) return null;
  try {
    const dbg = gl.getExtension("WEBGL_debug_renderer_info");
    const renderer = String(gl.getParameter(gl.RENDERER) || "Unknown");
    const vendor = String(gl.getParameter(gl.VENDOR) || "Unknown");
    const unmaskedRenderer = dbg
      ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || "") || null
      : null;
    const unmaskedVendor = dbg
      ? String(gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) || "") || null
      : null;
    const webglVersion = String(gl.getParameter(gl.VERSION) || "WebGL");
    const shadingLanguageVersion = String(gl.getParameter(gl.SHADING_LANGUAGE_VERSION) || "Unknown");
    const maxTex = Number(gl.getParameter(gl.MAX_TEXTURE_SIZE));
    const isWebGL2 =
      (typeof WebGL2RenderingContext !== "undefined" && gl instanceof WebGL2RenderingContext) ||
      /webgl\s*2/i.test(webglVersion);
    return {
      renderer,
      vendor,
      unmaskedRenderer,
      unmaskedVendor,
      webglVersion,
      shadingLanguageVersion,
      maxTextureSize: Number.isFinite(maxTex) ? maxTex : null,
      contextType: isWebGL2 ? "WebGL2" : "WebGL1",
      hardwareHint: classifyGpuRenderer(unmaskedRenderer || renderer),
    };
  } catch {
    return null;
  }
}
