# Contributing to Eumbra

Thank you for contributing to **Eumbra**!

## Development Setup

### Prerequisites
- **Python 3.11+** (tested with 3.12)
- **Node.js 20+** and `npm`

### 1. Create Virtual Environment & Install Dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
npm --prefix frontend ci
```

*(On Linux desktop environments, ensure Qt WebEngine / GTK system libraries and `qtpy PyQt6 PyQt6-WebEngine` are installed — see `.github/workflows/release.yml`.)*

### 2. Run from Source
```powershell
# Build frontend assets and launch desktop window
npm --prefix frontend run build
python eumbra.py
```

For active frontend development with HMR:
```powershell
# Terminal 1
npm --prefix frontend run dev

# Terminal 2
python eumbra.py --dev
```

## Verification & Testing

Before opening a pull request, verify all layers compile and pass:

```powershell
# 1. Type-check and bundle frontend (strict TypeScript)
npm --prefix frontend run build

# 2. Regenerate the 3-page Command Reference PDF
.\.venv\Scripts\python -m backend.core.pdf_manual

# 3. Run backend API, editor, plots, scripts & frontend self-tests
.\.venv\Scripts\python -m pytest backend/tests -q

# 4. Optional standalone package build (outputs dist/Eumbra and release archive)
.\.venv\Scripts\python packaging/build.py
```

## Guidelines
- Keep `sample_data/` and personal/benchmark datasets untracked (`sample_data/` is excluded in `.gitignore` and `packaging/eumbra.spec`). Any tests requiring `sample_data/Part III.zip` must guard with `pytest.mark.skipif`.
- Preserve `frontend` strict TypeScript checks (`tsc -b` with zero unused locals/parameters).
- Keep `packaging/` free of `__init__.py` so Python's PyPI `packaging` dependency is never shadowed during `pytest`.
- Do not commit large binaries or generated `build/` / `dist/` / `release/` artifacts.
