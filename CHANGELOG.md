# Changelog

All notable changes to **Eumbra** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **All-atom clashes and MolProbity Clashscore (`engines/molprobity.py`, `core/clashes.py`):** `clashes method=all_atom` adds hydrogens with Reduce and finds contacts with Probe, following cctbx. Both programs are optional and are built from pinned source in Tool Manager. Without them, or after an error, no Clashscore is shown and the fallback method is named.
- **C-alpha lDDT coverage and per-residue results (`engines/lddt.py`, `api/batch.py`, `core/export.py`, `lib/lddt.ts`):** Batch Analysis, the Fovea `Cα Dev` panel, the console, CSV and Excel show residue and distance coverage and the missing residues next to the score. Per-residue scores are available as a plot and as CSV. The score over comparable distances only is a separate value.
- **Provenance of chain maps (`core/chain_mapping.py`, `core/analyzer.py`, `core/correction.py`, `core/export.py`, `lib/chainMap.ts`):** Batch Analysis, Fovea 3D, the console, CSV, Excel and corrected files state how a chain map was found: what it optimises, whether it is proven optimal or heuristic, symmetry-equivalent maps, unmapped chains, and pairs added to an incomplete USalign map.
- **Native platform validation (`.github/workflows/native-validation.yml`, `scripts/native_validation/`):** One command, or a separate workflow, checks a Windows x64, Linux x64 or macOS ARM64 machine: real architecture, pinned programs, 21 official wwPDB structures with SHA-256, every validated analysis against a Linux reference, all tests, and the packaged application, also without a network. It publishes nothing.
- **Release packages with Reduce and Probe (`scripts/bundle_engines.py`, `scripts/check_package.py`, `ci.yml`, `release.yml`):** The release workflow now builds both from pinned source, so the packages compute the MolProbity Clashscore without a compiler on the user's computer. Every package and installer is started and must return a Clashscore and open its window before it can be published. `packaging/build.py --release` stops if something is missing.

### Changed
- **Partial DSSP results are marked (`core/secondary_structure.py`, `lib/secondaryStructure.ts`):** If mkdssp leaves out residues with a complete backbone, the status line, Fovea Plots and the CSV say "partial" and give their number. Partial, estimated and failed results are shown in the warning colour.
- **Symmetry-aware chain mapping (`core/chain_mapping.py`, `core/superpose.py`):** Sequence decides which chains may be paired, then the lowest C-alpha RMSD after one rigid fit of the whole complex. A branch-and-bound search proves the optimum. If it stops at its limit of 300,000 steps, the best map found is labelled heuristic. 84 chains (4V6X) take 9.3 s instead of 44.3 s (Linux, one measurement).
- **Symmetric complexes (`core/analyzer.py`, `lib/correctionNotice.ts`):** TM and RMSD chain maps that differ only by symmetry (RMSD within 0.1 Å) are no longer reported as a problem or as swapped chain IDs.
- **Open Corrected (`WorkbenchPage.tsx`):** Coordinates and chain IDs now come from the same method. It opens with the RMSD fit and the RMSD map; in the TM frame the IDs follow USalign's map.
- **Incomplete USalign maps (`engines/usalign.py`):** Chains that USalign leaves out are paired by position after its superposition, only with chains of matching sequence. Before, single-chain TM-scores decided. Complex TM is unchanged.
- **C-alpha lDDT counts missing parts (`engines/lddt.py`):** The score is now the share of all native distances below 15 Å that the model keeps. Residues and chains missing in the model lower it; before, they were left out and an incomplete model could score 1.0. Scores of incomplete models are therefore lower than in earlier versions and cannot be compared with them. The score is stored unrounded, and stays empty with a stated reason if it is undefined.
- **C-alpha lDDT speed and memory (`engines/lddt.py`):** Distances are found with a k-d tree. For 4V6X the step takes 0.6 s instead of 11.9 s, and peak process memory fell from 1147 to 540 MiB (Linux, one measurement).
- **Steric clash method (`core/clashes.py`, `core/interactions.py`):** Radii depend on the chemical environment. Hydrogen bonds, metal coordination, bonded neighbours and contacts hidden behind other atoms are no longer reported as clashes. Against Probe on the 7-structure regression panel, F1 rose from 0.386 to 0.918 (heavy atoms) and from 0.457 to 0.962 (built-in all-atom method). The heavy-atom method skips N/O hydrogen-bond pairs down to 2.4 Å and therefore misses some short contacts.
- **Command reference PDF (`core/pdf_manual.py`):** Updated for hydrogen bonds, salt bridges, steric clashes, the MolProbity Clashscore, C-alpha lDDT and corrected exports.
- **`*_corrected` exports state what they do (`core/correction.py`, `api/viewer.py`, `api/editor.py`, `lib/correctionNotice.ts`):** Batch Analysis and Fovea 3D now say that correction only renames chain IDs and warn that a quaternary mismatch is not repaired. Files carry the same facts as `REMARK 999 EUMBRA` lines (PDB) or `_eumbra_correction` items (mmCIF). Coordinates are written as before.

