"""FastAPI application factory and entrypoint.

``create_app`` builds a fully wired application from a ``Settings`` object. It
takes settings as an argument rather than reading globals so that tests can
build an app pointed at a scratch database.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend import __version__
from backend.api.router import api_router
from backend.core.config import Settings, get_settings
from backend.core.error_handlers import register_error_handlers
from backend.core.logging import configure_logging
from backend.database.session import Database

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application.

    Args:
        settings: Configuration to use. Defaults to the environment-derived
            settings singleton.

    Returns:
        A configured application instance.
    """
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Create the database engine on startup and dispose it on shutdown."""
        logger.info("Starting %s v%s in %s", settings.app_name, __version__, settings.environment)
        app.state.database = Database(settings)
        try:
            yield
        finally:
            await app.state.database.dispose()
            logger.info("Shutdown complete")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Backend API for the car body workshop management system.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_error_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


# Note: no module-level ``app = create_app()``. Settings now include a required
# secret with no default, so building the app at import time would make this
# module un-importable without a fully configured environment — including in
# tests, which supply their own settings. Serve it with uvicorn's factory mode:
#     uvicorn backend.main:create_app --factory


def main() -> None:
    """Run the API with uvicorn. Used by ``python -m backend.main``."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "backend.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )


if __name__ == "__main__":
    main()
