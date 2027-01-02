# Eumbra — agent notes

Standalone structural bioinformatics desktop workbench. `APP_VERSION` is `0.3.6` (release prep; `v0.3.5` is the latest published GitHub release until the maintainer tags `v0.3.6`).

**Never run `git push` or `git tag` automatically.** Releases are cut by the maintainer (tags `v*` trigger `.github/workflows/release.yml`).

`gh` is installed and authenticated: read-only commands (e.g. `gh run list`, `gh run view --log-failed`) may be used to inspect CI logs; `git push`, `git tag`, and `gh release create` require explicit user approval.

## Architecture

- `eumbra.py` — desktop launcher. Starts the FastAPI app with uvicorn on a free `127.0.0.1` port in a daemon thread, then opens pywebview windows (main Workbench + "Fovea Plots" and native pop-out "Eumbra — Console" child windows via `DesktopCoordinator`). `JsApi` is exposed to the page as `window.pywebview.api` (native file dialogs, plots window, `open_console_window`, `close_console_window`, `set_console_on_top`). Closing the main window cleanly closes all child windows (`close_child_windows`).
  - `--dev` points the window at Vite (`localhost:5173`, backend on 8000).
  - `--smoke` runs the full GUI smoke check (writes `smoke_result.json`).
  - `--smoke-test` is headless: checks bundled assets/icons, serves `/`, a `/assets/*.js` bundle, `/api/health`, `/api/sessions/recent`, runs a Python script that starts a system program, shuts down, exits 0/1. Checked with `"--smoke-test" in argv` before argparse (macOS adds `-psn_*` flags); `EUMBRA_SMOKE_REPORT=<path>` also writes the JSON report (needed for `console=False` Windows builds). `EUMBRA_SMOKE_HOLD=<path>` keeps its server running for `scripts/check_scripts.py` until that file is deleted (10 minutes at most).
- `backend/` — FastAPI (`app.py` mounts all routers under `/api`, exposes `/api/health` and `/api/cwd`, and serves `frontend/dist`).
  - `api/` routers: `editor` (structure sessions, crop/extract, selection-scoped `save`/`export` with format validation, `sync-sessions`, `rmsd-chains`), `sessions` (`.eumbra` save/open/upload/recent), `analysis`, `batch`, `viewer` (cached batch pair superposition & corrected-model export), `fetch`, `convert`, `export`, `scripts`, `tools`, `help_docs`.
  - `core/editor.py` — `EditorSessionStore`; the live store is the module-level `SESSIONS`. Calls `st.merge_chain_parts()` and deduplicates chain summaries in first-seen order so structures with split polymer + HETATM/solvent blocks sharing chain IDs (e.g. `6PYU` `A, B, A, B`) report unique chains (`A, B`).
  - `core/rcsb_formats.py` — RCSB BinaryCIF (`.bcif`), PDBML (`.xml`), and non-coordinate payload validation.
  - `core/archives.py` — safe multi-format archive detector/extractor (`.zip`, `.tar.*`, `.7z`, `.rar`).
  - `core/pae.py` — AlphaFold2/ColabFold/AlphaFold3 PAE `.json` parser & downsampler.
  - `core/entities.py` — entities, full sequences, label numbers, glycans and annotations of a session. Every open goes through `refresh_entities` and every edit through `EditorSessionStore._finish_edit`; never clear `st.entities` or call `assign_subchains(force=True)` on a session, because mkdssp and saved mmCIF files depend on these records.
  - `core/session_file.py` — `.eumbra` format (gzip or plain JSON, `schema_version` 1).
  - `engines/` — external tool wrappers (USalign, PyMOL, VMD, BLAST, MUSCLE, Clustal, HMMER, DSSP, MODELLER) plus `lddt.py` (`cKDTree` Cα-lDDT), `rmsd.py`, and `sasa.py`.
  - `config.py` — `APP_VERSION`, resource root (`sys._MEIPASS` when frozen), user data dir (`EUMBRA_DATA_DIR` overrides).
  - `platform_support.py` — platform icons (`.ico` win32, `.icns` darwin, `.png` linux), AppUserModelID, non-blocking Windows icon fallback. **All `ctypes.windll` use lives here, behind `platform == "win32"` checks.**
