"""Local owner UI and token-authenticated agent tools."""

import asyncio
from hmac import compare_digest
import json
import os
from pathlib import Path
from secrets import token_urlsafe
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError

from . import DEFAULT_PORT, SERVICE, __version__, display_name, manifest_path
from .avatar import AvatarLink
from .avatar_engine import AvatarEngine, MisconfiguredEngine
from .cadence import Cadence
from .clients import DorianTools
from .activity import BrowserTurn
from .conversation import Audit, Conversation, TurnTiming
from .demo import style_demo
from .demo_setup import DemoSetup
from .draft_trace import CAPTURE_ENV, isolated_capture_dir
from .errors import DomainError
from .rehearsal import Guide
from .prosody import Drill, drill
from .script_api import Rehearsals, install_materials, script_proposals, script_routes, script_tools
from .scripts import ScriptLibrary
from .studio import Studio, register_studio
from .hoard_link import fam_gestures, fam_open
from .hoard_link.agentkit import AppError, call_tool, tool_catalog
from .hoard_link.fam_proposals import install_fastapi as install_proposals
from .hoard_link.guard import install_guard
from .hoard_link.tokens import read_or_create_token
from .hoard_link import family
from .models import Language, StrictModel, Switch, TrialInput, TrialReview, Turn, UndoTrial
from .style_pairs import DeliveryQuery, StylePairs, StyleRequest
from .trials import Trials
from .voice import MAX_RECORDING_BYTES, RECORDING_SUFFIXES, Voice, VoiceGrant, VoiceSettings

PACKAGE = Path(__file__).resolve().parent


class AgentCall(StrictModel):
    name: str
    tool: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    caller: str | None = None
    reason: str | None = None
    agent: str | None = None
    session: str | None = None
    mode: str | None = None
    proposal: str | None = None


class TrialRef(StrictModel):
    id: str = Field(pattern="^[a-f0-9]{32}$")


class VoiceCancel(StrictModel):
    undo_token: str = Field(pattern="^[a-f0-9]{32}$")


class NoArguments(StrictModel):
    pass


class DemoTrial(StrictModel):
    lang: Language = "es"


class AvatarEngineAction(StrictModel):
    action: Literal["start", "stop"]
    engine: Literal["primary", "numbered"] | None = None


