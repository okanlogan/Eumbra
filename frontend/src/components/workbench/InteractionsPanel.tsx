import { memo, useMemo, useState } from "react";
import { Download } from "lucide-react";
import { exportChartToPath } from "../../lib/api";
import { atomLabel, bridgeBasis, BRIDGE_GEOMETRIES, CHARGE_STATES, clashBasis, clashCaveats, clashMethodLabel, formatCount, formatInteractionSummary, hbondBasis, HBOND_METHODS, interactionCsv, INTERACTION_LIMIT } from "../../lib/interactions";
import { measurementLabel, measurementObjectIds, type DistanceMeasurement, type MeasureKind } from "../../lib/measurements";
import { nativeSaveFile, triggerBlobDownload } from "../../lib/native";
import type { ResultSet, WorkbenchAnalysis } from "../../lib/useWorkbenchAnalysis";
import type { InteractionKind, InteractionOptions, InteractionPair } from "../../types/api";
import "./InteractionsPanel.css";

const categories = {
  hbonds: { title: "H-Bonds", color: "#67e8f9" },
  clashes: { title: "Clashes", color: "#ff7485" },
  saltbridges: { title: "Salt Bridges", color: "#fbb452" },
};
const kinds = Object.keys(categories) as InteractionKind[];
const modes: MeasureKind[] = ["distance", "angle", "dihedral"];
const PAGE_SIZE = 60;

type Props = {
  analysis: WorkbenchAnalysis;
  measurements: DistanceMeasurement[];
  activeId: string;
  activeEditable?: boolean;
  activeFormat?: string;
  measuring: boolean;
  onStart: (kind: MeasureKind) => void;
};

async function download(result: ResultSet) {
  const name = result.kind + ".csv";
  const path = await nativeSaveFile(name, ["CSV Table (*.csv)"]);
  if (path === null || path === "") return;
  const csv = interactionCsv(result.kind, result.pairs, result.summary);
  if (path === undefined) triggerBlobDownload(new Blob([csv], { type: "text/csv;charset=utf-8" }), name);
  else await exportChartToPath("data:text/csv;charset=utf-8," + encodeURIComponent(csv), path);
}

