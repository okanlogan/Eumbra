# Eumbra — Structural Bioinformatics Desktop Suite (`v0.3.6`)

![Version](https://img.shields.io/badge/version-v0.3.6-c68b59)
![License](https://img.shields.io/badge/license-MIT-10b981)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-0284c7)
![Python](https://img.shields.io/badge/python-3.11%2B-3776ab)
![Frontend](https://img.shields.io/badge/React%2018-TypeScript-38bdf8)

**Eumbra** is an open-source, standalone native desktop suite for structural bioinformatics built with `pywebview` (WebView2), `FastAPI`, `gemmi`, `Biopython`, `React`, `3Dmol.js`, and `Plotly.js`. It pairs **Fovea 3D** (an interactive molecular graphics & structure-editing workbench with script automation), **Fovea Plots** (a dedicated live-synced desktop plots window), a **Universal 12-Format Batch Converter**, and high-throughput multimeric structure benchmarking (`USalign`, Float64 Kabsch RMSD, Cα-lDDT, Shrake–Rupley SASA) inside a refined Dark Espresso / Raw Umber workstation.

Repository: **https://github.com/okanlogan/Eumbra**

---

## Feature Highlights

### What's New in `v0.3.6`
- **Native Translucent Pop-Out Console:** Detach `Eumbra >` into a true OS window (`Eumbra — Console`) with subtle dark translucency, a `📌` **Always on Top** pin toggle, persistent geometry, live `BroadcastChannel` sync, and non-blocking Windows UI-thread / deadlock fixes.
- **Universal 12-Format Batch Converter:** Convert across `.pdb`, `.cif`, `.mmcif`, `.bcif`, `.xml` (PDBML), `.mol2`, `.sdf`, `.mol`, `.pdbqt`, `.pqr`, `.gro`, and `.xyz` (including `.gz` inputs) with pre-write round-trip atom/coordinate/charge validation.
- **Redesigned Structural Benchmark UI:** Streamlined preview-and-run workflow with selectable metric groups, nested archive inspection, live cancellation, and clearer KPI & divergence cards.
- **Zero-Dependency Built-In RMSD & SASA Engines:** Always-available native Float64 Kabsch RMSD and Shrake–Rupley SASA computations without local PyMOL/VMD engine overrides.
- **Experimental B-Factor (Thermal) Mode & `Ligand` Preset:** Color experimental structures by crystallographic **B-Factor (Thermal)** alongside AlphaFold **pLDDT**, or apply the one-click **`Ligand`** preset (protein cartoon, vibrant ball-and-stick ligands, and `4.5 Å` binding-pocket sticks), plus selection-scoped `save <path> [, <sele>]`, `pwd`, and `ligand`/`organic` selectors.
- **Damped Flick Spin & `SEQ: Chains` Fixes:** Flick-to-spin scales naturally with pointer speed and smoothly decelerates with exponential friction (~2–4 s), `SEQ: Chains` chips toggle on/off by plain click, and split polymer/HETATM chain IDs (e.g., `6PYU`) deduplicate cleanly.

### 1. Fovea 3D Workbench (`/`)
- **Multi-Object Loading & Fetching:** Open `.pdb`, `.ent`, `.pdb1`–`.pdb9` biological assemblies, `.cif`, `.mmcif`, BinaryCIF (`.bcif`), PDBML (`.xml`), gzip-compressed variants (`.gz`), `.sdf`, `.mol2`, `.pdbqt`, `.pqr`, `.gro`, and `.xyz` files via **File → Open Structure...**, drag-and-drop, or the Fovea 3D **Fetch** bar & console (`fetch <PDB_ID | UniProt_ID>`) supporting **RCSB PDB** (Biological Assembly 1 or Asymmetric Unit) and **AlphaFold DB** (model `.cif` + PAE `.json`).
- **AlphaFold Confidence, Thermal B-Factor & Per-Residue Tools:** One-click **pLDDT Color** toggle with standard AlphaFold confidence palette (`>90`, `70–90`, `50–70`, `<50`), viewport legend, mean pLDDT overlay, and an experimental-structure safeguard; dedicated **B-Factor (Thermal)** coloring for X-ray/Cryo-EM models; interactive 2D **PAE Heatmap** (`AF2`/`ColabFold`/`AF3` `.json`) alongside 3D; and an interactive **Per-Residue Cα Deviation** line plot whose points zoom directly to that residue in 3D.
- **Molecular Styling & Presets:** Vibrant chain/element palettes (`48` categorized standard colors + custom runtime `set_color`), and one-click **`Cartoon`**, **`SecStruct`**, **`Surface (SES)`**, **`Atoms (VDW)`**, **`Sticks`**, **`Ligand`**, and **`Publication`** presets.
- **5-State Kabsch–Sander Secondary Structure & Live 3D Axis Gizmo:** Vectorized backbone `N-H···O=C` hydrogen-bond assignment classifying **α-Helix (`H`)**, **3₁₀-Helix (`G`)**, **β-Sheet (`E`)**, **Turn (`T`)**, and **Coil (`C`)** (`By SecStruct (5-State)`) even on structures without `HELIX`/`SHEET` header records, paired with a depth-shaded Canvas 3D `X / Y / Z` orientation triad and damped Flick Spin inertia.
- **Non-Destructive Structure Editor & Alignment:** Clean up structures (`remove solvent`, `remove hydrogens`, `remove hetatm` preserving polymeric `MSE`, `keep standard AA`), delete/atomically rename & swap chains (`A ↔ B`, cycles), toggle chains or residues directly from the deduplicated `SEQ` top strip, crop or split chains into independent objects (`create`, `extract`, `split_chains`), step through **50-level unified Workbench Undo / Redo**, superpose multiple proteins in place with **BLOSUM62 + Kabsch Cα alignment** (`align`, `fit`, `rms`, `rms_cur`), and export clean `.pdb` or valid `.cif` files (`prepare_mmcif`).

### 2. `Eumbra >` Command Console & Script Runner
- **Native Translucent Pop-Out Window:** Undock the console into an independent OS window (`Eumbra — Console`) supporting multi-monitor placement, native Windows Snap, `📌` **Always on Top**, one-click **Dock**, persistent geometry, and live `BroadcastChannel` synchronization.
- **Context-Aware `Tab` Autocomplete:** Completes commands, loaded object names, named selections, representations, presets (`cartoon`, `secstruct`, `surface`, `atoms`, `sticks`, `ligand`, `publication`), and palette colors with longest-common-prefix expansion.
- **Rich Command Set & Chaining (`;`):** Supports `load`, `fetch`, `save <path> [, <sele>]`, `pwd`, `select` (including `ligand` / `organic` selectors), `show`/`hide`/`as`, `color`/`colour` (with object prefixes `2I0F and chain A`, `2I0F/A`, and automatic `<obj>_chain_<X>` child extraction), `set_color`, `util.cbc`, `util.cnc`, `label`/`unlabel`, `align`/`fit`, `rms`/`rms_cur`, `dist`, `measure sasa`, `count_atoms`/`count_residues`, `create`/`extract`, `split_chains`, `delete all`, `reinitialize`, `undo`/`redo`, smooth SLERP/PCA `orient`/`zoom`/`center`/`reset`, `turn`/`move`/`rock`/`spin_inertia`/`clip`/`get_view`/`set_view`, `alias`, `gpu`/`sysinfo`, `ramachandran`, `contactmap`, `profiles`, `png`, and `help <command>`.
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
- **Batch Analysis:** Accepts `.zip`, `.tar.gz`/`.tgz`, `.tar.bz2`/`.tbz2`, `.tar.xz`/`.txz`, `.tar`, `.7z`, and `.rar` archives, nested directories, or file pairs (including `.pdb1`–`.pdb9`, `.bcif`, PDBML `.xml`, and `.gz`) with case-insensitive PDB ID & AlphaFold (`fold_...`) pairing, computing **USalign** Complex & Per-Chain TM-score, decoupled Float64 **Kabsch RMSD**, superposition-independent **Cα-lDDT**, Shrake–Rupley Complex/Chain SASA, and Native/Model Interface $\Delta\text{SASA}$.
- **Universal 12-Format Batch Converter:** Batch-convert between `.pdb`, `.cif`, `.mmcif`, `.bcif`, `.xml` (PDBML), `.mol2`, `.sdf`, `.mol`, `.pdbqt`, `.pqr`, `.gro`, and `.xyz` (plus `.gz` decompression) with multi-character chain auto-bridging and automatic post-conversion round-trip validation.
- **Publication & Machine-Readable Exports:** One-click export to multi-sheet Excel (`.xlsx`), `.csv`, **Markdown**, and `booktabs` **LaTeX** tables, **SVG / PNG (3×)** Spatial Chain Topology diagrams, and interactive *TM-Score vs. Complex RMSD* scatter + category charts.
- **Modular Plugin Registry:** Manage external bioinformatics binaries (`USalign`, `BLAST+`, `MUSCLE`, `Clustal Omega`, `HMMER`, `mkdssp`, `MODELLER`, plus optional external script runners) from **Tool Manager**, while core RMSD and SASA calculations run natively with zero external dependencies.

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

### Option A: Standalone Cross-Platform Releases (`v0.3.6`)
1. Download the archive for your OS from **[Eumbra Releases](https://github.com/okanlogan/Eumbra/releases)**:
   - **Windows (x64), recommended — installer:** `Eumbra-v0.3.6-win64-setup.exe` → run it, no admin rights needed. It installs per-user to `%LOCALAPPDATA%\Programs\Eumbra` (administrators can choose `Program Files` for all users), adds a Start Menu entry, an optional Desktop shortcut and the `.eumbra` file association, and upgrades in place. Uninstall from *Settings → Apps*; your data in `%LOCALAPPDATA%\Eumbra` is kept. Silent: `setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER`.
   - **Windows (x64), portable:** `Eumbra-v0.3.6-win64.zip` → extract anywhere and run **`Eumbra\Eumbra.exe`** (leave the `_internal` folder and `EumbraScript.exe` next to it; Eumbra runs your Python scripts with that program).
   - **macOS (Apple Silicon), recommended — disk image:** `Eumbra-v0.3.6-macos-arm64.dmg` → open it and drag **`Eumbra.app`** onto the **Applications** shortcut. `.eumbra` files open in Eumbra on double-click.
   - **macOS (Apple Silicon), portable:** `Eumbra-v0.3.6-macos-arm64.zip` → extract and open **`Eumbra.app`**
   - **Linux (x64), package for Debian-based distributions:** `Eumbra-v0.3.6-linux-x64.deb` → `sudo apt install ./Eumbra-v0.3.6-linux-x64.deb`. Installs to `/opt/eumbra` with an `eumbra` command (`eumbra session.eumbra`), an application-menu entry and the `.eumbra` MIME type; remove with `sudo apt remove eumbra` (your data is kept).
   - **Linux (x64), portable, for any distribution with glibc 2.35 or newer:** `Eumbra-v0.3.6-linux-x64.tar.gz` → extract and run **`./Eumbra/Eumbra`**. It needs `libGL.so.1`, `libEGL.so.1`, `libgbm.so.1`, `libstdc++.so.6`, `libgcc_s.so.1`, `libxcb.so.1`, `libxcb-dri3.so.0`, the XKB keyboard tables, and fontconfig with a font. Desktop installations normally have them. If the window does not open or stays empty on a Debian-based system: `sudo apt install libgl1 libegl1 libgbm1 libstdc++6 libgcc-s1 libxcb1 libxcb-dri3-0 xkb-data fontconfig-config`
2. Runtime notes:
   - The Linux packages do not depend on one distribution. They are built on Ubuntu 22.04 to keep the needed glibc low (2.35). The table [Linux compatibility](#linux-compatibility) shows where they have really been tested.
   - Windows 10/11 uses Microsoft Edge **WebView2 Runtime** (pre-installed on modern Windows).
   - User configuration, installed tools (`bin/`), and temporary workspaces are stored per user, never in the install folder: `%LOCALAPPDATA%\Eumbra` (Windows; an older `%APPDATA%\Eumbra` config is migrated once), `$XDG_DATA_HOME/eumbra`, by default `~/.local/share/eumbra` (Linux; an older `~/.local/share/Eumbra` is migrated once), or `~/Library/Application Support/Eumbra` (macOS). Relative save paths resolve against `~/Documents` (or `~`) when Eumbra is started from a shortcut, the Dock or a file association.

#### Linux compatibility

These results are for the 0.3.6 test packages built from commit `3c4c843` (GitHub run 52777020546, 30 December 2026), not for a published release. A check passes if the window opens, a MolProbity Clashscore is computed, 23 analyses agree with the reference values, and `bash`, `curl`, `gio`, `sqlite3`, `openssl` and `python3` of the system work when a user's Python script starts them.

| Distribution (x64) | glibc | `.deb` | `.tar.gz` | Status |
|---|---|---|---|---|
| Ubuntu 22.04 | 2.35 | Passed | Passed | Verified, required for every release |
| Ubuntu 24.04 | 2.39 | Passed | Passed | Verified, required for every release |
| Ubuntu 26.04 | 2.43 | Passed | Passed | Verified, required for every release |
| Debian 12 | 2.36 | Passed | Passed | Verified, required for every release |
| Linux Mint 22.3 | – | Not tested | Passed | Passed in this run; does not block a release |
| Fedora (`fedora:latest` image) | – | Not applicable | Passed | Passed in this run; does not block a release |
| Arch Linux (`archlinux:latest` image) | – | Not applicable | Passed | Passed in this run; does not block a release |
| openSUSE Leap (`opensuse/leap:latest` image) | – | Not applicable | Passed | Passed in this run; does not block a release |

The checks run in containers with a software renderer; physical graphics cards and Wayland have not been tested. Fedora and Arch Linux change all the time, so a result holds only for the day of the test. Distributions that are not in the table have not been tested.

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
Build USalign, Reduce and Probe for the host OS with gcc and g++ (MinGW-w64 on Windows, Apple Clang on macOS). The script verifies the pinned source archives and the program versions, then writes the programs, their licenses, SHA-256 manifests and the 66 MB hydrogen dictionary to `bin/`. Keep these files together. Users of the package need no compiler.
```powershell
python scripts/bundle_engines.py
```
Then build:
```powershell
python packaging/build.py --release
```
`--release` stops if the package would lack Reduce, Probe (all-atom clashes, MolProbity Clashscore) or, on Linux, a library its window needs, and if a Linux package would not run on Ubuntu 22.04. Without the option the build only says so. On Linux, build on Ubuntu 22.04 with the libraries listed in `.github/workflows/release.yml`: a program does not run on systems older than the one it was built on.

Check the result. The script starts the package without access to a compiler, requires a Clashscore from its own Reduce and Probe, and opens the window:
```powershell
python scripts/check_package.py dist/Eumbra/Eumbra.exe --window
```
This regenerates `docs/Eumbra_Command_Reference.pdf`, builds `frontend/dist`, runs PyInstaller (`packaging/eumbra.spec`), outputs `dist/Eumbra/`, and packages the OS release archive under `release/` (`Eumbra-v0.3.6-win64.zip`, `Eumbra-v0.3.6-linux-x64.tar.gz`, or `Eumbra-v0.3.6-macos-arm64.zip`). It then builds the native installer for the host OS (skip with `--skip-installer`; a missing tool is logged and skipped):

| OS | Installer | Built with |
|---|---|---|
| Windows | `Eumbra-v<version>-win64-setup.exe` | Inno Setup 6 (`packaging/eumbra.iss`); `ISCC.exe` from `PATH`, `%LOCALAPPDATA%\Programs\Inno Setup 6`, `Program Files`, or `ISCC=<path>` |
| macOS | `Eumbra-v<version>-macos-arm64.dmg` | built-in `hdiutil` (compressed UDZO: `Eumbra.app` + `Applications` link) |
| Linux | `Eumbra-v<version>-linux-x64.deb` | `dpkg-deb --build` (`/opt/eumbra`, `/usr/bin/eumbra`, desktop entry, icon, MIME type) |

---

## Architecture & Repository Layout

```text
Eumbra/
├── backend/
│   ├── app.py                  # FastAPI factory, health check & SPA static mount
│   ├── config.py               # App version (v0.3.6), frozen _MEIPASS & data paths
│   ├── api/                    # REST routers: editor, analysis, scripts, batch, viewer, fetch, convert, export, help_docs, tools
│   ├── core/                   # structure_io, chemformats, converter, editor, plots, pdf_manual, matcher, analyzer, jobs, export
│   ├── engines/                # USalign, built-in RMSD & SASA, and external bioinformatics plugins
│   └── tests/                  # pytest test suites (unit, API, editor, converter, plots, scripts, PDF, benchmarks)
├── frontend/                   # React 18 + Vite + TypeScript + Tailwind v4 + 3Dmol.js + Plotly.js
├── docs/
│   ├── Eumbra_Command_Reference.pdf   # 3-page A4 console & syntax reference
│   └── screenshots/            # Release screenshots
├── packaging/
│   ├── build.py                # Automated build + release archive packager
│   ├── eumbra.spec             # PyInstaller onedir specification
│   └── eumbra.bat              # Windows one-click source launcher
├── bin/                        # Required USalign build, manifest and license for packaging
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
# Run automated backend API, editor, converter, plots, scripts & PDF tests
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
