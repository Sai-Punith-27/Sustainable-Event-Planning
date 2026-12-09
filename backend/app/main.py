from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.core.database import engine, get_db
from backend.app.core.db_safety import (
    UnsupportedDatabaseEngineError,
    is_production_like_environment,
    validate_runtime_database_safety,
)
from backend.app.core.security_config import (
    ProductionConfigurationError,
    validate_production_security_configuration,
)

from backend.app.core.config import settings
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.events import router as events_router
from backend.app.api.routes.plans import router as plans_router
from backend.app.api.routes.budget import router as budget_router
from backend.app.api.routes.assumptions import router as assumptions_router
from backend.app.api.routes.planning import router as planning_router
from backend.app.api.routes.pricing import router as pricing_router
from backend.app.api.routes.recommendations import router as recommendations_router
from backend.app.api.routes.auth import router as auth_router
from backend.app.api.routes.setup import router as setup_router
from backend.app.api.routes.invitations import router as invitations_router
from backend.app.api.routes.memberships import router as memberships_router
from backend.app.api.routes.admin import router as admin_router

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Modular, scalable backend for the AI-Based Sustainable Event Planning Assistant.",
    version="0.1.0",
    debug=settings.DEBUG,
)

# Configure Cross-Origin Resource Sharing (CORS)
if settings.ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Root-level health endpoint
@app.get("/health", tags=["Health"])
def root_health():
    """Health endpoint at root."""
    return {"status": "ok"}


# API Router organization under /api/v1
api_v1_prefix = settings.API_V1_STR

app.include_router(health_router, prefix=api_v1_prefix)
app.include_router(events_router, prefix=api_v1_prefix)
app.include_router(plans_router, prefix=api_v1_prefix)
app.include_router(budget_router, prefix=api_v1_prefix)
app.include_router(assumptions_router, prefix=api_v1_prefix)
app.include_router(planning_router, prefix=api_v1_prefix)
app.include_router(pricing_router, prefix=api_v1_prefix)
app.include_router(recommendations_router, prefix=api_v1_prefix)
app.include_router(recommendations_router, prefix=f"{api_v1_prefix}/planning")
app.include_router(auth_router, prefix=api_v1_prefix)
app.include_router(setup_router, prefix=api_v1_prefix)
app.include_router(invitations_router, prefix=api_v1_prefix)
app.include_router(memberships_router, prefix=api_v1_prefix)
app.include_router(admin_router, prefix=api_v1_prefix)


@app.on_event("startup")
def _validate_runtime_database_safety() -> None:
    """
    Enforces production configuration security, PostgreSQL dialect, and non-superuser
    runtime role safety on application startup.
    When an automated test replaces `get_db` in non-production environments, live
    PostgreSQL socket probing is skipped so isolated offline tests run cleanly.
    """
    has_db_override = get_db in app.dependency_overrides
    skip_probe = has_db_override and not is_production_like_environment()
    validate_production_security_configuration(settings)
    validate_runtime_database_safety(
        bind_engine=engine,
        skip_live_role_probe=skip_probe,
    )


@app.exception_handler(UnsupportedDatabaseEngineError)
async def _handle_unsupported_db_engine(
    _request: Request,
    exc: UnsupportedDatabaseEngineError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": str(exc)},
    )
