# Changelog

All notable changes to **Eumbra** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