function Options({ analysis, result }: { analysis: WorkbenchAnalysis; result?: ResultSet }) {
  const type = analysis.selected;
  const opts = result?.options || {};
  const [allAtom, setAllAtom] = useState(opts.method === "all_atom");
  return (
    <details className="ia-settings">
      <summary>Selections &amp; cutoffs</summary>
      <form onSubmit={e => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        const one = String(data.get("one") || "").trim();
        const two = String(data.get("two") || "").trim();
        const selections = two ? [one || "all", two] : one ? [one] : [];
        const options: InteractionOptions = { inter_chain: data.has("inter_chain") };
        if (type === "clashes") {
          options.overlap = Number(data.get("overlap"));
          options.method = allAtom ? "all_atom" : "heavy";
          if (allAtom) {
            options.hydrogens = data.has("keep_hydrogens") ? "keep" : "rebuild";
            options.flips = data.has("flips");
            options.nuclear = data.has("nuclear");
          } else {
            options.exclude_14 = data.has("exclude_14");
          }
        } else {
          options.cutoff = Number(data.get("cutoff"));
          if (type === "hbonds") {
            options.angle = Number(data.get("angle"));
            options.h_distance = Number(data.get("h_distance"));
            options.acceptor_angle = Number(data.get("acceptor_angle"));
            options.exclude_14 = data.has("exclude_14");
            options.include_unverified = data.has("include_unverified");
          } else {
            options.include_his = data.has("include_his");
            options.include_unverified = data.has("include_unverified");
          }
        }
        void analysis.run(type, selections, options).catch(analysis.report);
      }}>
        <input name="one" aria-label="First selection" placeholder="First selection · all" defaultValue={result?.selections[0]} />
        <input name="two" aria-label="Second selection" placeholder="Second selection · optional" defaultValue={result?.selections[1]} />
        {type === "clashes" ? <>
          <label><input type="radio" name="method" checked={!allAtom} onChange={() => setAllAtom(false)}/>Heavy atoms, no Clashscore</label>
          <label title="Hydrogens from Reduce, contacts from Probe. Install both in the Tool Manager">
            <input type="radio" name="method" checked={allAtom} onChange={() => setAllAtom(true)}/>All atoms, MolProbity Clashscore</label>
          <label>Min. overlap (Å)<input required name="overlap" type="number" min={allAtom ? "0.4" : "0"} step="any" defaultValue={opts.overlap ?? 0.4}/></label>
          {allAtom ? <>
            <label title="By default the hydrogens of the file are replaced for the calculation, as MolProbity does">
              <input type="checkbox" name="keep_hydrogens" defaultChecked={opts.hydrogens === "keep"}/>Keep hydrogens of the file</label>
            <label title="For the calculation only. The structure is not changed">
              <input type="checkbox" name="flips" defaultChecked={opts.flips}/>Allow Asn/Gln/His flips</label>
            <label title="Radii and bond lengths for neutron structures">
              <input type="checkbox" name="nuclear" defaultChecked={opts.nuclear}/>Nuclear hydrogen positions</label>
          </> : <label><input type="checkbox" name="exclude_14" defaultChecked={opts.exclude_14 ?? true}/>Exclude 1–4 pairs</label>}
        </> : <>
          <label>Max. distance (Å)<input required name="cutoff" type="number" min="0.0001" step="any" defaultValue={opts.cutoff ?? (type === "hbonds" ? 3.5 : 4)}/></label>
          {type === "hbonds" ? <>
            <label>Min. D–H···A (°)<input required name="angle" type="number" min="0" max="180" step="any" defaultValue={opts.angle ?? 120}/></label>
            <label>Max. H···A (Å)<input required name="h_distance" type="number" min="0.0001" step="any" defaultValue={opts.h_distance ?? 2.5}/></label>
            <label>Min. H···A–X (°)<input required name="acceptor_angle" type="number" min="0" max="180" step="any" defaultValue={opts.acceptor_angle ?? 90}/></label>
            <label title="Ligands and residues whose donors and acceptors are not established">
              <input type="checkbox" name="include_unverified" defaultChecked={opts.include_unverified}/>Include unknown chemistry</label>
            <label><input type="checkbox" name="exclude_14" defaultChecked={opts.exclude_14 ?? true}/>Exclude 1–4 pairs</label>
          </> : <>
            <label title="Histidines whose hydrogens or name show a positive charge are always listed">
              <input type="checkbox" name="include_his" defaultChecked={opts.include_his}/>Include uncertain histidine</label>
            <label title="N-termini and ligand groups whose charge is not established">
              <input type="checkbox" name="include_unverified" defaultChecked={opts.include_unverified}/>Include uncertain termini and ligands</label>
          </>}
        </>}
        <label><input type="checkbox" name="inter_chain" defaultChecked={opts.inter_chain}/>Inter-chain only</label>
        <button disabled={analysis.busy(type)}>Run {categories[type].title}</button>
      </form>
    </details>
  );
}

