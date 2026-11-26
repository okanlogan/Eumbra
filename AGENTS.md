# Eumbra — agent notes

Standalone structural bioinformatics desktop workbench. `v0.3.0` is released; `v0.3.1` is in local preparation.

**Never run `git push` or `git tag` automatically.** Releases are cut by the maintainer (tags `v*` trigger `.github/workflows/release.yml`).

`gh` is installed and authenticated: read-only commands (e.g. `gh run list`, `gh run view --log-failed`) may be used to inspect CI logs; `git push`, `git tag`, and `gh release create` require explicit user approval.

## Architecture

- `eumbra.py` — desktop launcher. Starts the FastAPI app with uvicorn on a free `127.0.0.1` port in a daemon thread, then opens pywebview windows (main Workbench + "Fovea Plots" child window via `DesktopCoordinator`). `JsApi` is exposed to the page as `window.pywebview.api` (native file dialogs, plots window).
  - `--dev` points the window at Vite (`localhost:5173`, backend on 8000).
  - `--smoke` runs the full GUI smoke check (writes `smoke_result.json`).
  - `--smoke-test` is headless: checks bundled assets/icons, serves `/`, a `/assets/*.js` bundle, `/api/health`, `/api/sessions/recent`, shuts down, exits 0/1. Checked with `"--smoke-test" in argv` before argparse (macOS adds `-psn_*` flags); `EUMBRA_SMOKE_REPORT=<path>` also writes the JSON report (needed for `console=False` Windows builds).
- `backend/` — FastAPI (`app.py` mounts all routers under `/api` and serves `frontend/dist`).
  - `api/` routers: `editor` (structure sessions, crop/extract, `sync-sessions`), `sessions` (`.eumbra` save/open/upload/recent), `analysis`, `batch`, `viewer`, `fetch`, `convert`, `export`, `scripts`, `tools`, `help_docs`.
  - `core/editor.py` — `EditorSessionStore`; the live store is the module-level `SESSIONS`.
  - `core/session_file.py` — `.eumbra` format (gzip or plain JSON, `schema_version` 1).
  - `engines/` — external tool wrappers (USalign, PyMOL, VMD, BLAST, MUSCLE, Clustal, HMMER, DSSP, MODELLER).
  - `config.py` — `APP_VERSION`, resource root (`sys._MEIPASS` when frozen), user data dir (`EUMBRA_DATA_DIR` overrides).
  - `platform_support.py` — platform icons (`.ico` win32, `.icns` darwin, `.png` linux), AppUserModelID, non-blocking Windows icon fallback. **All `ctypes.windll` use lives here, behind `platform == "win32"` checks.**
- `frontend/` — React + TypeScript + Vite + 3Dmol.js. Workbench page, PyMOL-style command console (`lib/commands.ts`, `lib/autocomplete.ts`), undo/redo (`lib/workbenchHistory.ts`, `lib/workbenchSync.ts`), Plotly-based Fovea Plots.
- `packaging/` — `build.py` (icons → PDF manual → frontend → PyInstaller → archive), `eumbra.spec`, `assets/` (icons generated from `eumbra_icon.jpg`). `ensure_icons` also writes the transparent RGBA sidebar logo `frontend/public/eumbra-logo.png` (backdrop keyed out by `make_transparent_logo`); Vite copies it into `frontend/dist`.
- Frontend tests: `npm --prefix frontend test` bundles `src/lib/v030SelfTest.ts` and `v031SelfTest.ts` with esbuild and runs them in Node (also run from pytest).
- CI: `.github/workflows/ci.yml` (push/PR to `main`) and `release.yml` (tags) run pytest, the source `--smoke-test`, build the PyInstaller bundle, and run the frozen binary with `--smoke-test` on Windows, Linux (`xvfb-run`) and macOS arm64.

## Verification (PowerShell, repo root)

```powershell
.venv\Scripts\python -m pytest backend/tests -q
```
```powershell
.venv\Scripts\python -m pytest backend/tests/test_sessions_and_icons.py -q
```
```powershell
npm --prefix frontend test
```
```powershell
npm --prefix frontend run build
```
```powershell
.venv\Scripts\python -m backend.core.pdf_manual
```
```powershell
.venv\Scripts\python packaging/build.py --icons-only
```
```powershell
.venv\Scripts\python eumbra.py --smoke-test
```

## Design invariants (do not break)

