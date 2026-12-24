from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.api import auth, facts, health, llm_settings, worlds
from app.config import get_settings


def _operation_id(route: APIRoute) -> str:
    # Short, stable operation ids give readable names in the generated TS client.
    return route.name


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="World Quest API",
        version="0.1.0",
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        generate_unique_id_function=_operation_id,
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    api = APIRouter(prefix="/api")
    api.include_router(health.router)
    api.include_router(auth.router)
    api.include_router(llm_settings.router)
    api.include_router(worlds.router)
    api.include_router(facts.router)
    app.include_router(api)
    return app


app = create_app()
