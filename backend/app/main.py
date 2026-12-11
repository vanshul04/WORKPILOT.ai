"""FastAPI application entrypoint for WorkPilot AI."""

from contextlib import asynccontextmanager
import logging
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.schemas import ErrorDetail, ErrorEnvelope
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.db.session import (
    build_engine,
    ensure_owner_user,
    get_session_factory,
    init_database,
    seed_default_users,
)

_HTTP_CODE_MAP = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    501: "NOT_IMPLEMENTED",
    503: "SERVICE_UNAVAILABLE",
}


def configure_logging(level: str = "INFO") -> None:
    """Configure structured console logging without exposing secrets."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        engine = build_engine(cfg)
        init_database(engine)
        session_factory = get_session_factory(engine)
        db = session_factory()
        try:
            if cfg.local_dev_auth_enabled and cfg.app_env.strip().lower() != "production":
                seed_default_users(db, integration_mode=cfg.integrations_provider.value)
            else:
                ensure_owner_user(db, cfg)
        finally:
            db.close()
        yield

    application = FastAPI(
        title=cfg.app_name,
        version="0.2.0",
        description="WorkPilot AI control plane and workspace automation backend.",
        debug=cfg.app_debug,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-Id") or f"req_{uuid4().hex[:12]}"
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = req_id
        return response

    @application.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        code = _HTTP_CODE_MAP.get(exc.status_code, "HTTP_ERROR")
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code=code,
                message=str(exc.detail),
                request_id=getattr(request.state, "request_id", None),
            )
        )
        return JSONResponse(status_code=exc.status_code, content=envelope.model_dump())

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message="Request validation failed.",
                details={"errors": exc.errors()},
                request_id=getattr(request.state, "request_id", None),
            )
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=envelope.model_dump(mode="json"),
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logging.getLogger("workpilot.api").exception("Unhandled server exception: %s", type(exc).__name__)
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected internal error occurred.",
                request_id=getattr(request.state, "request_id", None),
            )
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=envelope.model_dump(),
        )

    application.include_router(api_v1_router, prefix=cfg.api_v1_prefix)
    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: cfg
    return application


app = create_app()
