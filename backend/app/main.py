from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.modules.health.router import router as health_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Tour Packages Marketplace API", version="0.1.0")
    app.state.settings = settings
    app.include_router(health_router)
    return app