### Fixed
- **Incomplete DSSP for structures with unmodelled residues or glycans (`core/entities.py`, `core/editor.py`, `core/structure_io.py`):** Opening or editing a structure discarded the full sequence and the glycan records of the file. In 10 of 21 validation structures mkdssp then left out residues without a warning (6VXX: 582 of 2916), and it rejected 1IGT, for which the 5-state estimate was shown. The records are now kept and checked against the atoms. Each residue now has the assignment that mkdssp gives for the official file, except five in 1EN2 and 8RLH, where Eumbra chooses another alternative location, as before.
- **Inconsistent mmCIF files (`core/entities.py`, `core/structure_io.py`):** In the same structures, saved mmCIF files had residue numbers beyond the end of their sequence, and glycans were written as separate ligands. Coordinates were correct. Such files are repaired when they are opened; a full sequence that is missing from the file cannot be restored.
- **Annotations of edited chains (`core/entities.py`, `core/editor.py`):** Helix, sheet, bond and assembly records stayed with a deleted chain and could pass to another chain that got its name. They now follow their residues or are removed. The same now holds for the assembly records of a `*_corrected` PDB file (`api/viewer.py`). Residues moved to another chain join its polymer in the order of their numbers; before, they were added behind its water and treated as ligands.
- **Settings of an earlier release could be lost (`config.py`):** On Linux and Windows the old `config.json` is copied to the new data folder at the first start. If two parts of the program did this together, or the copy was interrupted, default settings could be saved in its place. The copy is now complete or absent, never replaces newer settings and is tried again after a failure. A `config.json` that cannot be read is kept as `config.unreadable-1.json`.
- **Linux packages without a window (`ci.yml`, `release.yml`, `packaging/build.py`):** Three XCB libraries were missing on the build machine, so the packaged application could not open its window. The `.deb` now also declares the font configuration, without which the window stayed empty on a minimal system, the libraries Qt WebEngine uses directly, and the glibc version it needs.
- **Linux packages on older and newer systems (`release.yml`, `ci.yml`, `native-validation.yml`, `packaging/eumbra.spec`, `packaging/build.py`):** Linux packages are now built in a fixed Ubuntu 22.04 image with fixed package versions and need glibc 2.35. Before, the needed version rose with GitHub's `ubuntu-latest`. The package no longer carries its own C++ runtime and `libgbm`, with which the window did not open on systems newer than the build machine. The release build stops if a file needs more than Ubuntu 22.04 offers. The `.deb` asks only for libraries that the package really takes from the system, and the portable package is also checked on distributions that are not based on Debian.
- **Bash started by a user's Python script on Arch Linux and openSUSE (`packaging/eumbra.spec`, `packaging/build.py`, `scripts/check_clean_linux.py`):** Programs started this way inherit the library path of the Linux package. Bash of these systems then loaded the package's older `libreadline` and did not start. The package no longer contains `libreadline`, `libtinfo` and Python's `readline` module, which Eumbra does not use. The package check no longer needs Bash itself, and it now also starts Bash through the application.
- **Programs started by a user's Python script in the Linux packages (`backend/script_worker.py`, `api/scripts.py`, `platform_support.py`, `packaging/rthook_environment.py`):** `run script.py` ran inside Eumbra, so `curl`, `gio`, `sqlite3`, `openssl`, PyMOL and others got the package's libraries and, on newer systems, did not start or silently used an older OpenSSL. The script now runs in a process of its own and its programs get the user's environment. Two scripts at the same time no longer mix their output, a script no longer changes Eumbra's working folder, and a crash in a script no longer closes Eumbra. A script takes about 0.25 s longer to start. External tools such as PyMOL no longer get the package's Qt plugin path. The package check starts these programs on eight Linux distributions; `README.md` names them.
- **User's Python scripts in the Windows and macOS packages (`backend/script_worker.py`, `api/scripts.py`, `platform_support.py`, `packaging/eumbra.spec`, `eumbra.py`):** Scripts now run in a process of their own there too. Before, scripts that ran at the same time could mix their output and folders, and a crash in a script could close Eumbra. The packages contain a second program for this, `EumbraScript`, about 20 MB larger. On Windows, programs that a script starts no longer look for their libraries in Eumbra's folder and open no console window. The message of `sys.exit("text")` is now shown. A script ends when Eumbra ends; programs that it left running go on. A script gets no keyboard input, also from source: `input()` fails at once instead of waiting. Starting a script takes longer than before, because Python and its libraries are loaded each time.
- **Scripts that leave a program running, from source (`api/scripts.py`):** The answer no longer waits for that program, and the time limit of 120 s now also ends the programs that the script has started.
- **Diverging chain maps mislabelled as a mismatch (`BatchAnalysisPage.tsx`):** Differing TM and RMSD chain maps are no longer called a quaternary mismatch on their own; symmetric assemblies can have several equivalent maps.
- **Unrelated chains paired (`core/chain_mapping.py`):** The 30 % identity rule accepted many unrelated sequences, which distorted Complex RMSD and lDDT. The alignment must now also be better than chance (E < 0.001). Related but different chains, such as alpha and beta globin, no longer replace each other.
- **Wrong residue pairs in RMSD (`engines/rmsd.py`):** Residue numbers now correct the sequence alignment where they fit at least as well, as already done for lDDT. In 2B0J this changes Complex RMSD from 4.853 to 4.633 Å.

