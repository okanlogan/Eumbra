// Runs the pure-logic frontend self-tests under Node: `npm --prefix frontend test`.
// Each suite is bundled with esbuild (already a Vite dependency) and must return a "passed" string.
import { build } from "esbuild";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const suites = [
  ["src/lib/v030SelfTest.ts", "runV030SelfTest"],
  ["src/lib/v031SelfTest.ts", "runV031SelfTest"],
  ["src/lib/cartoonContinuitySelfTest.ts", "runCartoonContinuitySelfTest"],
];

const outDir = mkdtempSync(join(tmpdir(), "eumbra-selftest-"));
let failed = 0;
try {
  for (const [entry, fnName] of suites) {
    const outfile = join(outDir, `${fnName}.mjs`);
    await build({
      entryPoints: [join(here, "..", entry)],
      bundle: true,
      format: "esm",
      platform: "node",
      outfile,
      logLevel: "error",
    });
    try {
      const mod = await import(pathToFileURL(outfile).href);
      console.log(mod[fnName]());
    } catch (err) {
      failed += 1;
      console.error(`${entry} FAILED:\n${err instanceof Error ? err.message : err}`);
    }
  }
} finally {
  rmSync(outDir, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);