function Results({ result, analysis }: { result: ResultSet; analysis: WorkbenchAnalysis }) {
  const { pairs, kind } = result;
  type Column = "a" | "b" | "distance" | "angle" | "method" | "overlap" | "centroid_distance" | "geometry" | "state";
  const [sort, setSort] = useState<Column>(kind === "clashes" ? "overlap" : "distance");
  const [desc, setDesc] = useState(kind === "clashes");
  const [page, setPage] = useState(0);
  const size = Math.ceil(pairs.length / PAGE_SIZE);
  const currentPage = Math.min(page, Math.max(0, size - 1));
  const sorted = useMemo(() => {
    const direction = desc ? -1 : 1;
    return [...pairs].sort((p, q) => {
      if (sort === "a" || sort === "b") return direction * atomLabel(p[sort]).localeCompare(atomLabel(q[sort]));
      if (sort === "method" || sort === "geometry" || sort === "state") {
        return direction * (p[sort] ?? "").localeCompare(q[sort] ?? "");
      }
      const x = p[sort], y = q[sort];
      return x == null ? (y == null ? 0 : 1) : y == null ? -1 : direction * (x - y);
    });
  }, [pairs, sort, desc]);
  const header = (key: Column, title: string) => (
    <th aria-sort={sort === key ? (desc ? "descending" : "ascending") : "none"}>
      <button onClick={() => { setSort(key); setDesc(key === sort ? !desc : key === "overlap"); setPage(0); }}>
        {title}{sort === key ? (desc ? " ↓" : " ↑") : ""}
      </button>
    </th>
  );
  const names = kind === "hbonds" ? ["Donor", "Acceptor"] : kind === "clashes" ? ["Atom 1", "Atom 2"] : ["Acidic", "Basic"];
  const inspect = (pair: InteractionPair) => analysis.inspect({ kind, pair });
  return <>
    <div className="ia-row">
      <strong>{formatCount(pairs.length)} pairs</strong>
      <button className="inline-flex items-center gap-1" disabled={!pairs.length} onClick={() => void download(result).catch(analysis.report)}><Download className="h-3 w-3" aria-hidden="true" />CSV</button>
      <button onClick={() => void analysis.run(kind, [], {}, true)}>Clear</button>
    </div>
    {(!!pairs.length || !!result.summary?.unverified_hidden || !!result.summary?.his_hidden) && <p>{formatInteractionSummary(kind, pairs, result.summary)}</p>}
    {kind === "clashes" && result.summary?.method && <div data-testid="clash-method">
      <p><strong>{result.summary.clashscore != null ? `Clashscore ${result.summary.clashscore.toFixed(2)}` : "No Clashscore"}</strong> · {clashMethodLabel(result.summary)}</p>
      {clashCaveats(result.summary).map(note => <p key={note} className={result.summary?.fallback_code && note.startsWith("All-atom") ? "ia-severe" : ""}>{note}</p>)}
      {result.summary.tools && <p>{Object.values(result.summary.tools).join(" · ")}</p>}
    </div>}
    {kind === "hbonds" && <p>* calculated from a hydrogen that is not in the file. — candidate: hydrogen position unknown. Candidate and unverified rows are not confirmed bonds and are grey in 3D. † rests on an assumption, shown when you hover over the row.</p>}
    {kind === "saltbridges" && <p>One row per pair of charged groups, measured between the nearest N and O. Center Å: distance between the centroids of the charged atoms. Ambiguous and unverified rows are not confirmed bridges and are grey in 3D. † has a note, shown when you hover over the row.</p>}
    {size > 1 && <div className="ia-row">
      <button disabled={!currentPage} onClick={() => setPage(currentPage - 1)}>Previous</button>
      <span>{currentPage + 1} / {size}</span>
      <button disabled={currentPage + 1 >= size} onClick={() => setPage(currentPage + 1)}>Next</button>
    </div>}
    {!!pairs.length && <div className="ia-table">
      <table>
        <thead><tr>
          {header("a", names[0])}{header("b", names[1])}{header("distance", "Å")}
          {kind === "hbonds" && header("angle", "°")}
          {kind === "hbonds" && header("method", "Basis")}
          {kind === "clashes" && header("overlap", "Overlap Å")}
          {kind === "saltbridges" && <>{header("centroid_distance", "Center Å")}{header("geometry", "Type")}{header("state", "Charges")}</>}
        </tr></thead>
        <tbody>{sorted.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE).map((pair, i) => (
          <tr key={i} tabIndex={0} aria-selected={analysis.focused?.pair === pair}
            title={kind === "hbonds" ? hbondBasis(pair) : kind === "saltbridges" ? bridgeBasis(pair) : clashBasis(pair)} onClick={() => inspect(pair)}
            onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inspect(pair); } }}>
            <td>{atomLabel(pair.a)}</td><td>{atomLabel(pair.b)}</td><td>{pair.distance.toFixed(2)}</td>
            {kind === "hbonds" && <td>{pair.angle?.toFixed(1) ?? "—"}{pair.method === "calculated" && "*"}</td>}
            {kind === "hbonds" && <td>{pair.method && HBOND_METHODS[pair.method].label.replace(" H", "")}{!!pair.assumptions?.length && " †"}</td>}
            {kind === "clashes" && <td className={pair.severity === "severe" ? "ia-severe" : ""}>{pair.overlap?.toFixed(2)}{!!pair.assumptions?.length && " †"}</td>}
            {kind === "saltbridges" && <>
              <td>{pair.centroid_distance?.toFixed(2) ?? "—"}</td>
              <td>{pair.geometry ? BRIDGE_GEOMETRIES[pair.geometry].label : "—"}</td>
              <td>{pair.state && CHARGE_STATES[pair.state].label}{!!pair.assumptions?.length && " †"}</td>
            </>}
          </tr>
        ))}</tbody>
      </table>
    </div>}
  </>;
}

