import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.api.sessions import COOKIE_NAME, SESSION_SECONDS, Sessions, csrf_token
from app.config import Settings
from app.db.workspace import Workspace
from app.services.ollama import Ollama


class BrowserTicket(BaseModel):
    ticket: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


def create_app(settings: Settings) -> FastAPI:
    workspace = Workspace(settings.data_dir)
    sessions = Sessions(workspace.database)
    ollama = Ollama(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        workspace.initialize()
        workspace.recover_interrupted_jobs()
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_browser_boundary(request: Request, call_next):
        if request.headers.getlist("host") != [settings.host]:
            return JSONResponse({"detail": "Invalid Host"}, status_code=400)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.getlist("origin") != [settings.origin]:
                return JSONResponse({"detail": "Invalid Origin"}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def authenticated(request: Request) -> str:
        session = request.cookies.get(COOKIE_NAME, "")
        if len(session) != 43 or not sessions.valid(session):
            raise HTTPException(status_code=401, detail="A local browser session is required")
        return session

    @app.get("/api/health")
    def health():
        return {"state": "ready"}

    @app.post("/api/session")
    def open_session(payload: BrowserTicket, response: Response):
        session = sessions.exchange(payload.ticket)
        if session is None:
            raise HTTPException(status_code=401, detail="The browser ticket is invalid or expired")
        response.set_cookie(COOKIE_NAME, session, max_age=SESSION_SECONDS, httponly=True, samesite="strict", path="/api")
        return {"csrfToken": csrf_token(session)}

    @app.get("/api/session")
    def session_status(request: Request):
        return {"csrfToken": csrf_token(authenticated(request))}

    @app.delete("/api/session", status_code=204)
    def close_session(request: Request):
        session = authenticated(request)
        supplied = request.headers.get("X-CSRF-Token", "").encode("utf-8")
        if not secrets.compare_digest(supplied, csrf_token(session).encode("ascii")):
            raise HTTPException(status_code=403, detail="Invalid CSRF token")
        sessions.revoke(session)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE_NAME, path="/api", httponly=True, samesite="strict")
        return response

    @app.get("/api/status")
    async def system_status(request: Request):
        authenticated(request)
        return {
            "workspace": {"directory": str(workspace.directory), "storage": "SQLite"},
            "ollama": await ollama.status(),
        }

    app.mount("/assets", StaticFiles(directory=settings.static_dir / "assets", check_dir=False), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/campaigns", include_in_schema=False)
    @app.get("/campaigns/{campaign_id}", include_in_schema=False)
    def browser_screen():
        document = settings.static_dir / "index.html"
        if not document.is_file():
            raise HTTPException(status_code=503, detail="The browser application has not been built")
        return FileResponse(document, headers={"Cache-Control": "no-store"})

    return app


app = create_app(Settings.from_environment())
