"""FastAPI application factory for Eumbra."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import analysis, batch, convert, editor, export, fetch, help_docs, scripts, sessions, tools, viewer
from .config import APP_VERSION, get_frontend_dist_dir, get_sample_zip_path
from .engines.usalign import USALIGN_ENGINE


def create_app() -> FastAPI:
    """Create and configure the Eumbra FastAPI application."""
    app = FastAPI(title="Eumbra — Structural Bioinformatics Workbench", version=APP_VERSION)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api_router = APIRouter(prefix="/api")

    @api_router.get("/health")
    def health_check():
        usalign_exe, _ = USALIGN_ENGINE.find_executable()
        return {
            "status": "ok",
            "app": "Eumbra",
            "version": APP_VERSION,
            "sample_available": get_sample_zip_path().exists(),
            "usalign_available": usalign_exe is not None,
        }

    @api_router.get("/cwd")
    def get_working_directory():
        return {"cwd": str(Path.cwd().resolve())}

    api_router.include_router(tools.router)
    api_router.include_router(batch.router)
    api_router.include_router(viewer.router)
    api_router.include_router(editor.router)
    api_router.include_router(sessions.router)
    api_router.include_router(analysis.router)
    api_router.include_router(scripts.router)
    api_router.include_router(fetch.router)
    api_router.include_router(convert.router)
    api_router.include_router(export.router)
    api_router.include_router(help_docs.router)

    app.include_router(api_router)

    dist_dir = get_frontend_dist_dir()
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        no_cache_headers = {
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        }

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API route not found")
            dist_root = dist_dir.resolve()
            candidate = (dist_dir / full_path).resolve()
            inside = candidate == dist_root or candidate.is_relative_to(dist_root)
            if full_path and inside and candidate.is_file():
                return FileResponse(str(candidate))
            # A missing static file (e.g. /missing.png) is a real 404, not the SPA shell;
            # extension-less paths are client-side routes and get index.html.
            last_segment = full_path.rsplit("/", 1)[-1]
            if "." in last_segment:
                raise HTTPException(status_code=404, detail="Static file not found")
            return FileResponse(str(dist_dir / "index.html"), headers=no_cache_headers)

    return app


app = create_app()