### Validation
- **Chain mapping:** In 99 of 104 test cases, trying every assignment without Eumbra code gave the same lowest RMSD (within 0.00005 Å). The other 5 (1AON, 21 chains) have too many assignments to try and rest on the proof by the search itself. In all 104 cases the RMSD of the chosen map was confirmed with two independent fitting methods. The 143 C-alpha lDDT cases are unchanged, and so is USalign's TM-score in all 59 cases tested.
- **Known limits of chain mapping:** The proof covers the RMSD under the sequence rules, not TM-score or lDDT. C-alpha lDDT uses the RMSD map; a map chosen for lDDT can score higher (6RS1: 0.953 instead of 0.913).
- **Clashscore:** Equal to cctbx in all 27 files that cctbx completed, and equal on Windows 11 and Linux in 19 of 19 comparisons (structures up to 60,000 atoms).
- **Corrected exports:** In 14 native/AlphaFold pairs (Linux), Complex TM did not change and coordinates moved only as one rigid body, if at all.
- **C-alpha lDDT:** 142 scored comparisons differ from OpenStructure 2.12.0 by at most 6.3e-6 (global, same atoms and residue mapping) and are identical to a brute-force calculation. Single residues differ by up to 0.021, because OpenStructure uses float32 and counts distances exactly at a limit differently. When OpenStructure selects atoms and maps residues itself, the difference is up to 0.0104. All 143 cases give the same result on Windows 11 and Linux.
- **Known limits of C-alpha lDDT:** Proteins only. In symmetric complexes the score depends on the chain mapping chosen for the RMSD.
- **Stress test (`scripts/stress_test.py`):** All 9 phases pass on Windows, Linux and macOS. The test expected pLDDT for a generated file without prediction metadata; it now expects none there, and pLDDT for a file that is labelled as an AlphaFold prediction. The application did not change.
- **Native platform validation:** Passed on Windows x64, Linux x64 and macOS ARM64 on GitHub-hosted machines (run 52385808874). On each platform 670 tests passed and 18 were skipped, and the stress test passed 9 of 9 phases. Of the 3242 scientific regression values, 3240 are identical on Windows and macOS and 2 are within the tolerance set before; the counts are the same between Linux and macOS. The packaged application also passed, with and without a network. Earlier runs failed because of errors in the validation scripts and three libraries missing on the Linux build machine, not in Eumbra's analyses.
- **DSSP:** In 21 wwPDB structures, 57,933 of 57,938 residues have the letter that mkdssp 4.6.1 gives for the official file, and none is missing. The other five (1EN2, 8RLH) have alternative locations: Eumbra uses the one with the higher occupancy, mkdssp the one listed last. Native validation now repeats this comparison, and 76 of its 3242 reference values, all DSSP, were corrected. This is agreement with one program, not proof of the true secondary structure.
- **Known limit of DSSP:** Where a position holds two residue types (microheterogeneity), the type listed first is used, not the one with the higher occupancy. In the 21 structures this affects five residues of 1EN2 and changes no letter.
- **Release packages:** The release workflow passed for commit `cfdf310` (run 53187093613, 1 January 2027, started by hand; nothing was published). The Windows installer, the Windows portable package, the Linux `.deb` and the macOS disk image were each started, computed a Clashscore and ran users' Python scripts in a process of their own. The Linux packages passed on eight distributions. Native platform validation of the same commit also passed on all three platforms (run 53180427158), with the same counts of identical and within-tolerance regression values as above.
- **Release checks (`scripts/detach_image.py`, `release.yml`):** If macOS reports the disk image as busy, the check names the programs that use it and tries again for a limited time, without force. The Linux distribution checks no longer wait for the Windows and macOS builds to succeed; publishing still needs every required job. That the Linux checks run while another platform fails has been tested only with a model of the workflow, not on GitHub.
- **Not validated:** The 4V6X Clashscore has no independent check, because cctbx did not complete on that structure. The 18 skipped tests need datasets that are not public. 49 of the 143 lDDT cases and 43 of the 104 mapping cases also need such data and do not run on GitHub. Drawing on a real GPU, native file dialogs, installers and the first start on a Mac were not checked by hand; Gatekeeper rejects the macOS application, because it is not notarised.

