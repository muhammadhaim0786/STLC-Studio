from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from . import models
from .api.routes import router
from .core.config import settings
from .db import SessionLocal, engine
from .seed import seed


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """PRD Sec. 14 application security headers."""

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'"
        return response


app = FastAPI(title="STLC Studio", version="0.6.0")
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


@app.on_event("startup")
def on_startup():
    models.Base.metadata.create_all(bind=engine)
    _ensure_columns()
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()


def _ensure_columns():
    """Migration-free schema growth: create_all never alters an existing
    table, so columns added to models in later builds (Build 4:
    projects.github_repo, stories.external_*) are backfilled here with a
    plain ALTER TABLE on databases created by earlier builds."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table in models.Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue  # create_all just made it, with every column
            have = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in have:
                    continue
                col_type = column.type.compile(dialect=engine.dialect)
                conn.execute(text(
                    f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}'))


@app.get("/health")
def health():
    return {"status": "ok", "service": "stlc-studio"}