function MassInertiaSection({
  analysis,
  activeId,
  activeEditable,
  activeFormat,
}: {
  analysis: WorkbenchAnalysis;
  activeId: string;
  activeEditable: boolean;
  activeFormat?: string;
}) {
  const [expr, setExpr] = useState("");
  const [includeSolvent, setIncludeSolvent] = useState(false);
  const [includeHetero, setIncludeHetero] = useState(false);
  const res = analysis.massProps?.data;
  const fmt = (activeFormat || "view-only").toUpperCase();
  return (
    <details className="ia-settings" open={Boolean(res)}>
      <summary>Mass, Rg &amp; Inertia</summary>
      {!activeId ? (
        <p>Load a structure first.</p>
      ) : !activeEditable ? (
        <p data-testid="inertia-unsupported-notice">
          Unavailable for view-only {fmt} structures without backend atom records. Load a PDB or mmCIF structure.
        </p>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void analysis
              .inertia(expr.trim() || "all", {
                include_solvent: includeSolvent,
                include_hetero: includeHetero,
              })
              .catch(analysis.report);
          }}
        >
          <input
            aria-label="Mass properties selection"
            placeholder="Selection · all"
            value={expr}
            onChange={(e) => setExpr(e.target.value)}
          />
          <label>
            <input
              type="checkbox"
              checked={includeSolvent}
              onChange={(e) => setIncludeSolvent(e.target.checked)}
            />
            Include solvent
          </label>
          <label>
            <input
              type="checkbox"
              checked={includeHetero}
              onChange={(e) => setIncludeHetero(e.target.checked)}
            />
            Include hetero
          </label>
          <button type="submit" disabled={analysis.massPropsBusy} data-testid="inertia-run-btn">
            {analysis.massPropsBusy ? "Computing…" : "Compute CoM / Rg / Inertia"}
          </button>
        </form>
      )}
      {res && (
        <div className="mt-1.5 space-y-0.5 font-mono text-[10px]" data-testid="inertia-summary">
          <div>
            {res.mass_weighted ? "CoM" : "Centroid"}: ({res.center_of_mass.map((v) => v.toFixed(2)).join(", ")}) Å
          </div>
          <div>Rg: {res.rg.toFixed(2)} Å</div>
          <div>
            {res.mass_weighted && res.total_mass != null
              ? `Mass: ${res.total_mass.toFixed(1)} ${res.mass_unit}`
              : `Geometric fallback (${res.unknown_mass_count} unknown mass)`}
          </div>
          <div>
            Atoms: {formatCount(res.atom_count)}
            {(res.excluded_solvent > 0 || res.excluded_hetero > 0) &&
              ` (−${res.excluded_solvent} solv, −${res.excluded_hetero} het)`}
          </div>
          <div title={res.principal_axes.map((ax, i) => `e${i + 1}=(${ax.map((v) => v.toFixed(3)).join(", ")})`).join("  ")}>
            I₁–I₃: [{res.principal_moments.map((v) => v.toFixed(1)).join(", ")}] {res.inertia_unit}
          </div>
        </div>
      )}
    </details>
  );
}