## [0.3.6] - 2026-12-14

### Added
- **Native translucent OS pop-out console (`eumbra.py`, `ConsolePopoutPage.tsx`, `lib/consoleSync.ts`):** Replaced the in-window floating console panel with a dedicated secondary `pywebview` window (`Eumbra — Console`, `/?popout=console`) featuring translucent styling, a `📌` **Always on Top** toggle (`set_console_on_top`), persisted `(x, y, width, height, on_top)` geometry in `config.json`, automatic redocking on window close, clean child-window teardown when the main Workbench closes, and bidirectional state/command/log sync over `BroadcastChannel("eumbra-console-sync")`.
- **Universal 12-format batch converter (`core/converter.py`, `core/chemformats.py`, `ConverterPage.tsx`):** Full conversion across macromolecular (`.pdb`, `.cif`, `.mmcif`, `.bcif`, PDBML `.xml`), small-molecule/docking (`.mol2`, `.sdf`, `.mol`, `.pdbqt`), and electrostatics/MD (`.pqr`, `.gro`, `.xyz`) formats (plus `.gz` inputs), re-parsing and validating atom counts, coordinates, elements, and partial charges before writing output files.
- **Experimental B-Factor (Thermal) mode & `Ligand` preset (`WorkbenchPage.tsx`):** Added experimental crystallographic **B-Factor (Thermal)** coloring alongside AlphaFold pLDDT mode, plus a one-click **`Ligand`** preset rendering semi-transparent protein cartoons, vibrant ball-and-stick non-water HETATM ligands, and element-colored binding-pocket sticks within `4.5 Å`.
- **Console `pwd`, `ligand`/`organic` selectors, and selection-scoped `save` (`lib/commands.ts`, `lib/autocomplete.ts`, `api/editor.py`):** Added `pwd` (`/api/cwd`), `ligand` and `organic` non-water HETATM selection keywords, and full `save <filepath> [, <selection_or_object>]` parsing that exports only the targeted selection/object in the format inferred from the file extension (with explicit supported-format errors for unsupported extensions).

### Changed
- **Redesigned Structural Benchmark UI (`BatchAnalysisPage.tsx`, `api/batch.py`, `core/analyzer.py`, `core/jobs.py`):** Overhauled the batch workflow with dataset preview before execution, selectable metric toggles, nested archive discovery, job cancellation, USalign-free RMSD/lDDT/SASA fallback, and refreshed KPI summary cards.
- **Zero-dependency built-in RMSD & SASA engines (`engines/rmsd.py`, `engines/sasa.py`, `ToolManagerPage.tsx`):** Standardized batch and workbench calculations on Eumbra's built-in float64 Kabsch RMSD and Shrake–Rupley SASA engines and removed local PyMOL/VMD engine override settings.
- **Exponentially damped Flick Spin (`lib/cameraMath.ts`, `WorkbenchViewer.tsx`):** Initial angular velocity now scales proportionally with pointer flick speed (up to a safe cap) and smoothly decelerates to rest over ~2–4 s via frame-rate-independent exponential friction (`computeFlickSpinVelocity`, `stepDampedSpin`).
- **`SEQ: Chains` plain-click toggle (`SequenceStrip.tsx`, `lib/chainSelection.ts`):** Clicking an already-selected chain chip in `SEQ: Chains` now toggles that chain off in `(sele)` without requiring `Ctrl`/`Cmd`, matching `SEQ: Residues`.

### Fixed
- **Windows WebView2 pop-out & UI-thread deadlock fixes (`eumbra.py`):** Eliminated main-thread blocking and child-window lifecycle deadlocks when opening, pinning, resizing, or closing native pop-out windows on Windows.
- **Duplicate chain-ID deduplication (`core/editor.py`, `lib/chainSelection.ts`):** Merged split polymer and HETATM/solvent chain blocks (`st.merge_chain_parts()`) and deduplicated chain summaries in first-seen order so structures like `6PYU` (`A, B, A, B`) report unique chains (`A, B`) across `ObjectsPanel` and `SEQ: Chains`.
- **`save` command comma/extension bug (`lib/commands.ts`, `api/editor.py`):** Fixed `save <path>, <sele>` treating the comma and selection name as part of the literal filename and writing full-structure PDB text into non-PDB filenames.

## [0.3.5] - 2026-12-09