- `frontend/` — React + TypeScript + Vite + 3Dmol.js. Workbench page, PyMOL-style command console (`lib/commands.ts`, `lib/autocomplete.ts`), undo/redo (`lib/workbenchHistory.ts`, `lib/workbenchSync.ts`), Plotly-based Fovea Plots.
  - **Layout & native pop-out console:** splitters write CSS custom properties (`--wb-right-w`, `--wb-console-h`, `--wb-objects-h`) on the Workbench root via rAF and commit React state + localStorage once on pointerup (Esc aborts). While a splitter drag is active, `WorkbenchViewer` gets `suspendResize` and defers the WebGL resize to one flush at the end. Clicking **Pop Out** detaches the Command Console into a dedicated native OS window (`window.pywebview.api.open_console_window` -> `/?popout=console` rendered by `ConsolePopoutPage`, or `window.open` fallback in browser dev mode) with an **Always on Top** pin toggle (`set_console_on_top`) and **Dock** button, persisting `(x, y, width, height, on_top)` in `config.json`. Cross-window state, command execution, incremental logs, and auto-redock sync over `BroadcastChannel("eumbra-console-sync")` (`lib/consoleSync.ts`, `lib/consoleDock.ts`); while popped out, the docked console and bottom splitter hide so the 3D viewport expands to full height. The superpose Objects height bonus lives in `lib/panelLayout.ts` (visual ↔ stored inverse, so the splitter tracks the cursor).
  - **Viewer interaction & presets:** Damped flick-to-spin (`spin_inertia [on|off|toggle]`, status-bar *Flick Spin*, `eumbra_wb_spin_inertia`, off by default under `prefers-reduced-motion`; `computeFlickSpinVelocity` + frame-rate-independent exponential friction `stepDampedSpin` in `cameraMath.ts`) scales initial angular velocity with pointer flick speed and smoothly decelerates to rest over ~2–4 s (stopping immediately on any pointer-down, page deactivation, hidden window, or empty scene). Presets include `Ligand` (`preset ligand`: semi-transparent protein cartoon, element-colored binding-pocket sticks within 4.5 Å of ligand, and vibrant ball-and-stick ligands). Console supports `pwd` (`/api/cwd`), `ligand`/`organic` non-water HETATM selectors, and selection-scoped `save <filepath> [, <selection_or_object>]` (`inferSaveFormat` rejects unsupported write formats such as `.mol2` with a clear supported-formats error). The orientation axes are a Canvas gizmo. `gpu` / `sysinfo` print WebGL renderer info (`lib/gpuInfo.ts`). The viewport context menu is portaled to `<body>` (an ancestor uses CSS `contain`), clamped to the window, closed when the page is deactivated or the window blurs, and its events never reach viewport handlers.
  - **Pick Atom & SEQ Strip:** every plain click toggles the clicked residue in/out of (sele) on the same object, no modifier needed (`applyPickToSelection` in `lib/pickHighlight.ts`); `SEQ: Chains` chips likewise toggle chains on/off by plain click (`nextChainSelection` & `deduplicateChains` in `lib/chainSelection.ts`). A click on another object, or on an empty (sele), starts a new (sele) with `expr: "pick"`. If a pick edits a (sele) built by a console expression (e.g. `chain A`), its `expr` becomes `"seq"`, because the expression no longer matches the residues. A click on empty space clears (sele) (a Ctrl/Cmd click that misses keeps it). Every non-empty (sele), including a single picked residue, is drawn as gold dots: `#fbbf24`, or `#d97706` on a light background (`seleDotColorFor`). Heavy-atom dots are `SELE_DOT_RADIUS` 0.25 Å and Cα dots `SELE_CA_DOT_RADIUS` 0.44 Å. There is no wireframe sphere. The SEQ strip scrolls to the picked residue once per pick. Only an empty (sele) is render-inert (`isRenderInertSele`), so `selectionsRenderEquivalent` skips the main restyle/surface effect only while (sele) stays empty.