def create_app(data_dir: Path, *, port: int = DEFAULT_PORT, dorian=None, model=None, token: str | None = None,
               token_file: Path | None = None, voice: Voice | None = None,
               demo_setup: DemoSetup | None = None, avatar: AvatarLink | None = None,
               avatar_engine: AvatarEngine | None = None, draft_capture_dir: Path | None = None) -> FastAPI:
    if draft_capture_dir is not None and os.environ.get(CAPTURE_ENV):
        draft_capture_dir = isolated_capture_dir(str(draft_capture_dir), data_dir, port)
    else:
        draft_capture_dir = None
    app = FastAPI(title=display_name(), version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    install_guard(app, port_getter=lambda: port, strict_ports=True)
    owner_session = token_urlsafe(32)
    app_token_file = token_file or data_dir / "mcp-token"
    agent_token = token or read_or_create_token(app_token_file)
    avatar = avatar if avatar is not None else AvatarLink.from_env(app_token_file)
    if avatar_engine is None and avatar is None:
        try:
            avatar_engine = AvatarEngine.from_env(data_dir)
        except ValueError as error:
            # Configured but missing on disk: keep Hyde running and tell the owner why the avatar is off.
            engine = os.environ.get("HYDE_AVATAR_ENGINE", "").strip() or "numbered"
            avatar_engine = MisconfiguredEngine(str(error), engine)
    app.state.avatar_engine = avatar_engine

    def current_avatar() -> AvatarLink | None:
        if avatar is not None:
            return avatar
        return avatar_engine.link() if avatar_engine is not None else None

    conversation = Conversation(dorian or DorianTools(None), model, Audit(data_dir / "audit.sqlite3", draft_capture_dir=draft_capture_dir))
    voice = voice if voice is not None else Voice(data_dir / "voice-settings.json")
    studio = Studio(data_dir, voice, avatar_engine, model)
    app.state.studio = studio
    demo_setup = demo_setup if demo_setup is not None else DemoSetup(data_dir, None)
    trials = Trials()
    family.configure("hyde", str(data_dir), token_file=str(app_token_file))
    style_pairs = StylePairs(data_dir, model)
    app.state.conversation = conversation
    app.state.style_pairs = style_pairs
    scripts = ScriptLibrary(data_dir, rates=lambda: studio.rates)
    shared_tools = script_tools(scripts)
    proposals = script_proposals(data_dir, scripts, shared_tools)
    app.state.scripts = scripts

    @app.exception_handler(DomainError)
    async def domain_failure(_: Request, error: DomainError):
        return JSONResponse({"error": error.code, "code": error.code}, status_code=error.status)

    @app.exception_handler(AppError)
    async def shared_failure(_: Request, error: AppError):
        return JSONResponse(error.to_dict(), status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_fields(_: Request, error: RequestValidationError):
        return JSONResponse({"error": "invalid_fields", "code": "invalid_fields"}, status_code=422)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if request.client and request.client.host not in ("127.0.0.1", "::1"):
            return JSONResponse({"error": "local_only", "code": "local_only"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
            return JSONResponse({"error": "origin_denied", "code": "origin_denied"}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def owner(request: Request) -> None:
        cookie = request.cookies.get("hyde_owner", "")
        if not cookie.isascii() or not compare_digest(cookie, owner_session) or request.headers.get("Authorization"):
            raise DomainError("owner_session_required", 401)
        if request.method != "GET" and request.headers.get("X-Hoard-Request") != "1":
            raise DomainError("request_header_required", 403)

    register_studio(app, owner, studio)
    app.include_router(script_routes(scripts, Rehearsals(scripts, voice), owner))

    def agent(request: Request) -> None:
        given = request.headers.get("Authorization", "")
        expected = f"Bearer {agent_token}"
        if not given.isascii() or not compare_digest(given, expected):
            raise DomainError("agent_unauthorized", 401)

    def voice_channel(request: Request) -> str:
        if request.headers.get("Authorization"):
            agent(request)
            return "agent"
        owner(request)
        return "browser"

    @app.get("/")
    def index():
        return FileResponse(PACKAGE / "static" / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/app-icon.png", include_in_schema=False)
    def app_icon():
        return FileResponse(manifest_path().with_name("app-icon.png"), media_type="image/png")

    @app.get("/hoard-theme.css")
    def theme():
        return FileResponse(PACKAGE / "hoard_link" / "ui" / "hoard-theme.css", media_type="text/css")

    app.mount("/static", StaticFiles(directory=PACKAGE / "static"), name="static")

    @app.get("/api/health")
    def health():
        return {"service": SERVICE, "version": __version__, "name": display_name()}

    def status() -> dict:
        activity = studio.interests.chat_sources()
        return {
            **({"activity_sources": activity} if activity else {}),
            "name": display_name(), **conversation.status(), "voice": voice.status(),
            "demo_setup": demo_setup.status(),
            **({"avatar": {"enabled": True, **({"engine": avatar_engine.status()} if avatar_engine else {})}}
               if avatar is not None or avatar_engine is not None else {}),
            **({"demo_credential_override_missing": True} if demo_setup.missing_external else {}),
        }

    @app.get("/api/session")
    def session():
        response = JSONResponse(status())
        response.set_cookie("hyde_owner", owner_session, httponly=True, samesite="strict")
        return response

    @app.post("/api/demo-setup", dependencies=[Depends(owner)])
    def prepare_demo():
        return demo_setup.prepare()

    @app.delete("/api/demo-setup", dependencies=[Depends(owner)])
    def undo_demo():
        return demo_setup.undo()

    @app.put("/api/enable", dependencies=[Depends(owner)])
    def switch(data: Switch):
        return conversation.enable(data.enabled)

    @app.post("/api/avatar/engine", dependencies=[Depends(owner)])
    async def avatar_engine_action(data: AvatarEngineAction):
        if avatar_engine is None:
            raise DomainError("avatar_engine_missing", 404)
        if data.action == "stop":
            return await run_in_threadpool(avatar_engine.stop)
        return await run_in_threadpool(avatar_engine.start, data.engine)

    @app.get("/api/avatar/idle", dependencies=[Depends(owner)])
    async def avatar_idle():
        link = await run_in_threadpool(current_avatar)
        loop = await run_in_threadpool(studio.idle) if link is not None else None
        if loop is None and link is not None:
            loop = await link.idle()
        if loop is None:
            raise DomainError("avatar_idle_missing", 404)
        return loop

    @app.get("/api/avatar/engine", dependencies=[Depends(owner)])
    async def avatar_engine_status():
        if avatar_engine is None:
            raise DomainError("avatar_engine_missing", 404)
        return await run_in_threadpool(avatar_engine.status)

    def voice_links(receipt: dict, channel: str, *, preview: bool = False) -> dict:
        link = current_avatar() if preview and channel == "browser" and "job_id" in receipt else None
        if link is not None:
            job_id = receipt["job_id"]
            voice.job(job_id, channel).avatar = link.session(job_id)
            receipt["avatar_url"] = f"/api/voice/jobs/{job_id}/avatar"
        if channel == "agent" and "job_id" in receipt:
            for key in ("stream_url", "cancel_url"):
                receipt[key] = f"http://127.0.0.1:{port}" + receipt[key]
        return receipt

    def activity_for(data, channel):
        if not isinstance(data, BrowserTurn) or not data.activity:
            return None
        if channel != "browser" or data.audience != "owner":
            raise DomainError("owner_session_required", 403)
        return studio.interests

    @app.post("/api/activity/refresh", dependencies=[Depends(owner)])
    def refresh_activity():
        studio.interests.sync(refresh=True)
        return {"activity_sources": studio.interests.chat_sources()}

    def deliver(data: Turn, channel: str) -> dict:
        activity = activity_for(data, channel)
        if studio.learning.renderer and channel == "browser":
            studio.learning.renderer.foreground()
        timing = TurnTiming(conversation.audit)
        result = conversation.reply(data, timing, activity=activity)
        if data.speak:
            result["voice"] = voice_links(voice.queue(data, result, channel, timing=timing), channel)
        return result

    @app.post("/api/reply", dependencies=[Depends(owner)])
    def reply(data: BrowserTurn):
        return deliver(data, "browser")

    @app.post("/api/reply/live")
    async def live_reply(data: BrowserTurn, channel: str = Depends(voice_channel)):
        activity = activity_for(data, channel)
        if studio.learning.renderer and channel == "browser":
            await run_in_threadpool(studio.learning.renderer.foreground)
        timing = TurnTiming(conversation.audit)
        events = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def notify(kind):
            loop.call_soon_threadsafe(events.put_nowait, ("lead", kind))

        async def prepare():
            try:
                result = await run_in_threadpool(conversation.reply, data, timing, notify if data.speak else None,
                                                 activity=activity)
                await events.put(("reply", result))
            except DomainError as error:
                await events.put(("error", {"code": error.code, "status": error.status}))
            except Exception:
                await events.put(("error", {"code": "network", "status": 500}))
                raise

        def line(event_type, **payload):
            return json.dumps({"type": event_type, **payload}, ensure_ascii=False) + "\n"

        async def records():
            worker = asyncio.create_task(prepare())
            disclosure = None
            try:
                while True:
                    kind, data_out = await events.get()
                    if kind == "error":
                        yield line(kind, **data_out)
                        return
                    if kind == "lead":
                        receipt = await run_in_threadpool(voice.queue_lead, data, channel, data_out, timing)
                        if receipt.get("job_id"):
                            if data_out == "disclosure":
                                disclosure = voice.job(receipt["job_id"], channel)
                            yield line(kind, kind=data_out, voice=voice_links(receipt, channel))
                        continue
                    yield line("reply", reply=data_out)
                    if data.speak:
                        if disclosure is not None:
                            try:
                                await asyncio.wait_for(disclosure.ended.wait(), timeout=5)
                            except TimeoutError:
                                pass
                        receipt = await run_in_threadpool(
                            voice.queue, data, data_out, channel, timing=timing,
                            disclosed=disclosure is not None and disclosure.delivered,
                        )
                        links = await run_in_threadpool(voice_links, receipt, channel, preview=data.audience == "owner")
                        yield line("voice", voice=links, timings_ms=timing.audio_times())
                    return
            finally:
                if not worker.done():
                    worker.cancel()
                # Retrieve an unexpected worker exception after reporting it to the client.
                await asyncio.gather(worker, return_exceptions=True)

        return StreamingResponse(records(), media_type="application/x-ndjson")

    @app.put("/api/voice/settings", dependencies=[Depends(owner)])
    def voice_settings(data: VoiceSettings):
        return voice.save(data)

    @app.put("/api/voice/profile", dependencies=[Depends(owner)])
    def voice_profile(grant: VoiceGrant):
        return voice.import_grant(grant)

    @app.put("/api/voice/cadence", dependencies=[Depends(owner)])
    def import_cadence(data: Cadence):
        return voice.save(VoiceSettings(cadence=data))

    @app.delete("/api/voice/cadence", dependencies=[Depends(owner)])
    def clear_cadence():
        return voice.save(VoiceSettings(cadence=None))

    @app.post("/api/voice/transcribe", dependencies=[Depends(owner)])
    async def voice_transcribe(request: Request, lang: Language = Query("es")):
        if not conversation.status()["enabled"]:
            raise DomainError("disabled", 409)
        mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if mime not in RECORDING_SUFFIXES:
            raise DomainError("invalid_recording", 415)
        recording = bytearray()
        async for chunk in request.stream():
            if len(recording) + len(chunk) > MAX_RECORDING_BYTES:
                raise DomainError("recording_too_large", 413)
            recording.extend(chunk)
        if not recording:
            raise DomainError("invalid_recording", 422)
        text = await run_in_threadpool(voice.transcribe, bytes(recording), mime, lang)
        return {"text": text}

    @app.get("/api/voice/jobs/{job_id}/stream")
    def voice_stream(job_id: str, channel: str = Depends(voice_channel)):
        job = voice.job(job_id, channel)
        records = voice.stream(job)
        if job.avatar is not None:
            records = job.avatar.tap(records)
        return StreamingResponse(records, media_type="application/x-ndjson")

    @app.get("/api/voice/jobs/{job_id}/avatar", dependencies=[Depends(owner)])
    async def avatar_frames(job_id: str):
        session = voice.job(job_id, "browser").avatar
        if session is None:
            raise DomainError("avatar_missing", 404)
        if session.reading:
            raise DomainError("avatar_stream_in_use", 409)
        session.reading = True
        return StreamingResponse(session.frames(), media_type="application/x-ndjson")

    @app.delete("/api/voice/jobs/{job_id}")
    async def voice_cancel(job_id: str, channel: str = Depends(voice_channel)):
        job = voice.job(job_id, channel)
        if job.avatar is not None:
            job.avatar.stop()
        return await run_in_threadpool(voice.cancel, job_id, channel)

    @app.get("/api/audit", dependencies=[Depends(owner)])
    def audit(limit: int = Query(25, ge=1, le=100)):
        return {"turns": conversation.audit.recent(limit)}

    @app.post("/api/trials/demo", dependencies=[Depends(owner)])
    def trial_demo(data: DemoTrial = DemoTrial()):
        return trials.create(style_demo(data.lang))

    @app.post("/api/trials", dependencies=[Depends(owner)])
    def trial_create(data: TrialInput):
        return trials.create(data)

    @app.get("/api/trials/{trial_id}", dependencies=[Depends(owner)])
    def trial_read(trial_id: str):
        return trials.read(trial_id)

    @app.post("/api/trials/{trial_id}/review", dependencies=[Depends(owner)])
    def trial_review(trial_id: str, data: TrialReview):
        return trials.finish(trial_id, data)

    @app.post("/api/trials/undo", dependencies=[Depends(owner)])
    def trial_undo(data: UndoTrial):
        return trials.undo(data.undo_token)

    tools = {
        "hyde_prosody_guide": (Drill, drill, True,
                              "Suggest three context and intonation exercises for one word. Does not read recordings."),
        "hyde_studio_status": (NoArguments, lambda _: studio.status(), True,
                               "Read rehearsal coverage, aggregate dictation errors, speech and motion training scores, "
                               "without recordings, vocabulary or transcripts."),
        "hyde_studio_guide": (Guide, studio.guide, True,
                              "Suggest a reading, dialogue, expression or interview prompt. Never starts capture."),
        "hyde_status": (NoArguments, lambda _: status(), True,
                        "Read the owner switch, demo setup, voice availability and optional activity_sources "
                        "(category names only, private activity chat is restricted to the owner browser). "
                        "voice.dictation_pause_ms is the browser's end-of-turn pause (0 means manual). "
                        "voice.cadence_playback reports the owner's reply speed and pause_ms, or null. "
                        "voice.lip_sync and lip_sync_available report mouth animation preference and support."),
        "hyde_reply": (Turn, lambda value: deliver(value, "agent"), False,
                       "Return the written reply and evidence. With speak, use the saved cadence and return "
                       "a live voice link and undo token when available."),
        "hyde_voice_cancel": (VoiceCancel, lambda value: voice.cancel(value.undo_token, "agent"), False,
                              "Cancel a voice job with its undo token."),
        "hyde_trial_demo": (DemoTrial, trial_demo, False, "Open a blind style comparison with synthetic pairs."),
        "hyde_trial_create": (TrialInput, trials.create, False, "Open a blind comparison using synthetic pairs. Returns an undo token."),
        "hyde_trial_read": (TrialRef, lambda value: trials.read(value.id), True, "Read a blind comparison or its owner-approved reveal."),
        "hyde_trial_undo": (UndoTrial, trial_undo, False, "Discard a synthetic comparison with its undo token."),
        "compare_style_pair": (StyleRequest, style_pairs.receive, False,
                               "Judge which of two replies is closer to the owner's literal excerpts (Dorian's style "
                               "comparison). Files the judgment as JSON in the request's Atlas project and returns a "
                               "receipt with that file; the same request id returns the same receipt."),
        "family_delivery_get": (DeliveryQuery, lambda value: style_pairs.delivery_get(value.request_id), True,
                                "Read the receipt of a style comparison by its request id (pending, done or failed)."),
    }

    @app.get("/api/agent/tools")
    def tools_list():
        return {"tools": [
            {"name": name, "description": description, "inputSchema": schema.model_json_schema(),
             "annotations": {"readOnlyHint": read_only, "openWorldHint": False}}
            for name, (schema, _, read_only, description) in tools.items()
        ] + tool_catalog(shared_tools) + proposals.catalog(),
            "instructions": "The double only uses the demo archive. The owner controls the conversation switch and blind scoring in the UI. "
                            "Scripts are texts to rehearse: read the last rehearsal with script_get and open a proposal before changing one."}

    @app.post("/api/agent/call", dependencies=[Depends(agent)])
    def tools_call(data: AgentCall, request: Request):
        if data.tool is not None and data.tool != data.name:
            raise DomainError("invalid_fields", 422)
        who = request.headers.get("x-agent-id") or data.agent or data.caller or ""
        session = request.headers.get("x-agent-session") or data.session or ""
        if proposals.has_tool(data.name):
            return proposals.call_tool(data.name, data.arguments, agent=who, session=session)
        shared = next((tool for tool in shared_tools if tool.name == data.name), None)
        if shared is not None:
            arguments = dict(data.arguments)
            try:
                apart = proposals.plan(shared.name, arguments, write=not shared.annotations.get("readOnlyHint"), agent=who, session=session,
                                       mode=data.mode or request.headers.get("x-hoard-mode") or "",
                                       proposal=data.proposal or request.headers.get("x-hoard-proposal") or "", reason=data.reason or "")
                return apart() if apart is not None else call_tool(shared_tools, None, shared.name, arguments)
            except ValidationError:
                raise DomainError("invalid_fields", 422) from None
        if data.name not in tools:
            raise DomainError("tool_not_found", 404)
        schema, action, _, _ = tools[data.name]
        try:
            arguments = schema.model_validate(data.arguments)
        except ValidationError:
            raise DomainError("invalid_fields", 422) from None
        return action(arguments)

    install_materials(app, scripts)
    install_proposals(app, proposals)
    fam_open.install_fastapi(app)
    fam_gestures.install_fastapi(app, app_id="hyde", root=manifest_path().parent)
    return app