### Added
- **Detachable console (`lib/consoleDock.ts`, `Workbench.tsx`):** The `Eumbra >` console can be undocked into a floating panel that is moved and resized by direct DOM transforms (no re-render), clamped to the window on resize, and re-docked at any time. The docked/floating flag and rect persist in `eumbra_wb_console_detached` / `eumbra_wb_console_float_rect`.
- **3D Canvas axis gizmo:** The orientation axes are now a lightweight Canvas `X / Y / Z` gizmo synced live to the 3D camera.
- **Flick-to-spin inertia (`cameraMath.ts`):** Flicking the structure keeps it rotating; spin stops on any pointer-down, page deactivation, hidden window or empty scene. Toggle with `spin_inertia [on|off|toggle]` or the status-bar *Flick Spin* switch (`eumbra_wb_spin_inertia`, off by default under `prefers-reduced-motion`).
- **`gpu` / `sysinfo` console commands (`lib/gpuInfo.ts`):** Print the WebGL renderer, vendor and graphics capabilities.
- **Residue-profile LRU cache (`core/plots.py`):** `compute_residue_profiles` keeps a 16-entry LRU keyed by a blake2b `structure_content_fingerprint` (metadata, chain/residue identity and every atom's name/altloc/element/xyz/B/occupancy), so any edit, undo or sync invalidates it exactly. Entries are stored and returned as deep copies; `clear_residue_profile_cache()` resets it. Covered by `backend/tests/test_profile_cache.py` and the `profile_cache` phase of `scripts/stress_test.py`.

### Changed
- **Toggle selection without modifiers (`lib/pickHighlight.ts`):** Every plain click adds or removes the clicked residue in `(sele)` on the same object; a click on another object, or on an empty `(sele)`, starts a new pick selection, and a click on empty space clears it. Editing an expression-built `(sele)` by picking turns it into a sequence selection.
- **Gold/amber selection dots:** Every non-empty `(sele)`, including a single picked residue, is drawn as gold (`#fbbf24`) dots, or amber (`#d97706`) on light backgrounds, with larger Cα dots; the wireframe sphere was removed. The SEQ strip scrolls to the picked residue once per pick.
- **Smoother layout navigation:** Splitters update CSS custom properties per animation frame and commit state once on pointer-up (Esc aborts), and the 3D viewer defers its WebGL resize to a single flush at the end of a drag.
- **Viewport context menu:** Portaled to `<body>`, clamped to the window, and closed when the page is deactivated or the window loses focus; its events no longer reach viewport handlers.

## [0.3.4] - 2026-12-05

### Added
- **Full RCSB 3D format support (`core/rcsb_formats.py`, `structure_io.py`, `structureFormats.ts`):** End-to-end support across Fovea 3D, Batch Analysis, and Format Converter for `.pdb1`–`.pdb9` multi-`MODEL` biological assemblies (preserving all symmetry-mate subunits cleanly), `.ent`, `*-assembly1.cif`, BinaryCIF (`.bcif`), PDBML (`.xml` with `atom_site` coordinates), and `.gz`-compressed variants, with clear rejections for non-coordinate RCSB payloads (FASTA, Structure Factors, Validation PDF/XML).
- **Universal safe archive extraction (`core/archives.py`):** Batch Analysis now accepts `.zip`, `.tar.gz`, `.tgz`, `.tar.bz2`, `.tbz2`, `.tar.xz`, `.txz`, `.tar`, `.7z`, and `.rar` archives (`py7zr`/`rarfile` or `bsdtar`/`7z`/`unrar`/`unar` fallback) with strict path-traversal and symlink/hardlink rejection.
- **AlphaFold pLDDT & PAE Heatmap in Fovea 3D (`core/pae.py`, `alphafoldMetrics.ts`, `PaeHeatmapPanel.tsx`):** One-click **pLDDT Color** toggle (`>90`, `70–90`, `50–70`, `<50`) with translucent viewport legend and mean pLDDT summary, plus an interactive 2D **PAE** heatmap supporting AlphaFold2, ColabFold sparse triplets, and AlphaFold3 `.json` schemas (`POST /api/analysis/pae`, `POST /api/analysis/pae-text`) with residue hover tooltips, chain-boundary dividers, and click-to-focus in 3D.
- **Superposition-independent Cα-lDDT & Native/Model ΔSASA (`engines/lddt.py`):** Added sparse `cKDTree` Cα-lDDT (0.5 / 1.0 / 2.0 / 4.0 Å thresholds, 15 Å inclusion radius) to Batch Analysis complex & per-chain metrics, KPI cards, detail tables, and exports alongside Native and Model interface buried surface area (ΔSASA).
- **Publication & report exports (`core/export.py`, `api/export.py`, `SubunitTopologyDiagram.tsx`, `ChartsPanel.tsx`):** Added `Complex_lDDT`, `Per_Chain_lDDT`, and `lDDT` spreadsheet columns, Markdown and `booktabs` LaTeX tables (`POST /api/export/markdown`, `POST /api/export/latex`) with copy-to-clipboard / save actions, **SVG** and **PNG (3×)** export on Spatial Chain Topology schematics and plots, plus a *TM-Score vs. Complex RMSD* overview scatter chart.
- **Enhanced RCSB & AlphaFold DB Fetch (`api/fetch.py`, `FetchBox.tsx`):** Added source and assembly selectors (`Auto`, `RCSB: Bio Assembly 1`, `RCSB: Asym. Unit`, `AlphaFold DB (+PAE)`, `CIF`/`PDB`), automatic AlphaFold PAE `.json` loading, and explicit timeout (`504`) / network (`502`) / 404 / 400 error handling.
- **Interactive Per-Residue Cα Deviation plot (`core/plots.py`, `CaDeviationPanel.tsx`):** Computes matched per-residue Cα distances (`POST /api/analysis/ca-deviation`) across aligned/superposed complexes and zooms Fovea 3D directly to any clicked residue peak.
- **Strict atomic chain rename / swap (`core/chain_relabel.py`, `core/editor.py`, `chainRename.ts`):** Added `POST /api/editor/{sid}/rename-chains` and the Fovea 3D **Rename / Swap Chains** modal supporting simultaneous `A ↔ B` swaps, multi-chain cycles, quick-swap presets, duplicate/format validation, undo/redo synchronization, and `Zoom to Chain`.
- **Expanded verification suites:** Added `backend/tests/test_rcsb_formats.py`, `backend/tests/test_archives_batch.py`, `backend/tests/test_stress_phase1.py`, and new `frontend/src/lib/v031SelfTest.ts` sections.

### Changed
- Renamed Batch **Choose ZIP** to **Choose Archive** and updated native file dialogs and drag-and-drop validators to accept all archive and RCSB coordinate extensions.
- Updated Batch Analysis results table with `overflow-x-auto` wrapping, scroll-edge gradient indicators, sticky chevron and `PDB ID` columns, compact headers, two-line truncated per-chain lists, and `whitespace-nowrap` numeric cells.
- Enforced a clean `Chains`-only pill view in `SequenceStrip.tsx` (`Residues` mode keeps sequence rulers and residue letters exclusive).

### Fixed
- Checked compound archive suffixes (e.g., `.tar.gz`, `.tar.bz2`, `.tar.xz`) before trailing `.gz` across backend and frontend so `.tar.gz` datasets are never misclassified as single gzipped structures.
- Guarded `backend/engines/sasa.py` so single-chain monomers always report exact `0.0` `interface_sasa` and `norm_interface_sasa` without subtraction noise or division by zero.
- Bundled Biopython `BLOSUM62` substitution matrix data files (verified by `missing_bundle_assets` / `--smoke-test`), `scipy.spatial._ckdtree`, and stdlib compression modules (`tarfile`, `zipfile`, `lzma`, `bz2`) in `packaging/eumbra.spec`, added locked-directory protection in `packaging/build.py`, and sanitized native dialog filter labels (`_sanitize_file_types`) in `eumbra.py` for `pywebview`.

## [0.3.3] - 2026-11-27

### Added
- **Windows installer:** `Eumbra-v0.3.3-win64-setup.exe`, built with Inno Setup 6 from `packaging/eumbra.iss`. The fixed AppId `{348922AE-6874-4D88-AEA4-B7F9255499E2}` makes upgrades install in place. It installs per-user by default (`%LOCALAPPDATA%\Programs\Eumbra`), or for all users under `Program Files` when run as admin. It adds the `.eumbra` file association, a Start Menu entry and an optional Desktop shortcut, and closes a running Eumbra on upgrade and uninstall.
- **macOS disk image:** `Eumbra-v0.3.3-macos-arm64.dmg` (compressed UDZO), containing `Eumbra.app` and an `Applications` shortcut for drag-and-drop install. `Info.plist` declares the `org.eumbra.session` document type for `.eumbra` files, and `argv_emulation` passes a Finder-opened file to the app.
- **Linux package:** `Eumbra-v0.3.3-linux-x64.deb` installs the app to `/opt/eumbra` with an `/usr/bin/eumbra` launcher, a `.desktop` menu entry, the `application/x-eumbra` MIME definition and hicolor icons. Remove it with `apt remove eumbra`.
- **Open on launch:** double-clicking a `.eumbra` file, or running `Eumbra <file>.eumbra`, opens that session in the Workbench through a one-shot `POST /api/sessions/launch-file` handoff.
- **Installer and path tests:** `backend/tests/test_frozen_paths.py` covers the frozen data and working-directory rules on Windows, macOS and Linux, plus the installer scripts, the file names and the `.deb` layout.

### Changed
- **Frozen data directory:**
  - Windows: `%LOCALAPPDATA%\Eumbra`, with a one-time migration from `%APPDATA%\Eumbra`.
  - Linux: `$XDG_DATA_HOME/eumbra`, by default `~/.local/share/eumbra`, with a one-time migration from `~/.local/share/Eumbra`.
  - macOS: unchanged (`~/Library/Application Support/Eumbra`).
  - The app never writes inside its install directory.
- **Working directory:** when Eumbra is launched from its read-only install directory or from a non-writable folder, it starts in `~/Documents` (or `~`), so relative save paths still work.
- **`--smoke` output:** the GUI smoke result (`smoke_result.json`) is now written to the data directory, or to `EUMBRA_SMOKE_RESULT` when that is set.
- **Release workflow:** `.github/workflows/release.yml` builds all six platform assets (installer plus portable archive per OS) and checks each installer by installing it, running the smoke test, confirming the install directory is unchanged, and uninstalling or detaching. It then publishes all six.

## [0.3.2] - 2026-11-27

### Added
- **Decoupled TM vs. RMSD engines:** USalign is solely responsible for Complex/Per-Chain TM and the TM chain mapping; Complex, pruned and per-chain RMSD come from the float64 RMSD-optimal `compute_optimal_rmsd`. When the two chain mappings diverge (e.g. `2F0A`), Batch shows both and Fovea 3D offers an instant, cached `TM / RMSD` frame toggle.
- **`PairSummaryCard`:** compact Fovea 3D pair summary with TM-score, RMSD (with pruned value) and Per-Chain RMSD side by side, a `Complex | Chain` toggle, and an `Actions ▾` menu (Apply Chain Mapping, Save Corrected PDB, Switch Frame, Per-Chain RMSD Report, Split Model Chains). The console load log always reports both TM and RMSD.
- **Pinned `ExpandedPairDetail` in Batch Analysis:** one metrics header, one per-chain table (TM and RMSD maps side by side when they diverge) and the topology schematic, pinned to the visible width so nothing is clipped.
- **Console scripting:** multi-line paste runs statements sequentially, and `;` batches commands on one line (quote-aware, `#hex` colors and `#` comments handled).
- **RMSD commands:** `rms_chains` and `per_chain_rms` reports, plus chain-scoped `rms` / `rms_cur` (`<obj>/<chain>` or `<obj> and chain <X>`).
- **Export columns:** `RMSD_Chain_Mapping` and `Complex_Pruned_RMSD`.
- **Stress & concurrency suite:** 13 new tests in `backend/tests/test_app_stress.py` (30k–50k-atom 8/12-mers, viewer-cache LRU storms, undo/redo storms, hostile inputs, concurrent API traffic).

### Changed
- **~10× faster Batch → Fovea 3D `View`:** `ViewerPairCache` keeps pre-parsed structures and both transforms, and `open_sessions` returns ready editor sessions in a single round trip.
- **Sparse 5-state secondary structure:** `compute_secondary_structure_5state` uses a cKDTree-backed sparse H-bond set instead of n×n matrices — 6–8× faster with linear memory and identical assignments.
- **~45× faster structure / ZIP downloads:** single-body responses replace line-by-line `StreamingResponse` streaming.
- `SequenceStrip` is virtualized beyond 200 residues, and the native object is reused during `TM ↔ RMSD` frame switches instead of being re-parsed.

### Fixed
- Backend editor sessions leaked on repeated or cancelled `View` clicks; replaced pair sessions are now deleted.
- Concurrent `.eumbra` saves to the same path no longer fail with a Windows `PermissionError` (locked, unique-temp atomic writes with retry).
- Saving a `.eumbra` session to a directory path returns a clear `400` instead of crashing.
- `select <name>, <obj> and …` now routes to the named object, consistent with `color` and `create`.

## [0.3.1] - 2026-11-26

### Added
- **`.eumbra` session files:** Save / Open / recent sessions (gzip or plain JSON, `schema_version` 1) with objects, layers, styling, camera, `derivedFrom` links and SEQ mode. Files are validated in an isolated staging store before the live scene is touched; missing files return `404`, corrupted ones `400`.
- **SEQ Chains mode & `alter`:** PyMOL-style Residues | Chains toggle (also under Display → Sequence Mode) with click / Ctrl / Shift chain selection and a right-click menu (Rename, Copy as Object, Hide, Show). New undoable `alter <sel>, chain='X'` command ("Alter: modified N atoms.").
- **Optimal oligomer chain mapping:** Workbench `align` / `fit` / `rms` / `rms_cur` pair chains by the globally optimal assignment (exhaustive up to 720, anchored Hungarian beyond) instead of by chain ID, and report PyMOL-equivalent pruned RMSD next to the full-length RMSD.
- **2D subunit topology & corrected models:** Batch Analysis shows a Native vs Model chain-centroid diagram with *Topology Match* / *Chain IDs Swapped* / *Quaternary Mismatch* badges. One-click **Apply Chain Mapping** (console `match_chains`) and **Save `*_corrected.pdb`** in Batch and the Workbench superposition panel; swaps and cycles are relabelled atomically in one undoable step.
- **CI smoke tests:** `eumbra.py --smoke-test` (headless asset/icon/API check) and `.github/workflows/ci.yml`, building and smoke-testing the frozen bundle on Windows, Linux and macOS arm64.
- **Alignment forensics & stress tests:** `tools/alignment_forensics.py` plus accuracy and topology stress suites (permuted/rotated homotetramers, 6/8/12-mers, paralogs, chirality, +50,000 Å and 20k-atom cases).

### Changed
- **Non-destructive chain coloring:** coloring a single chain (including bare `colour chain A`) always goes to a linked `<parent>_chain_<X>` copy; the parent keeps every atom, and Z-fighting is suppressed only at render time while the copy is visible. Object scoping (`5FJV chain A`, `5FJV/A`) is case-insensitive.
- **Cross-platform icons & transparent sidebar logo:** platform-specific `.ico` / `.icns` / `.png` icons resolved in dev and frozen builds, Windows AppUserModelID, and a transparent RGBA `eumbra-logo.png`.
- Batch RMSD columns are labelled "(full)" alongside the USalign core RMSD.

### Fixed
- **Windows startup freeze:** removed blocking `SendMessageW` / WinForms icon calls from background threads and window handlers; the icon is passed to `webview.start` with a non-blocking fallback.
- **Coordinate precision:** fits run in float64 on centred copies (Biopython is float32), and structures outside the PDB column range (−999.999…9999.999 Å) are never round-tripped through PDB text (mmCIF fallback; USalign inputs re-centred and the matrix corrected).
- Undo of restored structures now reloads the viewer, chain copies no longer occlude the parent after `align`, and `sync-sessions` rejects empty or invalid structures.

## [0.3.0] - 2026-11-25

### Added
- **Unified 50-Step Workbench Undo / Redo:** Reverses structure edits, coordinate alignments, visual presets, representation layer additions/edits/deletions, coloring, visibility toggles, labels, measurements, background changes, `create`/`extract`/`split_chains`, `delete all`, and `reinitialize` with automatic backend session synchronization (`POST /api/editor/sync-sessions`), dynamic tooltips, and `Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z` shortcuts (including capture-phase interception from the Command Console).
- **Smooth SLERP Camera Animations & PCA `orient`:** Added ease-out cubic translation/zoom interpolation paired with shortest-path quaternion SLERP (`orient`, `zoom`, `center`, `reset`), automatic cancellation on pointer/wheel interaction, and principal-axis PCA alignment for `orient`.
- **Chain & Selection Extraction Commands:** Added `create <new>, <sel>`, `extract <new>, <sel>`, `split_chains [obj]`, `delete all` / `delete *`, and `reinitialize`, plus automatic `<obj>_chain_<X>` extraction on single-chain `color`/`colour` commands and object-prefixed selection routing (`2I0F and chain A`, `2I0F/A`).
- **Repository & Open-Source Tooling:** Renamed launcher to `eumbra.py`, moved packaging/build scripts under `packaging/` (`build.py`, `eumbra.spec`, `eumbra.bat`), and added `CITATION.cff`, `CHANGELOG.md`, `CONTRIBUTING.md`, and GitHub issue templates.

### Changed
- Cleaned the 3D viewport right-click menu to place `Orient (Visible)`, `Zoom (Visible)`, and `Reset View` at the top (removing redundant `Center`).
- Simplified toolbar Undo / Redo controls to compact icon-only buttons with dynamic action tooltips and adopted minimal text-only `Eumbra` sidebar branding.
- Validated console selection expressions strictly before mutating layers so invalid terms report clear errors without corrupting representations.

## [0.2.5] - 2026-11-24

### Added
- **Eumbra Rebrand & Dark Espresso Palette:** Rebranded suite to **Eumbra** with **Fovea 3D** workbench, **Fovea Plots** dedicated native analysis window, Dark Espresso UI theme, and Eumbra Command Reference PDF (`docs/Eumbra_Command_Reference.pdf`).
- **Interactive Structural Analysis (`Fovea Plots`):** Dedicated `pywebview` child window synced live over `BroadcastChannel('eumbra-fovea-sync')` with 2D/3D Ramachandran plots (`[-180°, 180°]`), Cα/Cβ Contact Maps, Residue Profiles (pLDDT / B-factor, SASA / RSA, 5-state SS), and 1-click `Export All PNGs (3×)`.
- **Independent Presets & Standalone Cross-Platform Packaging:** Added `Cartoon`, `SecStruct`, `Surface (SES)`, `Atoms (VDW)`, `Sticks`, and `Publication` presets alongside PyInstaller + GitHub Actions release builds for Windows, Linux, and macOS (`sample_data/` excluded).
