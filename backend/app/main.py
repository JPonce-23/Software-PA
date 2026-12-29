"""FastAPI application for the ProyectoNucleo target architecture."""

import asyncio

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, InternalError, StatementError, TimeoutError as SQLTimeoutError
from psycopg2 import Error as PostgreSQLError

from .config import AUTH_SETTINGS
from .database import POOL_OVERFLOW, POOL_SIZE, POOL_TIMEOUT, SessionLocal
from .routers import (
    audit,
    authentication,
    documents,
    domain,
    geospatial_imports,
    reporting,
    users,
)
from .services import authentication as authentication_service
from .safe_logging import SafeDiagnosticsMiddleware, log_request_error
from .http_security import ErrorHeadersMiddleware, ErrorJSONResponse

app = FastAPI(
    title="SOFTWARE-PA",
    description="Seguimiento administrativo por ProyectoNucleo",
    version="2.0.0",
    docs_url=None if AUTH_SETTINGS.environment == "production" else "/docs",
    redoc_url=None if AUTH_SETTINGS.environment == "production" else "/redoc",
    openapi_url=None if AUTH_SETTINGS.environment == "production" else "/openapi.json",
)


@app.middleware("http")
async def csrf_cookie_guard(request, call_next):
    unsafe = request.method in {"POST", "PUT", "PATCH", "DELETE"}
    if not unsafe or not request.url.path.startswith("/api/"):
        return await call_next(request)
    origin = request.headers.get("origin")
    if request.url.path == "/api/auth/sesiones":
        if origin not in AUTH_SETTINGS.allowed_origins:
            return JSONResponse(status_code=403, content={"detail": "Origen no permitido"})
        return await call_next(request)
    session_token = request.cookies.get(AUTH_SETTINGS.session_cookie_name)
    if not session_token:
        return await call_next(request)
    csrf_cookie = request.cookies.get(AUTH_SETTINGS.csrf_cookie_name)
    csrf_header = request.headers.get("x-csrf-token")
    if (
        origin not in AUTH_SETTINGS.allowed_origins
        or not csrf_cookie
        or not csrf_header
        or csrf_cookie != csrf_header
    ):
        return JSONResponse(
            status_code=403, content={"detail": "Protección CSRF inválida"}
        )
    db = SessionLocal()
    try:
        valid = authentication_service.validate_csrf(db, session_token, csrf_header)
    finally:
        db.close()
    if not valid:
        return JSONResponse(
            status_code=403, content={"detail": "Protección CSRF inválida"}
        )
    return await call_next(request)


# Wait outside the synchronous worker threads. Otherwise a burst can occupy
# every thread with pool checkouts while existing requests need one to finish.
_api_slots = asyncio.BoundedSemaphore(POOL_SIZE + POOL_OVERFLOW)


@app.middleware("http")
async def limit_database_concurrency(request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    try:
        await asyncio.wait_for(_api_slots.acquire(), timeout=POOL_TIMEOUT)
    except TimeoutError as exc:
        return connection_pool_timeout_handler(request, exc)
    try:
        # call_next returns at response headers, before a slow download.
        return await call_next(request)
    finally:
        _api_slots.release()


# CORS must also cover responses returned directly by the CSRF guard.
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(AUTH_SETTINGS.allowed_origins),
    allow_credentials=True,
    allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key", "Range", "If-Range"],
    expose_headers=["X-Total-Count", "Idempotency-Key", "Idempotency-Replayed",
                    "X-Document-Operation-Id", "X-Document-Operation-State", "Retry-After",
                    "X-Document-Error-Code", "Content-Disposition", "Content-Range",
                    "Accept-Ranges", "ETag", "Last-Modified"],
)

@app.exception_handler(IntegrityError)
@app.exception_handler(InternalError)
@app.exception_handler(DBAPIError)
def database_error_handler(request, exc):
    category = ("database_integrity" if isinstance(exc, IntegrityError) else
                "database_internal" if isinstance(exc, InternalError) else "database_error")
    log_request_error(request.scope, category, 409)
    return JSONResponse(
        status_code=409,
        content={"detail": "La operación entra en conflicto con la integridad de los datos."},
    )


@app.exception_handler(SQLTimeoutError)
def connection_pool_timeout_handler(request, exc):
    # No exception text/SQL, retry loop, or automatic replay of the operation.
    log_request_error(request.scope, "database_pool_timeout", 503)
    return ErrorJSONResponse(status_code=503, content={"detail": "Servicio temporalmente no disponible"})


@app.exception_handler(Exception)
def global_exception_handler(request, exc):
    # Exceptions in user middleware (including CSRF) bypass ExceptionMiddleware.
    if isinstance(exc, SQLTimeoutError):
        return connection_pool_timeout_handler(request, exc)
    category = ("database_statement" if isinstance(exc, StatementError) else
                "database_driver" if isinstance(exc, PostgreSQLError) else "internal_error")
    log_request_error(request.scope, category, 500)
    return ErrorJSONResponse(status_code=500, content={"detail": "Error interno del servidor"})


app.include_router(authentication.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(audit.router, prefix="/api")
app.include_router(domain.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(geospatial_imports.router, prefix="/api")
app.include_router(reporting.router, prefix="/api")


@app.get("/", tags=["Sistema"])
def root():
    return {"service": "SOFTWARE-PA", "model": "ProyectoNucleo", "version": "2.0.0"}


@app.get("/health", tags=["Sistema"])
def health():
    db = SessionLocal()
    try:
        version = db.execute(
            text("SELECT max(version::integer) FROM schema_migrations")
        ).scalar_one()
    finally:
        db.close()
    return {"status": "ok", "schema": version}

from .routers import fifonafe_tracking
app.include_router(fifonafe_tracking.router, prefix="/api")

app.add_middleware(ErrorHeadersMiddleware)
app.add_middleware(SafeDiagnosticsMiddleware, routes=app.routes)