- **Residue-profile cache (`core/plots.py`):** `compute_residue_profiles` keeps a 16-entry LRU keyed by `structure_content_fingerprint` (blake2b over metadata, chain/residue identity and every atom's name/altloc/element/xyz/B/occupancy) + name + source path, so any edit/undo/sync invalidates it exactly. Entries are stored and returned as deep copies (never hand out the cached object); `clear_residue_profile_cache()` resets it. Covered by `backend/tests/test_profile_cache.py` and the `profile_cache` phase of `scripts/stress_test.py`.
- `scripts/stress_test.py` — local end-to-end stress run (fixtures from `<DriveRoot>\Eumbra\02_Test_Data\stress_fixtures`, else temp): load, convert, batch archive, alignment/chain ops, exports, malformed input, sequential/concurrent load and profile cache; prints a `[STRESS_SUMMARY_START]…[STRESS_SUMMARY_END]` block and exits 0/1.
- `packaging/` — `build.py` (icons → PDF manual → frontend → PyInstaller → portable archive → native installer: Windows `setup.exe`, macOS `.dmg`, Linux `.deb`; `--skip-installer`), `eumbra.spec` (macOS `Info.plist` registers `.eumbra`), `eumbra.iss` (Inno Setup 6; see *Native installers* below), `assets/` (icons generated from `eumbra_icon.jpg`). `ensure_icons` also writes the transparent RGBA sidebar logo `frontend/public/eumbra-logo.png` (backdrop keyed out by `make_transparent_logo`); Vite copies it into `frontend/dist`.
- Frontend tests: `npm --prefix frontend test` bundles `src/lib/v030SelfTest.ts` and `v031SelfTest.ts` with esbuild and runs them in Node (also run from pytest).
- **Native installers.** Each OS ships a native installer next to its portable archive.
  - Windows: `-win64-setup.exe` + `.zip`.
  - macOS: `-macos-arm64.dmg` + `.zip`.
  - Linux: `-linux-x64.deb` + `.tar.gz`.
  - A missing packaging tool is logged and skipped, never a build failure.
- **macOS `.dmg`:** `build_macos_dmg` stages `Eumbra.app` (copied with `ditto`) plus an `Applications -> /Applications` symlink and runs `hdiutil create -format UDZO -fs HFS+` (3 retries on "Resource busy").
  - The `Info.plist` (`BUNDLE(info_plist=…)` in `eumbra.spec`) exports UTI `org.eumbra.session` and declares a `CFBundleDocumentTypes` entry for `eumbra` (`LSHandlerRank` Owner).
  - `EXE(argv_emulation=is_darwin)` turns Finder's open-document event into `sys.argv`. This covers the launching file only; files opened while the app is already running are not delivered.
- **Linux `.deb`:** `stage_deb_tree` + `build_linux_deb` run `dpkg-deb --root-owner-group -Zxz --build`.
  - Payload: `/opt/eumbra/{Eumbra,_internal}`, plus `/usr/bin/eumbra` (a `sh` launcher, `exec /opt/eumbra/Eumbra "$@"`).
  - Desktop integration: `/usr/share/applications/eumbra.desktop` (`Exec=/usr/bin/eumbra %f`, `MimeType=application/x-eumbra;`), `/usr/share/mime/packages/eumbra.xml`, and hicolor 256/512 icons.
  - Modes are 0755 for dirs/executables (original exec bits such as `QtWebEngineProcess` / `USalign` are preserved) and 0644 for everything else.
  - `Depends` (`DEB_DEPENDS`) holds what the bundled Qt WebEngine takes from the system, plus `libc6 (>= …)`, measured from the packaged files. README.md names the same packages for the `.tar.gz`. `scripts/check_clean_linux.py` proves the list in a plain Ubuntu image.
  - Release packages are built in the Ubuntu 22.04 image that all three workflows name with the same digest. It is the oldest supported system (glibc 2.35, GLIBCXX 3.4.30, CXXABI 1.3.13); `build.py --release` stops if a packaged file needs more. Never lower the declared version by hand, and never go back to a runner label such as `ubuntu-latest`.
  - Eumbra is not an Ubuntu application: Ubuntu 22.04 is only the build environment. The `.tar.gz` is the general Linux x64 package, the `.deb` serves Debian-based systems. Add a system dependency only if a packaged file needs it (`readelf -d`) and PyInstaller cannot pack it, and name it in `LIBRARIES` of `scripts/check_clean_linux.py`, which finds it with every package manager. Never call a distribution supported without a passed check.
  - `libgbm.so.1`, `libstdc++.so.6` and `libgcc_s.so.1` stay out of the package (`eumbra.spec`, `LINUX_SYSTEM_LIBRARIES`): the user's graphics driver needs its own versions.
  - Qt's window plugin libraries (`libxcb-icccm4`, `libxcb-keysyms1`, `libxcb-shape0`, …) must be installed on the build machine; PyInstaller then copies them. Never add libva or libpulse: only QtMultimedia needs them, which Eumbra does not use.
  - There are no maintainer scripts: dpkg triggers in `desktop-file-utils`, `shared-mime-info` and `hicolor-icon-theme` refresh the caches.
  - `Maintainer` can be overridden with `EUMBRA_DEB_MAINTAINER`.
- **Windows installer:** `packaging/eumbra.iss` → `release/Eumbra-v<ver>-win64-setup.exe`, shipped next to the portable `Eumbra-v<ver>-win64.zip`. `build.py` passes `/DMyAppVersion=<APP_VERSION>` and finds `ISCC.exe` via `$ISCC`, `PATH`, `%LOCALAPPDATA%\Programs\Inno Setup 6`, or `Program Files` (missing → logged and skipped; `--skip-installer`).
  - **Never change `AppId` `{348922AE-6874-4D88-AEA4-B7F9255499E2}`**: it is what makes upgrades happen in place, with one Apps & Features entry.
  - `PrivilegesRequired=lowest` + `PrivilegesRequiredOverridesAllowed=dialog`: per-user `%LOCALAPPDATA%\Programs\Eumbra` by default, `Program Files` for admins.
  - The `.eumbra` association uses `HKA` keys (`Eumbra.Session`, opens `"Eumbra.exe" "%1"`).
  - Upgrades wipe `{app}\_internal` first.
  - Setup closes a running app via the Restart Manager. The uninstaller has no Restart Manager support, so `[Code]` closes `Eumbra.exe` instances running from `{app}`.
  - Uninstall keeps `%LOCALAPPDATA%\Eumbra`.
- **Read-only install dir (frozen):** the app must never write inside the install directory (`…\Eumbra`, `/Applications/Eumbra.app`, `/opt/eumbra`) or `_internal`.
  - `config.get_data_dir()` (`EUMBRA_DATA_DIR` overrides) resolves to:
    - Windows: `%LOCALAPPDATA%\Eumbra`.
    - macOS: `~/Library/Application Support/Eumbra`.
    - Linux: `$XDG_DATA_HOME/eumbra` (lowercase; a relative `XDG_DATA_HOME` is ignored), default `~/.local/share/eumbra`.
  - A legacy `config.json`/`bin` from `%APPDATA%\Eumbra` or `~/.local/share/Eumbra` is copied over once.
  - `eumbra._prepare_frozen_cwd()` moves an unsuitable cwd to `~/Documents`, or `~` when Documents is missing or not writable. Unsuitable means inside `_frozen_install_root()` (the `.app` bundle on macOS, symlinks resolved on Linux) or not writable (e.g. Finder's `/`). Relative `save` paths therefore never target the install dir; a writable cwd outside it is kept.
  - `Eumbra.exe <file>.eumbra` hands the path to the Workbench through `POST /api/sessions/launch-file`, which returns it once.
  - The copy holds `_CONFIG_LOCK`, is atomic and never replaces an existing `config.json` (`backend/tests/test_config_migration.py`).
  - `backend/tests/test_frozen_paths.py` covers these rules. `backend/tests/conftest.py` fails any test that leaves a `threading.Timer` running, because it would write into a later test's data folder.
- **User scripts and external programs (frozen):** `run script.py` always runs in a process of its own (`backend/script_worker.py`; not a sandbox). Never run a user's script inside Eumbra, and never change `os.environ` or the working folder of Eumbra for one.
  - `platform_support.script_program()` names the program: Eumbra itself on Linux, `EumbraScript` next to it on Windows and macOS. `eumbra.spec` builds both from the same code. `EumbraScript` is a console program: on Windows the programs of a script share its hidden console, on macOS it skips `argv_emulation`, which would take part in Finder's events. `eumbra.py` refuses to open a window from it.
  - It ends with Eumbra, even if Eumbra is killed: `prctl` (Linux), `kqueue` (macOS), a job object with silent breakaway (Windows, `end_with_eumbra`). Programs that the script left running go on.
  - On Windows it undoes PyInstaller's `SetDllDirectory`, which started programs inherit (`leave_package_dll_folder`).
  - `scripts/check_scripts.py`, called by `check_package.py`, proves all this on every built and installed package. On Linux and macOS it also requires that no process of the package is left.
  - Start every program that is not part of the package with `subprocess_hidden_kwargs()`. It uses `platform_support.external_environment`, which gives back the user's `LD_LIBRARY_PATH`, `QT_PLUGIN_PATH` and `QML2_IMPORT_PATH`. `QtWebEngineProcess` needs the package's own values, so they stay in the main process.
  - The packaged application has no time limit for scripts; from source it is 120 s. `backend/tests/test_script_process.py` covers both ways.
- CI: `.github/workflows/ci.yml` (push/PR to `main`) and `release.yml` (tags) build USalign, Reduce and Probe (`scripts/bundle_engines.py`), run pytest and the source `--smoke-test`, build with `packaging/build.py --release`, and run `scripts/check_package.py --window` on the frozen binary on Windows, Linux (`xvfb-run`) and macOS arm64. That script hides compilers and the build's data folder, requires a Clashscore from the packaged Reduce and Probe, and opens the real window (`--smoke`); `--smoke-test` alone does not notice a missing window library. On `win64`, `release.yml` also:
  - locates `ISCC.exe`, or installs Inno Setup with `choco`;
  - builds the installer;
  - runs a silent per-user install to a Unicode path with spaces;
  - runs `check_package.py --window` on the installed exe and asserts the install directory is unchanged afterwards;
  - silently uninstalls and asserts the directory is removed;
  - publishes both `-win64-setup.exe` and `-win64.zip`.

  On `linux-x64` (`.deb`), `release.yml`:
  - checks the `dpkg-deb` contents, then runs `apt-get install ./…deb`;
  - validates the `.desktop` file and checks modes;
  - asserts that `/opt/eumbra` is not writable for the non-root runner user;
  - runs `check_package.py /usr/bin/eumbra --window`, then diffs `/opt/eumbra` before and after;
  - checks that `~/.local/share/eumbra` exists;
  - runs `dpkg -r eumbra` and asserts every installed path is gone;
  - in the job `linux-packages`, installs the `.deb` and unpacks the `.tar.gz` in plain Ubuntu 22.04, 24.04, 26.04 and Debian 12 images, opens the window and compares 23 analyses with the scientific reference (`scripts/check_clean_linux.py --analyses`). `publish` waits for it. The job `other-linux` does the same with the `.tar.gz` on Fedora, Arch Linux, openSUSE Leap and Linux Mint; `publish` does not wait for it, because those images change at any time. Both jobs need only a Linux build that passed (its output `linux_artifact`), so they also run if the Windows or macOS build failed; `publish` needs all builds and `linux-packages`, and its condition must not contain a status function such as `always()`.

  On `macos-arm64` (`.dmg`), `release.yml`:
  - runs `hdiutil verify`, then attaches with `-nobrowse -readonly`;
  - checks `Eumbra.app`, the `Applications` symlink and the read-only mount;
  - checks the `Info.plist` document type with `PlistBuddy`;
  - runs `check_package.py --window` on the app binary and checks `~/Library/Application Support/Eumbra`;
  - detaches with `scripts/detach_image.py`: the normal `hdiutil detach`, repeated only for "Resource busy", and a proof that the image is gone. The log names the process that held it. `-force` only cleans up after a failure.

  All six assets are published.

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
```powershell
.venv\Scripts\python scripts/stress_test.py
```

## Post-Implementation Review Handoff

- After completing any feature or bug fix (unless the user explicitly writes `skip claude`), run the token-minimized review pipeline as the final step:
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/claude_review.ps1
  ```
  Run it inside the sandbox by default. Only if the sandboxed run fails at a step that genuinely needs host access (writing the report to the Google Drive folder, the clipboard, or opening the interactive Claude CLI window) may that single invocation be retried with the sandbox bypass (`dangerouslyDisableSandbox: true`); never use the bypass for builds, tests, or any other command.
- Store large structural datasets, benchmark/test archives, release backups, and archived review reports in `<DriveRoot>\Eumbra` (`01_Reports`, `02_Test_Data`, `03_Release_Backups` under `G:\Drive'ım\Eumbra` or `G:\My Drive\Eumbra`) — never commit them inside the git repository.

## Design invariants (do not break)

1. **Non-destructive selection/styling.** Chain selection and `color` / `colour` (and other styling) must NEVER split or remove atoms from the parent molecule. Only an explicit `extract <new>, <sel>` removes atoms from the source object; `create`/crop copies.
   - Object scoping: `color green, 5FJV chain A`, `colour green, 5FJV and chain A`, `color green, 5FJV/A`, or `color green, chain A` (active object). Case-insensitive (`colour green, 5fjv Chain a`); the console log names the targeted object.
   - Coloring a single chain ALWAYS goes to a separate copy object `<parent>_chain_<X>` (e.g. `5FJV_chain_A`), created or, if it exists, recolored in place, linked by `WorkbenchObject.derivedFrom`. This includes bare `colour chain A` (auto highlight color) and single-chain parents. The only in-place cases: the target already is that chain object, or the parent is view-only (SDF/MOL2…, logged as a warning). The parent keeps 100% of its atoms and chains.
   - Z-fighting is avoided only at 3Dmol render time (`occludedChainsFor` in `lib/selection.ts`, used by `WorkbenchViewer`): while the copy is visible the parent's chain X is not drawn. Hidden or deleted copies never occlude, so the parent shows all chains with no gap. `derivedFrom` is saved in `.eumbra` files and undo snapshots.
2. **Unified 50-step Undo/Redo** must stay in sync with the backend `EditorSessionStore` through `POST /api/editor/sync-sessions`. Any new structure-mutating action must be recorded in history and restorable via sync.
3. **Safe `.eumbra` loading.** Session files are validated in an isolated staging `EditorSessionStore` (editable structures must yield `atoms > 0`) before anything touches live `SESSIONS`. Missing files → `404`, corrupted/unsupported files → `400`, and neither may damage the active scene.
4. **Never block the Windows UI thread.** `eumbra.py` must not call `SendMessageW`, touch WinForms objects (e.g. `window.native.Icon`) from background threads, or do blocking work in `shown`/`loaded` handlers. The icon is passed via `webview.start(icon=...)`; the only fallback is `platform_support.apply_windows_icon_async` (daemon thread + `PostMessageW`). `SetCurrentProcessExplicitAppUserModelID("org.eumbra.desktop")` runs before `webview.create_window`, win32 only.
5. **Alignment math & decoupled TM vs. RMSD engines.** `backend/core/superpose.py` is the single Kabsch / chain-mapping implementation: `kabsch(mobile, target)` returns a proper rotation (`det(R) = +1`) with `x' = R x + t`. `optimal_chain_mapping(..., objective="rmsd" | "tm")` and `compute_optimal_rmsd` search exhaustive permutations up to 6 chains (720) and multi-start MSE Hungarian beyond.
   - **Batch Analysis decoupling:** USalign (`-mm 1 -ter 1` and per-chain USalign) is strictly responsible for `Complex TM`, `Per-Chain TM`, `USalign core`, `tm_chain_mapping`, and `viewer_cache` USalign transforms (`backend/engines/usalign.py`). Complex RMSD, `complex_pruned_rmsd`, `rmsd_chain_mapping`, and per-chain full/pruned RMSD come from `compute_optimal_rmsd` (float64 Kabsch, independent of USalign TM mapping). When `tm_chain_mapping` and `rmsd_chain_mapping` differ (`mappings_diverge=True`, e.g. `2F0A`), Batch displays both, Workbench defaults to the cached USalign TM superposition frame with a `TM (USalign)` / `RMSD (Kabsch)` frame toggle in `ObjectsPanel`, and `match_chains` / Batch corrected export default to `objective="rmsd"`.
   - **Workbench commands:** `align`/`fit`/`rms`/`rms_cur`/`rms_chains`/`per_chain_rms` use float64 per-chain/global RMSD-optimal fits (`rms_chains` reports Full, Pruned, Mean, and Complex RMSD without `split_chains`; `rms`/`rms_cur` also accept `<obj>/<chain>` or `<obj> and chain <X>`). Multi-line console paste (`splitConsoleScriptLines` in `commands.ts`) executes statements sequentially (`await`), skipping blank/# comment lines while keeping `#hex` colors and quote-aware `;`.
   - **Performance (`View` batch -> Fovea 3D):** `JobManager` stores `ViewerPairCache` (pre-parsed `gemmi.Structure`s + USalign TM & float64 RMSD transforms, LRU cap 24); `/api/viewer/superpose` supports `open_sessions=True` to populate `SESSIONS` in memory; `compute_secondary_structure_5state` in `plots.py` keeps H-bonds as a sparse pair set (cKDTree candidates, no n×n matrices; it runs on every session serialization); `SequenceStrip.tsx` uses horizontal virtualization beyond 200 residues (`React.memo`). The Workbench deletes replaced/superseded pair sessions from `SESSIONS` and, on a frame/mode switch (`native_untransformed`), keeps its existing native object. Binary/text responses use `Response(content=...)`, never `StreamingResponse(BytesIO)` (line-by-line sends). Fovea 3D shows TM and RMSD together in `PairSummaryCard` (secondary pair tools under its Actions menu).
   - `backend/tests/test_alignment_accuracy.py` must keep proving TM ≈ 1 / RMSD ≈ 0 on a permuted, rotated, tail-extended homotetramer; `test_atomic_topology_stress.py` covers messy atoms, 6/8/12-mers, paralogs, swaps, chirality, +50,000 Å and 20k-atom cases. `test_app_stress.py` covers 30k–50k-atom 8/12-mers (mapping time, SS memory), viewer-cache LRU/load storms, undo/redo storms, hostile inputs and concurrent API traffic (`EUMBRA_STRESS_REPORT=<file>` writes the measurements).
   - Precision: never round-trip coordinates through PDB text unless `structure_io.pdb_text_is_lossless(st)` (PDB columns only hold −999.999…9999.999 Å). Workbench fits run in float64 on per-structure-centred copies (Biopython is float32); USalign inputs are re-centred via `recentered_for_pdb` and the matrix corrected with `correct_matrix_for_shifts`.
   - Reporting: "RMSD" everywhere is **full-length** (all sequence-matched Cα, one fit). Workbench also reports PyMOL-equivalent pruned RMSD (`iterative_pruned_fit`: 5 cycles, reject d > 2 × RMSD, as in PyMOL `ExecutiveRMS`); Batch shows `USalign core` plus `Complex_Pruned_RMSD`. `tools/alignment_forensics.py <native> <model>` prints residue pairing, all four RMSD flavours and topology checks for any pair.
6. **Chain IDs & topology.** All chain relabelling goes through `core/chain_relabel.relabel_chains_atomic` (simultaneous renames via unique temp IDs: swaps/cycles in one step; coordinates/HETATMs untouched; colliding unmapped chains moved to a free ID and reported). Editor ops `relabel_chains` / `alter_chain` are undoable; `POST /api/editor/apply-chain-mapping` (console `match_chains`) and `POST /api/viewer/corrected-model` (Batch, `<model>_corrected.pdb`) use it. `POST /api/editor/{sid}/rename-chains` (Fovea 3D Rename / Swap Chains dialog) is the strict variant: rejects unknown sources, invalid/duplicate targets and no-ops with 400 instead of displacing chains, keeps ID order for pure permutations, one undo step. `core/topology.py` adds `topology` (status `topology_match` / `chain_ids_swapped` / `quaternary_mismatch`, PCA-projected native/model chain centroids after complex superposition) to every Batch pair. SEQ strip `sequence_mode` (`"residues"` | `"chains"`, default residues) is saved in `.eumbra`.
7. **Cross-platform guards.** Windows-only APIs/imports are guarded by `sys.platform == "win32"` (or `is_win` in the spec). Icons and frontend assets must resolve in dev and frozen (`sys._MEIPASS`) builds; `backend/tests/test_sessions_and_icons.py` checks this with mocked `sys.platform`.
