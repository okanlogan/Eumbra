# Changelog

All notable changes to **Eumbra** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
