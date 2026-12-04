import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import signal
import threading
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import uvicorn

import app_launcher
import bridge
import db
import personas

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
SERVER_HOST = os.getenv("SERVER_HOST", "0.0.0.0").strip() or "0.0.0.0"
SERVER_PORT = int(os.getenv("SERVER_PORT", "8000"))


class AskRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=2000)
    speak: bool = True


class TurnPatchRequest(BaseModel):
    starred: bool | None = None
    tags: str | None = None
    note: str | None = None


class SettingsPatchRequest(BaseModel):
    bot_name: str | None = Field(default=None, max_length=40)
    bot_full_name: str | None = Field(default=None, max_length=160)
    user_title: str | None = Field(default=None, max_length=40)
    creator_name: str | None = Field(default=None, max_length=80)
    bot_personality: str | None = Field(default=None, max_length=240)


class AppOpenRequest(BaseModel):
    app_name: str = Field(..., min_length=1, max_length=120)


class WebsiteOpenRequest(BaseModel):
    target: str = Field(..., min_length=1, max_length=300)
    kind: str = Field(default="url", pattern="^(url|google|youtube)$")


class MediaControlRequest(BaseModel):
    action: str = Field(..., pattern="^(play_pause|pause|resume|play|next|previous|volume_up|volume_down|mute)$")


class PersonaRequest(BaseModel):
    persona_id: str = Field(..., min_length=1, max_length=40)


