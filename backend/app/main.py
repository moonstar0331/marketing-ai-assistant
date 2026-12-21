import asyncio
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.api.ads import ads_router
from app.api.agent import agent_router
from app.api.campaign_workflow import campaign_workflow_router
from app.api.campaigns import build_router
from app.api.editorial import editorial_router
from app.api.editorial_followthrough import followthrough_router
from app.api.external import CHATGPT_COOKIE, external_router
from app.api.gpt_workspace import gpt_workspace_router
from app.api.instagram import instagram_router
from app.api.recovery import recovery_router
from app.api.sessions import COOKIE_NAME, SESSION_SECONDS, Sessions, csrf_token
from app.api.trash import trash_router
from app.config import Settings
from app.db.catalog import Catalog
from app.db.documents import Conflict, Documents
from app.db.recovery import Recovery
from app.db.trash import Trash
from app.db.workspace import Workspace
from app.ingestion.formats import MAX_REQUEST_BYTES
from app.services.ads import MAX_AD_FILE_BYTES, Ads
from app.services.agent import Agent
from app.services.campaign_workflow import CampaignWorkflow
from app.services.chatgpt_signin import CALLBACK_PATH
from app.services.drafts import Drafts
from app.services.external_policy import ExternalPolicy
from app.services.facts import Facts
from app.services.generation import Generation
from app.services.gpt_workspace import GPTWorkspace
from app.services.ingestion import Ingestion
from app.services.instagram import Instagram
from app.services.ollama import Ollama
from app.services.openai_api import OpenAI
from app.services.search import Search


class BrowserTicket(BaseModel):
    ticket: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


def create_app(settings: Settings, *, embedding_provider=None, extractor=None, generator=None, openai_transport=None) -> FastAPI:
    workspace = Workspace(settings.data_dir)
    recovery = Recovery(workspace)
    sessions = Sessions(workspace.database)
    ollama = Ollama(settings)
    catalog = Catalog(workspace.database)
    documents = Documents(workspace)
    ingestion = Ingestion(documents, extractor) if extractor is not None else Ingestion(documents)
    search = Search(workspace.database, settings.embedding_model, embedding_provider or ollama.embed)
    facts = Facts(workspace.database)
    drafts = Drafts(workspace.database, facts)
    ads = Ads(workspace, drafts)
    external = ExternalPolicy(workspace.database, OpenAI(settings, openai_transport))
    generation = Generation(workspace.database, facts, drafts, settings.generation_model, generator or ollama.generate, external)
    gpt_workspace = GPTWorkspace(workspace.database, external, drafts)
    campaign_workflow = CampaignWorkflow(generation, drafts)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        with recovery.exclusive_workspace():
            recovery.start()
            documents.clean_staging_files()
            workspace.recover_interrupted_jobs()
            generation.recover()
            workers = [asyncio.create_task(task) for task in (ingestion.run(), search.run(), generation.run())]
            try:
                yield
            finally:
                for worker in workers:
                    worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(KeyError)
    async def missing_record(_request: Request, _error: KeyError):
        return JSONResponse({"detail": "요청한 작업이나 자료를 찾을 수 없습니다."}, status_code=404)

    @app.exception_handler(Conflict)
    async def record_conflict(_request: Request, error: Conflict):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.middleware("http")
    async def local_browser_boundary(request: Request, call_next):
        callback = request.url.path == CALLBACK_PATH
        if callback:
            request.state.chatgpt_query = request.query_params
            request.scope["query_string"] = b""  # keep authorization codes out of server access logs
        if request.headers.getlist("host") != [settings.host]:
            return JSONResponse({"detail": "Invalid Host"}, status_code=400)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.getlist("origin") != [settings.origin]:
                return JSONResponse({"detail": "Invalid Origin"}, status_code=403)
        if request.method == "POST" and (
            request.url.path == "/api/quick"
            or (request.url.path.startswith("/api/campaigns/") and request.url.path.endswith("/documents"))
        ):
            length = request.headers.get("content-length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 10 or int(length) > MAX_REQUEST_BYTES:
                return JSONResponse(
                    {"detail": f"한 번에 최대 {MAX_REQUEST_BYTES // (1024 * 1024)}MiB까지 등록할 수 있습니다."}, status_code=413,
                )
        if request.method == "POST" and request.url.path.startswith("/api/campaigns/") and request.url.path.endswith("/ads/files"):
            length = request.headers.get("content-length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 10 or int(length) > MAX_AD_FILE_BYTES + 1024 * 1024:
                return JSONResponse({"detail": "광고 파일은 20MB 이하여야 합니다."}, status_code=413)
        if request.method == "POST" and request.url.path == "/api/gpt/import":
            length = request.headers.get("content-length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 8 or int(length) > 4 * 1024 * 1024:
                return JSONResponse({"detail": "한 대화의 텍스트는 JSON 기준 4MiB까지 가져올 수 있습니다."}, status_code=413)
        response = await call_next(request)
        if callback or request.url.path.startswith("/api/") or request.url.path == "/":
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

    def writable_session(request: Request) -> str:
        session = authenticated(request)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            supplied = request.headers.get("X-CSRF-Token", "").encode("utf-8")
            if not secrets.compare_digest(supplied, csrf_token(session).encode("ascii")):
                raise HTTPException(status_code=403, detail="Invalid CSRF token")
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
        session = writable_session(request)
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

    @app.get(CALLBACK_PATH, include_in_schema=False)
    async def chatgpt_callback(request: Request):
        outcome = await external.client.chatgpt.finish(request.state.chatgpt_query, request.cookies.get(CHATGPT_COOKIE, ""),
                                                       sessions.valid, lambda: external.set_enabled(False, False))
        response = RedirectResponse(f"/settings?chatgpt={outcome}#gpt-title", status_code=303)
        if outcome != "expired":
            response.delete_cookie(CHATGPT_COOKIE, path=CALLBACK_PATH, httponly=True, samesite="lax")
        return response

    app.include_router(build_router(catalog, documents, search, writable_session))
    app.include_router(editorial_router(catalog, documents, facts, drafts, generation, ads, writable_session))
    app.include_router(followthrough_router(drafts, writable_session))
    app.include_router(campaign_workflow_router(campaign_workflow, writable_session))
    app.include_router(agent_router(Agent(documents, campaign_workflow), writable_session, ollama.status))
    app.include_router(external_router(external, writable_session))
    app.include_router(gpt_workspace_router(gpt_workspace, writable_session))
    app.include_router(instagram_router(Instagram(documents, drafts, generation), writable_session))
    app.include_router(ads_router(catalog, ads, writable_session))
    app.include_router(recovery_router(recovery, writable_session))
    app.include_router(trash_router(Trash(workspace.database), writable_session))
    app.mount("/assets", StaticFiles(directory=settings.static_dir / "assets", check_dir=False), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/settings", include_in_schema=False)
    @app.get("/gpt", include_in_schema=False)
    @app.get("/quick", include_in_schema=False)
    @app.get("/quick/{work_id}", include_in_schema=False)
    @app.get("/campaigns", include_in_schema=False)
    @app.get("/campaigns/{campaign_id}", include_in_schema=False)
    def browser_screen():
        document = settings.static_dir / "index.html"
        if not document.is_file():
            raise HTTPException(status_code=503, detail="The browser application has not been built")
        return FileResponse(document, headers={"Cache-Control": "no-store"})

    return app


app = create_app(Settings.from_environment())
