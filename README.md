# Eumbra — Structural Bioinformatics Desktop Suite (`v0.3.0`)

![Version](https://img.shields.io/badge/version-v0.3.0-c68b59)
![License](https://img.shields.io/badge/license-MIT-10b981)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-0284c7)
![Python](https://img.shields.io/badge/python-3.11%2B-3776ab)
![Frontend](https://img.shields.io/badge/React%2018-TypeScript-38bdf8)

**Eumbra** is an open-source, standalone native desktop suite for structural bioinformatics built with `pywebview` (WebView2), `FastAPI`, `gemmi`, `Biopython`, `React`, `3Dmol.js`, and `Plotly.js`. It pairs **Fovea 3D** (an interactive molecular graphics & structure-editing workbench with script automation), **Fovea Plots** (a dedicated live-synced desktop plots window), and high-throughput multimeric structure benchmarking (`USalign`, Cα RMSD, Shrake–Rupley SASA) inside a refined Dark Espresso / Raw Umber workstation.

Repository: **https://github.com/okanlogan/Eumbra**

---

## Feature Highlights

### 1. Fovea 3D Workbench (`/`)
- **Multi-Object Loading & Fetching:** Open `.pdb`, `.ent`, `.cif`, `.mmcif`, `.gz`, `.sdf`, `.mol2`, `.pdbqt`, `.pqr`, `.gro`, and `.xyz` files via **File → Open Structure...**, drag-and-drop, or `fetch <PDB_ID | UniProt_ID>` directly from **RCSB PDB** and **AlphaFold DB**.
- **Molecular Styling & Presets:** Vibrant chain/element palettes (`48` categorized standard colors + custom runtime `set_color`), and one-click **`Cartoon`**, **`SecStruct`**, **`Surface (SES)`**, **`Atoms (VDW)`**, **`Sticks`**, and **`Publication`** presets.
- **5-State Kabsch–Sander Secondary Structure & Live 3D Axis Gizmo:** Vectorized backbone `N-H···O=C` hydrogen-bond assignment classifying **α-Helix (`H`)**, **3₁₀-Helix (`G`)**, **β-Sheet (`E`)**, **Turn (`T`)**, and **Coil (`C`)** (`By SecStruct (5-State)`) even on structures without `HELIX`/`SHEET` header records, paired with an RGB `X / Y / Z` orientation triad synced live to the 3D camera.
- **Non-Destructive Structure Editor & Alignment:** Clean up structures (`remove solvent`, `remove hydrogens`, `remove hetatm` preserving polymeric `MSE`, `keep standard AA`), delete/rename chains, crop or split chains into independent objects (`create`, `extract`, `split_chains`), step through **50-level unified Workbench Undo / Redo**, superpose multiple proteins in place with **BLOSUM62 + Kabsch Cα alignment** (`align`, `fit`, `rms`, `rms_cur`), and export clean `.pdb` or valid `.cif` files (`prepare_mmcif`).

### 2. `Eumbra >` Command Console & Script Runner
- **Context-Aware `Tab` Autocomplete:** Completes commands, loaded object names, named selections, representations, presets (`cartoon`, `secstruct`, `surface`, `atoms`, `sticks`, `publication`), and palette colors with longest-common-prefix expansion.
- **Rich Command Set & Chaining (`;`):** Supports `load`, `fetch`, `select`, `show`/`hide`/`as`, `color`/`colour` (with object prefixes `2I0F and chain A`, `2I0F/A`, and automatic `<obj>_chain_<X>` child extraction), `set_color`, `util.cbc`, `util.cnc`, `label`/`unlabel`, `align`/`fit`, `rms`/`rms_cur`, `dist`, `measure sasa`, `count_atoms`/`count_residues`, `create`/`extract`, `split_chains`, `delete all`, `reinitialize`, `undo`/`redo`, smooth SLERP/PCA `orient`/`zoom`/`center`/`reset`, `turn`/`move`/`rock`/`clip`/`get_view`/`set_view`, `alias`, `ramachandran`, `contactmap`, `profiles`, `png`, and `help <command>`.
- **3D Viewport Context Menu:** Compact Dark Espresso right-click menu (preserving right-click-drag zoom) for `Orient (Visible)`, `Zoom (Visible)`, `Reset View`, `Show All` / `Hide All`, `Background` (`Black` / `Espresso` / `White`), `Save PNG (High-Res)`, `Delete All`, and `Reinitialize`.
- **Script Execution (`.pml` / `.py` / `.tcl`):** Run `.pml` macros (`@macro.pml`), execute Python analysis scripts (`run script.py`) with `gemmi`, `numpy`, `Biopython`, `EUMBRA_ACTIVE_PATH`, `EUMBRA_SESSIONS`, and `active_structure` pre-injected, or dispatch `.tcl` / `.pml` files to external **VMD** / **PyMOL** installations.
- **Command Reference PDF:** Built-in 3-page A4 manual available from **Help → Command Reference (PDF)...** ([`docs/Eumbra_Command_Reference.pdf`](docs/Eumbra_Command_Reference.pdf)).

### 3. Dedicated Plots Window (`Eumbra — Fovea Plots`)
- Opens in a standalone resizable native window (`1180×820`) bidirectional-synced with **Fovea 3D** over `BroadcastChannel('eumbra-fovea-sync')`: clicking any Ramachandran point, Outlier tag, 3D histogram peak, Contact Map pair `(i, j)`, or Profile residue immediately highlights, measures (Å), and zooms to that residue in 3D.
- **Ramachandran Plot (`2D Scatter` | `3D Histogram`):** Strict `[-180°, 180°]` square domain with multi-basin `General` / `Glycine` / `Proline` / `Pre-Pro` contours **plus** an interactive `36×36` ($10^\circ \times 10^\circ$) **3D Surface Histogram**.
- **Contact Map / Distance Matrix:** `Cα` / `Cβ` (Gly → Cα fallback) interactive heatmap with `4–15 Å` cutoff slider, intra/inter-chain selectors, and automatic vectorized sparse mode for large complexes (`> 1,200` residues).
- **Residue Profiles:** Stacked **pLDDT (0–100)** / B-Factor top track (with AlphaFold confidence bands and `90` / `70` / `50` guides), Shrake–Rupley **SASA / RSA** bottom track, **5-state Secondary Structure** composition bar, and vertical dashed chain-boundary dividers.
- **1-Click `Export All PNGs` (3×):** Exports `<name>_ramachandran_2d.png`, `<name>_ramachandran_3d.png`, `<name>_contact_map.png`, and `<name>_profiles.png` at 3× resolution into a chosen folder (or zipped bundle in browser mode), alongside per-tab **PNG (3×)**, **SVG**, and **CSV** exports.

### 4. Multimeric Batch Benchmarking & Format Converter (`/batch`, `/converter`, `/tools`)
- **Batch Analysis:** Accepts ZIP archives, nested directories, or file pairs with case-insensitive PDB ID & AlphaFold (`fold_...`) pairing, computing **USalign** Complex & Per-Chain TM-score (with Hungarian monomer-TM fallback), BLOSUM62+Kabsch RMSD, Complex/Chain SASA, and half-BSA Interface SASA.
- **Clean Machine-Readable Exports:** Produces multi-sheet Excel (`.xlsx`) and `.csv` workbooks (`All_Data`, `Per_Chain`, `Category_Summary`, and per-category sheets) with pure numeric cells ready for downstream analysis.
- **Modular Plugin Registry:** Manage external binaries (`USalign`, `PyMOL`, `VMD`, `BLAST+`, `MUSCLE`, `Clustal Omega`, `HMMER`, `mkdssp`, `MODELLER`) from **Tool Manager**.

---

## Screenshots

![Eumbra — Fovea 3D Workbench](docs/screenshots/fovea_workbench.png)

| 2D Ramachandran | 3D Ramachandran Density |
| :---: | :---: |
| ![2D Ramachandran](docs/screenshots/ramachandran_2d.png) | ![3D Ramachandran](docs/screenshots/ramachandran_3d.png) |

| Contact Map (Distance Matrix) | Residue Profiles (B-Factor & SASA) |
| :---: | :---: |
| ![Contact Map](docs/screenshots/contact_map.png) | ![Residue Profiles](docs/screenshots/residue_profiles.png) |
---

## Quick Start

### Option A: Standalone Cross-Platform Releases (`v0.3.0`)
1. Download the archive for your OS from **[Eumbra Releases](https://github.com/okanlogan/Eumbra/releases)**:
   - **Windows (x64):** `Eumbra-v0.3.0-win64.zip` → extract and run **`Eumbra\Eumbra.exe`**
   - **Linux (x64):** `Eumbra-v0.3.0-linux-x64.tar.gz` → extract and run **`./Eumbra/Eumbra`**
   - **macOS (Apple Silicon):** `Eumbra-v0.3.0-macos-arm64.zip` → extract and open **`Eumbra.app`**
2. Runtime notes:
   - Windows 10/11 uses Microsoft Edge **WebView2 Runtime** (pre-installed on modern Windows).
   - User configuration, installed tools (`bin/`), and temporary workspaces are stored in `%APPDATA%\Eumbra` (Windows), `~/.local/share/Eumbra` (Linux), or `~/Library/Application Support/Eumbra` (macOS).

### Option B: Run from Source (Windows `packaging\eumbra.bat`)
Double-click **`packaging\eumbra.bat`** — it automatically creates `.venv`, installs Python dependencies from `requirements.txt`, builds `frontend/dist`, and launches Eumbra.

### Option C: Manual Development Setup
```powershell
# 1. Python environment (Python 3.11+)
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 2. Frontend production build
cd frontend
npm install
npm run build
cd ..

# 3. Launch Eumbra desktop app (add --dev when running Vite dev server on :5173)
python eumbra.py
```

### Build Standalone Binary & Release Archive
```powershell
python packaging/build.py
```
This regenerates `docs/Eumbra_Command_Reference.pdf`, builds `frontend/dist`, runs PyInstaller (`packaging/eumbra.spec`), outputs `dist/Eumbra/`, and packages the OS release archive under `release/` (`Eumbra-v0.3.0-win64.zip`, `Eumbra-v0.3.0-linux-x64.tar.gz`, or `Eumbra-v0.3.0-macos-arm64.zip`).

---

## Architecture & Repository Layout

```text
Eumbra/
├── backend/
│   ├── app.py                  # FastAPI factory, health check & SPA static mount
│   ├── config.py               # App version (v0.3.0), frozen _MEIPASS & data paths
│   ├── api/                    # REST routers: editor, analysis, scripts, batch, viewer, fetch, convert, export, help_docs, tools
│   ├── core/                   # structure_io, editor, plots, pdf_manual, matcher, analyzer, jobs, export
│   ├── engines/                # USalign, RMSD, SASA, PyMOL, VMD & external bioinformatics plugins
│   └── tests/                  # pytest test suites (unit, API, editor, plots, scripts, PDF, optional benchmarks)
├── frontend/                   # React 18 + Vite + TypeScript + Tailwind v4 + 3Dmol.js + Plotly.js
├── docs/
│   ├── Eumbra_Command_Reference.pdf   # 3-page A4 console & syntax reference
│   └── screenshots/            # Release screenshots
├── packaging/
│   ├── build.py                # Automated build + release archive packager
│   ├── eumbra.spec             # PyInstaller onedir specification
│   └── eumbra.bat              # Windows one-click source launcher
├── bin/                        # Optional bundled/local tool binaries (USalign.exe)
├── eumbra.py                   # Multi-window pywebview + FastAPI launcher & --smoke harness
├── CITATION.cff                # Software citation metadata (CFF 1.2.0)
├── CHANGELOG.md                # Release history
├── CONTRIBUTING.md             # Developer setup & contribution guide
├── requirements.txt            # Python runtime & packaging dependencies
└── LICENSE                     # MIT License
```

---

## Verification & Testing

```powershell
# Run automated backend API, editor, plots, scripts & PDF tests
.venv\Scripts\python -m pytest backend/tests -q

# Run headless/desktop GUI multi-window smoke verification
.venv\Scripts\python eumbra.py --smoke

# Or test the compiled frozen binary directly
.\dist\Eumbra\Eumbra.exe --smoke
```

*(Benchmark tests requiring the optional local `sample_data/Part III.zip` archive automatically skip via `pytest.mark.skipif` on clean clones where `sample_data/` is absent.)*

---

## License

Released under the [MIT License](LICENSE).