def create_app(
    *,
    db_path: Path | str = db.DEFAULT_DB_PATH,
    controller: bridge.VoiceAssistantController | None = None,
    start_bridge: bool | None = None,
) -> FastAPI:
    resolved_db = Path(db_path)
    should_start_bridge = (
        start_bridge
        if start_bridge is not None
        else os.getenv("RUN_BRIDGE", "1").strip() != "0"
    )

    state: dict[str, Any] = {
        "controller": controller,
        "loop": None,
        "ws_queues": set(),
        "stop_event": threading.Event(),
        "worker_thread": None,
    }

    def broadcast_event(event: dict[str, Any]) -> None:
        loop = state["loop"]
        if loop is None or loop.is_closed():
            return

        def _enqueue() -> None:
            for queue in list(state["ws_queues"]):
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    pass

        try:
            loop.call_soon_threadsafe(_enqueue)
        except RuntimeError:
            pass

    def _on_idle_shutdown() -> None:
        state["stop_event"].set()
        if should_start_bridge:
            try:
                signal.raise_signal(signal.SIGINT)
            except Exception:
                pass

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init_db(resolved_db)
        state["loop"] = asyncio.get_running_loop()

        if state["controller"] is None:
            wait_ui = should_start_bridge and (
                os.getenv("PIPPO_WAIT_FOR_UI", "1").strip() != "0"
            )
            state["controller"] = bridge.VoiceAssistantController(
                db_path=resolved_db,
                on_event=broadcast_event,
                on_idle_timeout=_on_idle_shutdown,
                wait_for_ui_wake=wait_ui,
                isolate_guest_memory=True,
            )
        else:
            state["controller"].on_event = broadcast_event
            state["controller"].on_idle_timeout = _on_idle_shutdown

        if should_start_bridge and state["controller"] is not None:
            worker = threading.Thread(
                target=state["controller"].run,
                kwargs={"stop_event": state["stop_event"]},
                daemon=True,
                name="voice-bridge-worker",
            )
            state["worker_thread"] = worker
            worker.start()

        try:
            yield
        finally:
            broadcast_event({"type": "shutdown", "reason": "server_stopped"})
            if state["ws_queues"]:
                await asyncio.sleep(0.15)
            state["stop_event"].set()
            worker = state["worker_thread"]
            if worker is not None and worker.is_alive():
                worker.join(timeout=3.0)
            state["loop"] = None

    app = FastAPI(
        title="PIPPO AI Voice Assistant API",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _require_controller() -> bridge.VoiceAssistantController:
        ctrl = state["controller"]
        if ctrl is None:
            raise HTTPException(status_code=503, detail="Bridge controller not initialized.")
        return ctrl

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        ctrl = state["controller"]
        return {
            "ok": True,
            "status": ctrl.status if ctrl is not None else "INIT",
            "db_path": str(resolved_db),
        }

    @app.post("/api/shutdown")
    async def shutdown_route() -> dict[str, Any]:
        broadcast_event({"type": "shutdown", "reason": "api_shutdown"})
        state["stop_event"].set()

        def _trigger_exit() -> None:
            try:
                signal.raise_signal(signal.SIGINT)
            except Exception:
                pass

        threading.Timer(0.15, _trigger_exit).start()
        return {"ok": True}

    @app.get("/api/status")
    def get_status() -> dict[str, Any]:
        return _require_controller().get_status()

    @app.get("/api/settings")
    def get_settings() -> dict[str, str]:
        return _require_controller().get_settings()

    @app.patch("/api/settings")
    async def patch_settings(req: SettingsPatchRequest) -> dict[str, Any]:
        ctrl = _require_controller()
        try:
            updated = await asyncio.to_thread(
                ctrl.update_identity,
                bot_name=req.bot_name,
                bot_full_name=req.bot_full_name,
                user_title=req.user_title,
                creator_name=req.creator_name,
                bot_personality=req.bot_personality,
            )
            return {"settings": updated}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/sessions")
    def get_sessions(limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
        return {"items": db.list_sessions(limit=limit, db_path=resolved_db)}

    @app.get("/api/turns")
    def list_turns(
        q: str = Query(default=""),
        starred: bool = Query(default=False),
        source: str | None = Query(default=None),
        session_id: int | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        items, total = db.list_turns_with_total(
            query=q,
            starred_only=starred,
            source=source,
            session_id=session_id,
            limit=limit,
            offset=offset,
            db_path=resolved_db,
        )
        return {"items": items, "total": total}

    @app.post("/api/ask")
    async def ask_bot(req: AskRequest) -> dict[str, Any]:
        ctrl = _require_controller()
        clean = req.prompt.strip()
        if not clean:
            raise HTTPException(status_code=400, detail="Prompt cannot be empty.")
        try:
            turn = await asyncio.to_thread(
                ctrl.ask_text, clean, speak=req.speak, source="desktop"
            )
            return {"turn": turn}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/voice")
    async def ask_voice(
        request: Request,
        speak: bool = Query(default=True),
    ) -> dict[str, Any]:
        ctrl = _require_controller()
        audio_bytes = await request.body()
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Audio body cannot be empty.")
        filename = request.headers.get("X-Audio-Filename", "desktop.webm").strip() or "desktop.webm"
        try:
            turn = await asyncio.to_thread(
                ctrl.ask_audio, audio_bytes, filename=filename, speak=speak
            )
            return {"turn": turn}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/chat/reset")
    async def reset_chat() -> dict[str, Any]:
        ctrl = _require_controller()
        new_session_id = await asyncio.to_thread(ctrl.reset_memory)
        return {"ok": True, "session_id": new_session_id}

    @app.get("/api/personas")
    def get_personas() -> dict[str, Any]:
        ctrl = state["controller"]
        active = ctrl.persona_id if ctrl is not None else personas.DEFAULT_PERSONA_ID
        extra_unlocked = bool(
            ctrl is not None and ctrl.owner_verified and ctrl.extra_personas_unlocked
        )
        return {
            "active": active,
            "extra_unlocked": extra_unlocked,
            "items": personas.list_personas_public(include_hidden=True),
        }

    @app.post("/api/persona")
    async def switch_persona(req: PersonaRequest) -> dict[str, Any]:
        ctrl = _require_controller()
        try:
            res = await asyncio.to_thread(ctrl.set_persona, req.persona_id)
            return {"ok": True, **res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.patch("/api/turns/{turn_id}")
    def patch_turn(turn_id: int, req: TurnPatchRequest) -> dict[str, Any]:
        updated = db.update_turn(
            turn_id,
            starred=req.starred,
            tags=req.tags,
            note=req.note,
            db_path=resolved_db,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Turn not found.")
        broadcast_event({"type": "turn_updated", "turn": updated})
        return {"turn": updated}

    @app.delete("/api/turns/{turn_id}")
    def remove_turn(turn_id: int) -> dict[str, Any]:
        deleted = db.delete_turn(turn_id, db_path=resolved_db)
        if not deleted:
            raise HTTPException(status_code=404, detail="Turn not found.")
        broadcast_event({"type": "turn_deleted", "id": turn_id})
        return {"ok": True, "id": turn_id}

    @app.get("/api/export")
    def export_history(
        format: str = Query(default="json"),
        q: str = Query(default=""),
        starred: bool = Query(default=False),
    ) -> Response:
        try:
            content = db.export_turns(
                fmt=format, query=q, starred_only=starred, db_path=resolved_db
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        fmt_lower = format.strip().lower()
        media_type = "text/csv; charset=utf-8" if fmt_lower == "csv" else "application/json"
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="assistant_history.{fmt_lower}"'
            },
        )

    @app.post("/api/ui_ready")
    async def ui_ready() -> dict[str, Any]:
        ctrl = _require_controller()
        await asyncio.to_thread(ctrl.notify_ui_ready)
        return {"ok": True, "status": ctrl.status}

    @app.get("/api/apps")
    def list_apps() -> dict[str, Any]:
        return {
            "apps": app_launcher.list_catalog_apps(),
            "websites": [
                {"key": k, "url": v} for k, v in app_launcher.WEBSITE_SHORTCUTS.items()
            ],
        }

    @app.post("/api/apps/open")
    async def open_app_route(req: AppOpenRequest) -> dict[str, Any]:
        res = await asyncio.to_thread(app_launcher.open_app, req.app_name)
        ctrl = state["controller"]
        if ctrl is not None and res.get("ok") and res.get("oled_text"):
            await asyncio.to_thread(ctrl._safe_send_oled, "ACTION", str(res["oled_text"]))
        broadcast_event(
            {
                "type": "action",
                "tool": "open_app",
                "ok": bool(res.get("ok")),
                "summary": res.get("summary", ""),
                "oled_text": res.get("oled_text", ""),
            }
        )
        return res

    @app.post("/api/apps/url")
    async def open_website_route(req: WebsiteOpenRequest) -> dict[str, Any]:
        res = await asyncio.to_thread(app_launcher.open_website, req.target, req.kind)
        ctrl = state["controller"]
        if ctrl is not None and res.get("ok") and res.get("oled_text"):
            await asyncio.to_thread(ctrl._safe_send_oled, "ACTION", str(res["oled_text"]))
        broadcast_event(
            {
                "type": "action",
                "tool": "open_website",
                "ok": bool(res.get("ok")),
                "summary": res.get("summary", ""),
                "oled_text": res.get("oled_text", ""),
            }
        )
        return res

    @app.post("/api/media/control")
    async def media_control_route(req: MediaControlRequest) -> dict[str, Any]:
        res = await asyncio.to_thread(app_launcher.media_control, req.action)
        ctrl = state["controller"]
        if ctrl is not None and res.get("ok") and res.get("oled_text"):
            await asyncio.to_thread(ctrl._safe_send_oled, "ACTION", str(res["oled_text"]))
        broadcast_event(
            {
                "type": "action",
                "tool": "media_control",
                "ok": bool(res.get("ok")),
                "summary": res.get("summary", ""),
                "oled_text": res.get("oled_text", ""),
            }
        )
        return res

    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        await websocket.accept()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        state["ws_queues"].add(queue)

        ctrl = state["controller"]
        if ctrl is not None:
            await asyncio.to_thread(ctrl.notify_ui_ready)
            await websocket.send_json({"type": "status", **ctrl.get_status()})

        async def _sender() -> None:
            while True:
                event = await queue.get()
                await websocket.send_json(event)

        async def _receiver() -> None:
            while True:
                msg = await websocket.receive_text()
                if msg.strip().lower() == "ping":
                    await websocket.send_json({"type": "pong"})

        sender_task = asyncio.create_task(_sender())
        receiver_task = asyncio.create_task(_receiver())
        try:
            done, pending = await asyncio.wait(
                {sender_task, receiver_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            for task in done:
                exc = task.exception()
                if exc and not isinstance(exc, WebSocketDisconnect):
                    raise exc
        except WebSocketDisconnect:
            pass
        finally:
            state["ws_queues"].discard(queue)

    @app.middleware("http")
    async def no_cache_static_assets(request: Request, call_next) -> Response:
        response = await call_next(request)
        if request.url.path in {"/", "/index.html", "/styles.css", "/app.js"}:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    if STATIC_DIR.is_dir() and (STATIC_DIR / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
    else:

        @app.get("/", response_class=HTMLResponse)
        def root_placeholder() -> str:
            return (
                "<html><body style='font-family:sans-serif;background:#111;color:#eee;padding:24px'>"
                "<h2>PIPPO AI Voice Assistant Backend Running</h2>"
                "<p>API docs: <a style='color:#6cf' href='/docs'>/docs</a> | "
                "Status: <a style='color:#6cf' href='/api/status'>/api/status</a> | "
                "Turns: <a style='color:#6cf' href='/api/turns'>/api/turns</a></p>"
                "</body></html>"
            )

    return app


app = create_app()


if __name__ == "__main__":
    uvicorn.run("server:app", host=SERVER_HOST, port=SERVER_PORT, reload=False)
