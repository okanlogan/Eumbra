import { HashRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import Layout from "./components/Layout";
import BatchAnalysisPage from "./pages/BatchAnalysisPage";
import ConsolePopoutPage from "./pages/ConsolePopoutPage";
import ConverterPage from "./pages/ConverterPage";
import PlaceholderPage from "./pages/PlaceholderPage";
import PlotsWindowPage from "./pages/PlotsWindowPage";
import ToolManagerPage from "./pages/ToolManagerPage";

function ViewerRedirect() {
  const { search } = useLocation();
  return <Navigate to={`/${search}`} replace />;
}

export default function App() {
  const isConsolePopout =
    typeof window !== "undefined" &&
    new URLSearchParams(window.location.search).get("popout") === "console";

  if (isConsolePopout) {
    return <ConsolePopoutPage />;
  }

  return (
    <HashRouter>
      <Routes>
        <Route path="plots" element={<PlotsWindowPage />} />
        <Route path="console" element={<ConsolePopoutPage />} />
        <Route element={<Layout />}>
          <Route index element={null} />
          <Route path="batch" element={<BatchAnalysisPage />} />
          <Route path="viewer" element={<ViewerRedirect />} />
          <Route path="converter" element={<ConverterPage />} />
          <Route path="tools" element={<ToolManagerPage />} />
          <Route
            path="sequence"
            element={
              <PlaceholderPage
                title="Sequence & MSA Workbench"
                phase="Phase 2"
                subtitle="Integrated sequence extraction, homolog search, and multiple sequence alignment linked directly to 3D structural views."
                plannedFeatures={[
                  {
                    name: "BLAST+ & PSI-BLAST",
                    detail: "Search sequence databases and retrieve structural templates directly from PDB/UniProt.",
                  },
                  {
                    name: "MUSCLE & Clustal Omega",
                    detail: "Interactive MSA editor synchronized with 3D residue highlighting and conservation scoring.",
                  },
                  {
                    name: "HMMER Domain Annotation",
                    detail: "Profile HMM domain scanning across aligned chains and complexes.",
                  },
                  {
                    name: "mkdssp Secondary Structure",
                    detail: "Automated helix/sheet assignment mapped onto sequence alignments.",
                  },
                ]}
              />
            }
          />
          <Route
            path="md"
            element={
              <PlaceholderPage
                title="MD & Trajectory Modeling"
                phase="Phase 2 / 3"
                subtitle="Molecular dynamics trajectory playback, RMSD/RMSF analysis, and comparative homology modeling."
                plannedFeatures={[
                  {
                    name: "Trajectory Loader (.psf / .dcd / .xtc)",
                    detail: "Load topologies and coordinate trajectories with interactive frame scrubbing in 3D.",
                  },
                  {
                    name: "VMD TCL Automation",
                    detail: "Per-residue RMSF, hydrogen-bond occupancy, and salt-bridge persistence across trajectories.",
                  },
                  {
                    name: "MODELLER Integration",
                    detail: "Loop refinement and multi-template comparative modeling from MSA alignments.",
                  },
                  {
                    name: "Interactive Command Console",
                    detail: "Direct scripting (`sele`, `remove solvent`, `align`) inside the Fovea 3D viewer.",
                  },
                ]}
              />
            }
          />
        </Route>
      </Routes>
    </HashRouter>
  );
}