function InteractionsPanel({ analysis, measurements, activeId, activeEditable = true, activeFormat, measuring, onStart }: Props) {
  const { current, selected, commit } = analysis;
  const result = current.find(r => r.kind === selected);
  const local = measurements.filter(m => {
    const ids = measurementObjectIds(m);
    return !ids.length || ids.includes(activeId);
  });
  return <section className="ia-panel" aria-label="Interactions and measurements">
    <div className="ia-row">
      <h3>Measurements</h3>
      {!!local.length && <button onClick={() => {
        analysis.cancelMeasurement();
        commit(measurements.filter(m => !local.includes(m)), "Clear measurements");
      }}>Clear all</button>}
    </div>
    <div className="ia-row ia-modes">
      {modes.map(mode => <button key={mode} disabled={!activeId} aria-pressed={measuring && analysis.kind === mode}
        onClick={() => onStart(mode)}>{mode}</button>)}
    </div>
    {measuring && <p role="status">Pick atom {(analysis.pending?.length || 0) + 1} of {modes.indexOf(analysis.kind) + 2} · Esc cancels</p>}
    <div className="ia-measures">{local.map((m, i) => (
      <div className="ia-row" key={i}>
        <label title={[m.a, m.b, m.c, m.d].filter(Boolean).map(p => p?.label).join(" → ")}>
          <input type="checkbox" checked={m.visible !== false} onChange={() =>
            commit(measurements.map(item => item === m ? { ...item, visible: item.visible === false } : item), "Toggle measurement")}/>
          {measurementLabel(m)}
        </label>
        <button aria-label="Remove measurement" onClick={() =>
          commit(measurements.filter(item => item !== m), "Remove measurement")}>×</button>
      </div>
    ))}</div>
    <h3>Interactions</h3>
    {kinds.map(k => {
      const layer = current.find(r => r.kind === k);
      return <div className="ia-row ia-layer" key={k}>
        <input type="checkbox" aria-label={"Show " + categories[k].title} checked={!!layer?.visible}
          disabled={!activeId || analysis.busy(k)} onChange={() => layer ? analysis.toggle(k) :
            void analysis.run(k, [], {}).catch(analysis.report)} />
        <button aria-pressed={selected === k} onClick={() => analysis.setSelected(k)}>
          <span className="studio-legend-glyph" style={{ color: categories[k].color }}>┄</span> {categories[k].title}
          <span>{analysis.busy(k) ? "…" : layer && formatCount(layer.pairs.length)}</span>
        </button>
      </div>;
    })}
    {analysis.total > INTERACTION_LIMIT && <p role="status">
      Showing {INTERACTION_LIMIT} of {formatCount(analysis.total)} pairs in 3D, ranked by overlap or proximity. Tables and CSV include all pairs.
    </p>}
    {analysis.error && <p className="ia-severe" role="alert">{analysis.error}</p>}
    {activeId ? <>
      <Options key={JSON.stringify([selected, result?.selections, result?.options])} analysis={analysis} result={result}/>
      {result && <Results key={selected} analysis={analysis} result={result}/>}
      <MassInertiaSection
        analysis={analysis}
        activeId={activeId}
        activeEditable={activeEditable}
        activeFormat={activeFormat}
      />
    </> : <p>Load a structure to start measuring.</p>}
  </section>;
}

export default memo(InteractionsPanel);
