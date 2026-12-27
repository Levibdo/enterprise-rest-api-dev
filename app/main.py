from fastapi import FastAPI

from app import openapi
from app.config import Settings
from app.errors import install_errors
from app.repository import MemoryRepository
from app.routes import public, router


def create_app() -> FastAPI:
    settings = Settings.load()
    app = FastAPI(title="API comercial", version="0.1.0", debug=False,
                  description=openapi.DESCRIPTION, openapi_tags=openapi.TAGS,
                  swagger_ui_parameters={"persistAuthorization": False, "validatorUrl": None})
    app.state.settings = settings
    app.state.signing_key = None
    app.state.repository = MemoryRepository()
    install_errors(app)
    app.include_router(router)
    app.include_router(public)
    openapi.customize(app)
    return app


def create_postgres_app() -> FastAPI:
    """Fábrica do Compose, sem fallback em memória em caso de erro."""
    from contextlib import asynccontextmanager

    from app.postgres import PostgresRepository, make_engine

    from app.auth import signing_key

    key = signing_key()
    engine = make_engine()

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            engine.dispose()

    app = create_app()
    app.router.lifespan_context = lifespan
    app.state.signing_key = key
    app.state.repository = PostgresRepository(engine)
    return app
