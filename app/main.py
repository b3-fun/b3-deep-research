from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from .b3iq_client import B3IQClient, B3IQError
from .briefing import build_briefing_html, build_export_markdown
from .config import Settings, load_settings
from .db import DossierStore
from .researcher import ResearchOrchestrator

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class ResearchRequest(BaseModel):
    topic: str = Field(..., min_length=3, max_length=600)
    depth: Literal["quick", "deep"] = "deep"
    sources: list[Literal["web", "arxiv", "hn", "wikipedia"]] = Field(
        default_factory=lambda: ["web", "arxiv", "hn", "wikipedia"]
    )
    verify_with_code: bool = True


class RenderRequest(BaseModel):
    mode: Literal["screenshot", "video"] = "screenshot"
    theme: Literal["dark", "light"] = "dark"


class EvalRequest(BaseModel):
    topic: str = Field(..., min_length=3, max_length=600)
    depth: Literal["quick", "deep"] = "quick"
    sources: list[Literal["web", "arxiv", "hn", "wikipedia"]] = Field(
        default_factory=lambda: ["web", "wikipedia"]
    )
    verify_with_code: bool = False


def create_app(
    *,
    settings: Settings | None = None,
    b3iq_transport: Any = None,
) -> FastAPI:
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = DossierStore(cfg.db_path)
        client = B3IQClient(cfg, transport=b3iq_transport)
        orchestrator = ResearchOrchestrator(settings=cfg, store=store, client=client)
        app.state.settings = cfg
        app.state.store = store
        app.state.b3iq = client
        app.state.orchestrator = orchestrator
        try:
            yield
        finally:
            await orchestrator.shutdown(timeout_s=12.0)
            await client.aclose()
            store.close()

    app = FastAPI(
        title="B3 Deep Research Studio",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def add_cache_control(request: Request, call_next):
        response = await call_next(request)
        if "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "private, no-cache"
        return response

    # ------------------------------------------------------------------
    # Health & Runtime Config
    # ------------------------------------------------------------------
    @app.get("/healthz")
    async def healthz(request: Request) -> JSONResponse:
        store: DossierStore = request.app.state.store
        db_ok = store.ping()
        status_code = 200 if db_ok else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "ok": db_ok,
                "app": cfg.app_name,
                "db": "ok" if db_ok else "error",
                "model": cfg.b3iq_model,
                "auth_mode": cfg.auth_mode,
                "demo_mode": cfg.demo_mode,
            },
        )

    @app.get("/api/config")
    async def api_config() -> dict[str, Any]:
        return {
            "app": cfg.app_name,
            "model": cfg.b3iq_model,
            "auth_mode": cfg.auth_mode,
            "demo_mode": cfg.demo_mode,
            "in_sandbox": cfg.in_sandbox,
            "packs": ["io.b3os/arxiv", "io.b3os/wikipedia", "io.b3os/hacker-news"],
            "routine": "gather-sources",
            "hands_template": "code-interpreter",
        }

    # ------------------------------------------------------------------
    # Dossiers CRUD + FTS5 Search + Export
    # ------------------------------------------------------------------
    @app.get("/api/dossiers")
    async def list_dossiers(
        request: Request,
        q: str | None = Query(default=None, max_length=200),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        store: DossierStore = request.app.state.store
        items = store.list_dossiers(query=q, limit=limit)
        return {"items": items, "count": len(items), "query": q or ""}

    @app.get("/api/dossiers/{dossier_id}")
    async def get_dossier(request: Request, dossier_id: str) -> dict[str, Any]:
        store: DossierStore = request.app.state.store
        dossier = store.get_dossier(dossier_id)
        if not dossier:
            raise HTTPException(status_code=404, detail="Dossier not found")
        return dossier

    @app.delete("/api/dossiers/{dossier_id}")
    async def delete_dossier(request: Request, dossier_id: str) -> dict[str, Any]:
        store: DossierStore = request.app.state.store
        deleted = store.delete_dossier(dossier_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Dossier not found")
        return {"deleted": True, "id": dossier_id}

    @app.get("/api/dossiers/{dossier_id}/export.md")
    async def export_dossier_md(request: Request, dossier_id: str) -> PlainTextResponse:
        store: DossierStore = request.app.state.store
        dossier = store.get_dossier(dossier_id)
        if not dossier:
            raise HTTPException(status_code=404, detail="Dossier not found")
        md = build_export_markdown(dossier)
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{dossier_id}.md"',
                "Cache-Control": "private, no-cache",
            },
        )

    @app.get("/api/dossiers/{dossier_id}/export.json")
    async def export_dossier_json(request: Request, dossier_id: str) -> JSONResponse:
        store: DossierStore = request.app.state.store
        dossier = store.get_dossier(dossier_id)
        if not dossier:
            raise HTTPException(status_code=404, detail="Dossier not found")
        return JSONResponse(
            content=dossier,
            headers={
                "Content-Disposition": f'attachment; filename="{dossier_id}.json"',
                "Cache-Control": "private, no-cache",
            },
        )

    # ------------------------------------------------------------------
    # Research Execution + Live SSE Stream
    # ------------------------------------------------------------------
    @app.post("/api/research", status_code=202)
    async def start_research(request: Request, body: ResearchRequest) -> dict[str, Any]:
        orchestrator: ResearchOrchestrator = request.app.state.orchestrator
        traceparent = request.headers.get("traceparent")
        dossier = orchestrator.start_run(
            topic=body.topic,
            depth=body.depth,
            sources=list(body.sources),
            verify_with_code=body.verify_with_code,
            traceparent=traceparent,
        )
        return {
            "id": dossier["id"],
            "status": dossier["status"],
            "topic": dossier["topic"],
            "depth": dossier["depth"],
        }

    @app.get("/api/research/{dossier_id}/stream")
    async def stream_research(
        request: Request,
        dossier_id: str,
        after_seq: int = Query(default=0, ge=0),
    ) -> StreamingResponse:
        store: DossierStore = request.app.state.store
        orchestrator: ResearchOrchestrator = request.app.state.orchestrator
        dossier = store.get_dossier(dossier_id)
        if not dossier:
            raise HTTPException(status_code=404, detail="Dossier not found")

        async def event_generator():
            q = orchestrator.subscribe(dossier_id)
            last_seq = after_seq
            try:
                # 1. Replay persisted events so late subscribers/reloads see full timeline
                existing = store.list_events(dossier_id, after_seq=last_seq)
                terminal_seen = False
                for evt in existing:
                    last_seq = max(last_seq, int(evt["seq"]))
                    yield _format_sse(evt)
                    if evt["type"] in {"done", "error"}:
                        terminal_seen = True
                if terminal_seen:
                    return

                # Check if dossier finished before subscription caught up
                current = store.get_dossier(dossier_id)
                if current and current["status"] in {"completed", "failed", "canceled"} and not orchestrator.is_running(dossier_id):
                    if current["status"] == "completed":
                        yield _format_sse(
                            {
                                "seq": last_seq + 1,
                                "type": "done",
                                "payload": {"dossier_id": dossier_id, "status": "completed"},
                            }
                        )
                    else:
                        yield _format_sse(
                            {
                                "seq": last_seq + 1,
                                "type": "error",
                                "payload": current.get("error") or {"code": current["status"]},
                            }
                        )
                    return

                # 2. Stream live events with periodic heartbeats
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        evt = await asyncio.wait_for(q.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        if not orchestrator.is_running(dossier_id):
                            latest = store.get_dossier(dossier_id)
                            if latest and latest["status"] in {"completed", "failed", "canceled"}:
                                break
                        continue
                    if int(evt["seq"]) <= last_seq:
                        continue
                    last_seq = int(evt["seq"])
                    yield _format_sse(evt)
                    if evt["type"] in {"done", "error"}:
                        break
            finally:
                orchestrator.unsubscribe(dossier_id, q)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "private, no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ------------------------------------------------------------------
    # B3IQ Render Briefing Card (Screenshot / Video) + HTML View
    # ------------------------------------------------------------------
    @app.get("/dossiers/{dossier_id}/briefing", response_class=HTMLResponse)
    async def dossier_briefing_html(request: Request, dossier_id: str) -> HTMLResponse:
        store: DossierStore = request.app.state.store
        dossier = store.get_dossier(dossier_id)
        if not dossier:
            raise HTTPException(status_code=404, detail="Dossier not found")
        return HTMLResponse(
            content=build_briefing_html(dossier),
            headers={"Cache-Control": "private, no-cache"},
        )

    @app.post("/api/dossiers/{dossier_id}/render")
    async def render_dossier(
        request: Request,
        dossier_id: str,
        body: RenderRequest | None = None,
    ) -> dict[str, Any]:
        store: DossierStore = request.app.state.store
        client: B3IQClient = request.app.state.b3iq
        dossier = store.get_dossier(dossier_id)
        if not dossier:
            raise HTTPException(status_code=404, detail="Dossier not found")

        req = body or RenderRequest()
        traceparent = request.headers.get("traceparent")

        if cfg.demo_mode:
            saved = store.add_render(
                dossier_id,
                render_id=f"shot_demo_{dossier_id[-6:]}",
                mode=req.mode,
                status="succeeded",
                artifact_url=f"./dossiers/{dossier_id}/briefing",
                width=1200,
                height=675,
                content_type="text/html",
                metadata={"demo_mode": True},
            )
            return saved

        try:
            if req.mode == "video":
                fwd_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
                fwd_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc).split(",")[0].strip()
                base_origin = f"{fwd_proto}://{fwd_host}" if fwd_host else str(request.base_url).rstrip("/")
                source_url = f"{base_origin}/dossiers/{dossier_id}/briefing"
                res = await client.render_video(
                    source_url=source_url,
                    title=f"Executive research briefing for {dossier['title'][:80]}",
                    metadata={"dossier_id": dossier_id},
                    traceparent=traceparent,
                )
                result_obj = res.get("result") if isinstance(res.get("result"), dict) else {}
                artifacts = (
                    result_obj.get("artifacts")
                    if isinstance(result_obj.get("artifacts"), list)
                    else (res.get("artifacts") if isinstance(res.get("artifacts"), list) else [])
                )
                primary = artifacts[0] if artifacts and isinstance(artifacts[0], dict) else {}
                return store.add_render(
                    dossier_id,
                    render_id=str(res.get("id") or "vid_pending"),
                    mode="video",
                    status=str(res.get("status") or "queued"),
                    artifact_url=primary.get("url") or res.get("poster_url"),
                    width=primary.get("width"),
                    height=primary.get("height"),
                    content_type=primary.get("content_type") or "video/mp4",
                    metadata={"poster_url": res.get("poster_url")},
                )

            briefing_html = build_briefing_html(dossier)
            res = await client.render_screenshot(
                briefing_html,
                width=1200,
                height=675,
                dpr=2,
                fmt="png",
                theme=req.theme,
                metadata={"dossier_id": dossier_id},
                traceparent=traceparent,
            )
            result_obj = res.get("result") if isinstance(res.get("result"), dict) else {}
            artifacts = (
                res.get("artifacts")
                if isinstance(res.get("artifacts"), list)
                else (result_obj.get("artifacts") if isinstance(result_obj.get("artifacts"), list) else [])
            )
            primary = artifacts[0] if artifacts and isinstance(artifacts[0], dict) else {}
            return store.add_render(
                dossier_id,
                render_id=str(res.get("id") or "shot_unknown"),
                mode="screenshot",
                status=str(res.get("status") or "succeeded"),
                artifact_url=primary.get("url") or res.get("url"),
                width=int(res.get("width") or primary.get("width") or 1200),
                height=int(res.get("height") or primary.get("height") or 675),
                content_type=primary.get("content_type") or "image/png",
                metadata={"expires_at": primary.get("expires_at") or res.get("expires_at")},
            )
        except B3IQError as exc:
            return JSONResponse(
                status_code=502 if exc.status >= 500 else exc.status,
                content={"error": exc.to_dict()},
            )

    # ------------------------------------------------------------------
    # B3IQ Evals Endpoint (`evals/` PR Checks)
    # ------------------------------------------------------------------
    @app.post("/api/eval")
    async def run_eval(request: Request, body: EvalRequest) -> JSONResponse:
        orchestrator: ResearchOrchestrator = request.app.state.orchestrator
        traceparent = request.headers.get("traceparent")
        dossier = await orchestrator.run_sync(
            topic=body.topic,
            depth=body.depth,
            sources=list(body.sources),
            verify_with_code=body.verify_with_code,
            traceparent=traceparent,
        )
        if dossier["status"] != "completed":
            return JSONResponse(
                status_code=502,
                content={
                    "dossier_id": dossier["id"],
                    "status": dossier["status"],
                    "error": dossier.get("error"),
                },
            )
        stats = dossier.get("citation_stats") or {}
        verifs = dossier.get("verifications") or []
        return JSONResponse(
            status_code=200,
            content={
                "dossier_id": dossier["id"],
                "topic": dossier["topic"],
                "title": dossier["title"],
                "status": dossier["status"],
                "report_markdown": dossier["report_markdown"],
                "sources": [
                    {
                        "citation_index": s["citation_index"],
                        "provider": s["provider"],
                        "title": s["title"],
                        "url": s["url"],
                    }
                    for s in dossier.get("sources") or []
                ],
                "citation_count": int(stats.get("total_citations") or 0),
                "unique_citations": int(stats.get("unique_citations") or 0),
                "verified_code": bool(verifs and not verifs[0].get("error")),
            },
        )

    # ------------------------------------------------------------------
    # Static Web UI (Relative URLs + Cache-Control: private, no-cache)
    # ------------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    async def index_page() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "index.html",
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "private, no-cache"},
        )

    @app.get("/b3iq-ui.css", include_in_schema=False)
    async def b3iq_ui_css() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "b3iq-ui.css",
            media_type="text/css; charset=utf-8",
            headers={"Cache-Control": "private, no-cache"},
        )

    @app.get("/styles.css", include_in_schema=False)
    async def styles_css() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "styles.css",
            media_type="text/css; charset=utf-8",
            headers={"Cache-Control": "private, no-cache"},
        )

    @app.get("/app.js", include_in_schema=False)
    async def app_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "app.js",
            media_type="application/javascript; charset=utf-8",
            headers={"Cache-Control": "private, no-cache"},
        )

    @app.get("/manrope.woff2", include_in_schema=False)
    async def manrope_woff2() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "manrope.woff2",
            media_type="font/woff2",
            headers={"Cache-Control": "private, no-cache"},
        )

    @app.get("/geist-mono.woff2", include_in_schema=False)
    async def geist_mono_woff2() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "geist-mono.woff2",
            media_type="font/woff2",
            headers={"Cache-Control": "private, no-cache"},
        )

    return app


def _format_sse(evt: dict[str, Any]) -> str:
    event_type = str(evt.get("type") or "message")
    seq = evt.get("seq", "")
    data = json.dumps(
        {
            "seq": seq,
            "type": event_type,
            "payload": evt.get("payload") or {},
            "created_at": evt.get("created_at"),
        },
        ensure_ascii=False,
    )
    return f"id: {seq}\nevent: {event_type}\ndata: {data}\n\n"


app = create_app()
