import {
  canExportPlot, choosePlotSession, contactScope, CONTOUR_NOTE, CONTACT_CUTOFF,
  hasProfileRows, nextContactCutoff, PlotRequests, profileTrack, RSA_MAX,
  plotCacheKeys, plotLifetime, plotSizeChanged,
} from "./plotsStability";
import { parseCommand } from "./commands";

function check(condition: boolean, message: string) {
  if (!condition) throw new Error("Plots stability: " + message);
}

const a = { session_id: "A", editable: true };
const b = { session_id: "B", editable: true };
check(choosePlotSession([a, b], "B") === "B", "live selection wins over first session");
check(choosePlotSession([b], "B") === "B", "inactive deletion preserves B");
check(choosePlotSession([b], "A") === "B", "deleted A falls back to B");
check(choosePlotSession([], "A") === "", "last object clears plots");

const gate = new PlotRequests();
const pendingA = gate.begin("A");
const pendingB = gate.begin("B");
check(!pendingA(a) && pendingB(b), "late A cannot replace B");
const revisionB = gate.begin("B");
check(!pendingB(b) && revisionB(b), "same-ID revision invalidates old data");
const newCutoff = gate.begin("B");
check(!revisionB(b) && !newCutoff(a), "parameter change and response identity");
check(newCutoff(b, b, b) && !newCutoff(b, a, b), "bundle has one session");
gate.invalidate();
check(!newCutoff(b, b, b), "cancel pending exports on cleanup");
check(!canExportPlot(true, false, true) && !canExportPlot(false, true, true)
  && !canExportPlot(false, false, false) && canExportPlot(false, false, true), "export gate");

for (const cutoff of [CONTACT_CUTOFF.min, CONTACT_CUTOFF.max]) {
  const cmd = parseCommand("contactmap " + cutoff);
  check(cmd.type === "open_plot" && cmd.cutoff === cutoff, "console accepts slider endpoints");
}
check(CONTACT_CUTOFF.min === 2 && CONTACT_CUTOFF.max === 30, "2–30 Å slider");
const command = parseCommand("contactmap 20");
if (command.type !== "open_plot") throw new Error("Expected contact map command");
const commanded = nextContactCutoff(8, command.cutoff);
const dragged = nextContactCutoff(commanded, 8);
check(commanded === 20 && dragged === 8 && nextContactCutoff(dragged, undefined) === 8,
  "a slider change survives sync without an explicit cutoff");
check(nextContactCutoff(dragged, command.cutoff) === 20, "repeat command after slider override");
check(contactScope("", "B") === "All vs B" && contactScope("B", "B") === "Chain B", "rectangular scope");
const chains = [{chain: "A"}, {chain: "A"}, {chain: "B"}, {chain: "C"}];
check(JSON.stringify(profileTrack(chains, [1, 2, 3, 4])) === "[1,2,null,3,null,4]", "gap indexing");
check(JSON.stringify(profileTrack(chains, ["a", "b", "c", "d"])) === '["a","b",null,"c",null,"d"]', "aligned hover labels");
check(!hasProfileRows({ residues: [] }) && hasProfileRows({ residues: chains }), "empty profile");
check(RSA_MAX === 1.5 && CONTOUR_NOTE === "Contour model: Eumbra approximate", "profile and contour labels");

const keys = plotCacheKeys("A", 1, 0, 0, "CA", "A", "B", 8);
const revisit = plotCacheKeys("A", 1, 0, 0, "CA", "A", "B", 8);
check(keys.structure === revisit.structure && keys.contacts === revisit.contacts, "revisit cached tabs");
const changed = plotCacheKeys("A", 1, 0, 0, "CB", "A", "B", 8);
check(keys.structure === changed.structure && keys.contacts !== changed.contacts, "only contacts depend on atom");
for (const invalid of [
  plotCacheKeys("B", 1, 0, 0, "CA", "A", "B", 8),
  plotCacheKeys("A", 2, 0, 0, "CA", "A", "B", 8),
  plotCacheKeys("A", 1, 1, 0, "CA", "A", "B", 8),
  plotCacheKeys("A", 1, 0, 1, "CA", "A", "B", 8),
]) check(keys.structure !== invalid.structure && keys.contacts !== invalid.contacts, "invalidate all stale tabs");
check(!plotSizeChanged(0, 0, 800, 600) && !plotSizeChanged(800, 600, 800, 600)
  && plotSizeChanged(900, 600, 800, 600), "resize only visible changed charts");
let purges = 0;
const mounted = plotLifetime(() => purges++);
check(mounted.settled() && purges === 0, "live render can attach listeners");
mounted.dispose();
mounted.dispose();
check(purges === 1, "unmount releases an initialized chart once");
const abandoned = plotLifetime(() => purges++);
abandoned.dispose();
check(purges === 2, "pending plot is released during replacement");
check(!abandoned.settled() && purges === 3, "late initialization is purged, never attached");