1. **Non-destructive selection/styling.** Chain selection and `color` / `colour` (and other styling) must NEVER split or remove atoms from the parent molecule. Only an explicit `extract <new>, <sel>` removes atoms from the source object; `create`/crop copies.
   - Object scoping: `color green, 5FJV chain A`, `colour green, 5FJV and chain A`, `color green, 5FJV/A`, or `color green, chain A` (active object). Case-insensitive (`colour green, 5fjv Chain a`); the console log names the targeted object.
   - Coloring a single chain ALWAYS goes to a separate copy object `<parent>_chain_<X>` (e.g. `5FJV_chain_A`), created or, if it exists, recolored in place, linked by `WorkbenchObject.derivedFrom`. This includes bare `colour chain A` (auto highlight color) and single-chain parents. The only in-place cases: the target already is that chain object, or the parent is view-only (SDF/MOL2…, logged as a warning). The parent keeps 100% of its atoms and chains.
   - Z-fighting is avoided only at 3Dmol render time (`occludedChainsFor` in `lib/selection.ts`, used by `WorkbenchViewer`): while the copy is visible the parent's chain X is not drawn. Hidden or deleted copies never occlude, so the parent shows all chains with no gap. `derivedFrom` is saved in `.eumbra` files and undo snapshots.
2. **Unified 50-step Undo/Redo** must stay in sync with the backend `EditorSessionStore` through `POST /api/editor/sync-sessions`. Any new structure-mutating action must be recorded in history and restorable via sync.
3. **Safe `.eumbra` loading.** Session files are validated in an isolated staging `EditorSessionStore` (editable structures must yield `atoms > 0`) before anything touches live `SESSIONS`. Missing files → `404`, corrupted/unsupported files → `400`, and neither may damage the active scene.
4. **Never block the Windows UI thread.** `eumbra.py` must not call `SendMessageW`, touch WinForms objects (e.g. `window.native.Icon`) from background threads, or do blocking work in `shown`/`loaded` handlers. The icon is passed via `webview.start(icon=...)`; the only fallback is `platform_support.apply_windows_icon_async` (daemon thread + `PostMessageW`). `SetCurrentProcessExplicitAppUserModelID("org.eumbra.desktop")` runs before `webview.create_window`, win32 only.
5. **Alignment math.** `backend/core/superpose.py` is the single Kabsch / chain-mapping implementation: `kabsch(mobile, target)` returns a proper rotation (`det(R) = +1`) with `x' = R x + t`. Workbench `align`/`fit`/`rms`/`rms_cur` pair chains by globally optimal mapping (exhaustive up to 720 assignments, anchored Hungarian beyond), never by chain ID. Batch Analysis maps chains with USalign `-mm 1 -ter 1`, reports TM normalised by the native, and computes per-chain RMSD with an independent fit per chain pair over BLOSUM62 1:1 Cα pairs (unmatched tails excluded). `backend/tests/test_alignment_accuracy.py` must keep proving TM ≈ 1 / RMSD ≈ 0 on a permuted, rotated, tail-extended homotetramer; `test_atomic_topology_stress.py` covers messy atoms, 6/8/12-mers, paralogs, swaps, chirality, +50,000 Å and 20k-atom cases.
   - Precision: never round-trip coordinates through PDB text unless `structure_io.pdb_text_is_lossless(st)` (PDB columns only hold −999.999…9999.999 Å). Workbench fits run in float64 on per-structure-centred copies (Biopython is float32); USalign inputs are re-centred via `recentered_for_pdb` and the matrix corrected with `correct_matrix_for_shifts`.
   - Reporting: "RMSD" everywhere is **full-length** (all sequence-matched Cα, one fit). Workbench also reports PyMOL-equivalent pruned RMSD (`iterative_pruned_fit`: 5 cycles, reject d > 2 × RMSD, as in PyMOL `ExecutiveRMS`); Batch shows the USalign core. `tools/alignment_forensics.py <native> <model>` prints residue pairing, all four RMSD flavours and topology checks for any pair.
6. **Chain IDs & topology.** All chain relabelling goes through `core/chain_relabel.relabel_chains_atomic` (simultaneous renames via unique temp IDs: swaps/cycles in one step; coordinates/HETATMs untouched; colliding unmapped chains moved to a free ID and reported). Editor ops `relabel_chains` / `alter_chain` are undoable; `POST /api/editor/apply-chain-mapping` (console `match_chains`) and `POST /api/viewer/corrected-model` (Batch, `<model>_corrected.pdb`) use it. `core/topology.py` adds `topology` (status `topology_match` / `chain_ids_swapped` / `quaternary_mismatch`, PCA-projected native/model chain centroids after complex superposition) to every Batch pair. SEQ strip `sequence_mode` (`"residues"` | `"chains"`, default residues) is saved in `.eumbra`.
7. **Cross-platform guards.** Windows-only APIs/imports are guarded by `sys.platform == "win32"` (or `is_win` in the spec). Icons and frontend assets must resolve in dev and frozen (`sys._MEIPASS`) builds; `backend/tests/test_sessions_and_icons.py` checks this with mocked `sys.platform`.
