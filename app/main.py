"""
FastAPI application factory.
"""
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from app.core.database import init_db
from app.core.logging import setup_logging, get_logger
from app.core.config import settings
from app.routes import (
    ollama_routes,
    chat_routes,
    data_routes,
    settings_routes,
    dashboard_routes,
    voice_routes,
    notification_routes,
    workspace_routes,
    setup_routes,
    workflow_routes,
    vault_routes,
    reference_routes,
    integration_routes,
    bonsai_routes,
    document_routes,
    runtime_routes,
)
from app.services.scheduler_service import scheduler_service

logger = get_logger(__name__)


def create_app() -> FastAPI:
    setup_logging(settings.APP_LOG_LEVEL)

    app = FastAPI(
        title="Clanker",
        description="Local AI Desktop Assistant",
        version="1.0.0",
        docs_url="/docs" if settings.APP_DEBUG else None,
        redoc_url=None,
    )

    # Restrict CORS to localhost origins when bound locally; allow wildcard only when explicitly bound to all interfaces
    is_loopback = settings.APP_HOST in ("127.0.0.1", "localhost", "::1")
    allowed_origins = (
        [
            f"http://127.0.0.1:{settings.APP_PORT}",
            f"http://localhost:{settings.APP_PORT}",
        ]
        if is_loopback
        else ["*"]
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API routers
    app.include_router(ollama_routes.router)
    app.include_router(chat_routes.router)
    app.include_router(data_routes.router)
    app.include_router(settings_routes.router)
    app.include_router(dashboard_routes.router)
    app.include_router(voice_routes.router)
    app.include_router(notification_routes.router)
    app.include_router(workspace_routes.router)
    app.include_router(setup_routes.router)
    app.include_router(workflow_routes.router)
    app.include_router(vault_routes.router)
    app.include_router(reference_routes.router)
    app.include_router(integration_routes.router)
    app.include_router(bonsai_routes.router)
    app.include_router(document_routes.router)
    app.include_router(runtime_routes.router)
    app.include_router(runtime_routes.media_router)

    # Serve static frontend
    static_dir = Path("frontend")
    if static_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(static_dir / "assets")), name="assets")

        @app.get("/")
        async def serve_index():
            return FileResponse(str(static_dir / "index.html"))

        @app.get("/{path:path}")
        async def serve_spa(path: str):
            # Never mask missing API endpoints with 200 OK index.html
            if path == "api" or path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found")
            static_root = static_dir.resolve()
            file_path = (static_root / path).resolve()
            if file_path.is_relative_to(static_root) and file_path.exists() and file_path.is_file():
                return FileResponse(str(file_path))
            return FileResponse(str(static_root / "index.html"))

    @app.on_event("startup")
    async def startup():
        # Ensure required directories exist
        Path("data").mkdir(exist_ok=True)
        Path("logs").mkdir(exist_ok=True)
        Path("config").mkdir(exist_ok=True)
        init_db()
        scheduler_service.start()

        # Warm up Ollama model in GPU VRAM asynchronously with a brief delay so startup health checks complete first
        import asyncio
        from app.services.ollama_service import ollama_service
        async def _warmup():
            await asyncio.sleep(2.0)
            await ollama_service.preload_model()
        asyncio.create_task(_warmup())

        logger.info(f"Clanker started — http://{settings.APP_HOST}:{settings.APP_PORT}")

    @app.on_event("shutdown")
    async def shutdown():
        scheduler_service.stop()
        try:
            from app.services.terminal_service import terminal_service
            terminal_service.cleanup_all()
        except Exception:
            pass
        try:
            from app.runtime.dsh_adapter import dsh_runtime_adapter
            await dsh_runtime_adapter.stop()
        except Exception:
            pass

    return app


app = create_app()
