from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.db import create_engine_from_settings, create_sessionmaker
from app.core.email import LoggingEmailSender
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.request_id import RequestIdMiddleware
from app.modules.auth.router import router as auth_router
from app.modules.health.router import router as health_router
from app.modules.users.router import router as users_router

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="Tour Packages Marketplace API", version="0.1.0")
    app.state.settings = settings
    app.state.engine = create_engine_from_settings(settings)
    app.state.sessionmaker = create_sessionmaker(app.state.engine)
    app.state.email_sender = LoggingEmailSender()
    register_exception_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health_router)
    app.include_router(auth_router, prefix=API_PREFIX)
    app.include_router(users_router, prefix=API_PREFIX)
    return app
