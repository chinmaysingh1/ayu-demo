"""
Ayu voice intake demo API (the server the iPhone app talks to).

    GET  /health                      no key; is the server up, is the model loaded
    GET  /v1/config                   complaints and languages for the setup screen
    POST /v1/sessions                 start an intake -> session id + first question
    POST /v1/sessions/{id}/answer     body = the recorded answer (audio/mp4 or audio/wav) -> proposal
    POST /v1/sessions/{id}/confirm    the health worker's accepted or corrected answer -> next question
    GET  /v1/sessions/{id}/handoff    structured note, red flags, records, stats (no model call)
    POST /v1/sessions/{id}/hpi        HPI draft from the confirmed answers (its own request, ~10-40 s)

Every /v1 request needs the header X-API-Key. Audio is decoded in memory and never stored. Each
turn writes one line of timing to logs/turns.jsonl (no audio, no transcript).

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000      (from the server/ folder)
"""
from __future__ import annotations

import json
import logging
import pathlib
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager
from typing import Annotated, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

SERVER_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import ayu_engine as ae  # noqa: E402

from .audio import AudioError, decode_to_16k_mono, demuxer_for  # noqa: E402
from .config import Settings  # noqa: E402
from .model import load_backend  # noqa: E402
from .catalog import catalog, complaints_of, suggested_complaints  # noqa: E402
from .sessions import LANGS, SessionStore, handoff_dto, turn_dto  # noqa: E402

log = logging.getLogger("ayu")


class TimingLog:
    """One JSON line per event, for the latency slide. Never holds audio or what the patient said."""

    def __init__(self, log_dir: str):
        self.path = pathlib.Path(log_dir) / "turns.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, **event):
        event["ts"] = round(time.time(), 3)
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")


# --------------------------------------------------------------------------- request bodies
MAX_VALUE_CHARS = 500


class StartRequest(BaseModel):
    complaint: Optional[str] = Field(default=None, max_length=100)        # one complaint, or
    complaints: Optional[List[str]] = Field(default=None, max_length=10)   # several, in the order to ask them
    age: float = Field(ge=0, le=120)
    sex: Literal["F", "M"]
    language: Literal["en", "hi", "mr", "es"] = "en"
    include_history: bool = False


class AddComplaintsRequest(BaseModel):
    add: List[str] = Field(min_length=1, max_length=10)     # in the order the patient mentioned them


class ConfirmRequest(BaseModel):
    action: Literal["answer", "unknown", "declined", "skip", "end"]
    selected: List[int] = Field(default_factory=list, max_length=60)
    # option number -> typed value; 500 characters is far more than any answer needs (the longest in
    # the demo libraries is 37)
    values: Dict[Annotated[str, Field(max_length=4)], Annotated[str, Field(max_length=MAX_VALUE_CHARS)]] = \
        Field(default_factory=dict, max_length=60)
    # The number of the question this answers (turn.number). Optional. With it, sending the same
    # confirm twice (a retry after a lost reply) saves it once; the second gets "already_saved".
    turn: Optional[int] = Field(default=None, ge=1)


def create_app(settings: Optional[Settings] = None, backend=None, protocols: Optional[dict] = None) -> FastAPI:
    settings = settings or Settings.from_env()
    state = {"backend": backend, "backend_error": None, "protocols": protocols, "commit": None, "catalog": None}
    store = SessionStore(settings.session_ttl_min)
    timing = TimingLog(settings.log_dir)

    @asynccontextmanager
    async def lifespan(_app):
        if state["protocols"] is None:
            state["protocols"] = ae.load_protocols(settings.protocols_dir)
            state["commit"] = ae.protocol_commit(settings.protocols_dir)
            if state["commit"] and state["commit"] != ae.PROTOCOL_COMMIT:
                log.warning("protocols are at %s, but the model was trained on %s",
                            state["commit"][:7], ae.PROTOCOL_COMMIT[:7])
            log.info("loaded %d protocols; Spanish wording for %d labels", len(state["protocols"]),
                     len(ae.TRANSLATIONS.get("es", {})))
            if not ae.TRANSLATIONS.get("es"):
                log.warning("ayu_protocol_es.json is missing next to ayu_engine.py: Spanish questions "
                            "will be shown in English")
        if state["backend"] is None:
            try:
                state["backend"] = load_backend(settings)
                log.info("model ready: %s", state["backend"].version)
            except Exception as e:   # keep /health up so the problem is visible from the phone
                state["backend_error"] = f"{type(e).__name__}: {e}"
                log.exception("model failed to load")
        if not settings.api_key:
            log.warning("AYU_API_KEY is empty: the API is open to anyone who has the URL")
        yield

    app = FastAPI(title="Ayu voice intake demo API", version="1.0.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        # FastAPI's default 422 body repeats the request's "input", which can hold typed answers.
        # Send back where and what was wrong, never the value itself.
        errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
                  for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    def require_key(x_api_key: Optional[str] = Header(default=None)):
        if settings.api_key and not secrets.compare_digest((x_api_key or "").encode(), settings.api_key.encode()):
            raise HTTPException(status_code=401, detail="Wrong or missing API key (X-API-Key header).")

    def get_state(session_id: str):
        st = store.get(session_id)
        if st is None:
            raise HTTPException(status_code=404, detail="Session not found. It may have expired or the server restarted.")
        return st

    def backend_or_503():
        b = state["backend"]
        if b is None:
            raise HTTPException(status_code=503, detail=f"Model not available: {state['backend_error'] or 'still loading'}")
        return b

    # ------------------------------------------------------------------ routes
    @app.get("/health")
    def health():
        b = state["backend"]
        return {"status": "ok", "model_loaded": b is not None, "backend": getattr(b, "name", None),
                "model_version": getattr(b, "version", None), "model_error": state["backend_error"],
                "protocols": len(state["protocols"] or {}), "sessions": len(store)}

    @app.get("/v1/config", dependencies=[Depends(require_key)])
    def config():
        P = state["protocols"] or {}
        if state.get("catalog") is None:
            state["catalog"] = catalog(P)
        b = state["backend"]
        return {"complaints": state["catalog"],
                "languages": [{"code": c, "name": ae.LANG_NAMES[c]} for c in LANGS],
                "backend": getattr(b, "name", None), "model_version": getattr(b, "version", None),
                "protocol_commit": ae.PROTOCOL_COMMIT}

    @app.post("/v1/sessions", dependencies=[Depends(require_key)])
    def start(req: StartRequest):
        P = state["protocols"] or {}
        names = list(dict.fromkeys(req.complaints or ([req.complaint] if req.complaint else [])))
        if not names:
            raise HTTPException(status_code=422, detail="Choose at least one complaint.")
        for name in names:
            if name not in P or name in ae.NOT_COMPLAINTS:
                raise HTTPException(status_code=422, detail=f"Unknown complaint: {name}")
        patient = {"age": float(req.age), "gender": req.sex}
        s = ae.IntakeSession(P, names, patient, include_history=req.include_history)
        unfit = [n for n in names if n not in s.sections]
        if unfit or s.done:
            raise HTTPException(status_code=422, detail=f"The {', '.join(unfit or names)} protocol does not apply "
                                                        f"to this patient's age or sex.")
        st = store.add(s, names[0], req.language)
        timing.write(event="start", session=st.id, complaint=names[0], complaints=names, lang=req.language)
        return {"session_id": st.id, "turn": turn_dto(s), "done": s.done, "complaints": complaints_of(s)}


    @app.post("/v1/sessions/{session_id}/complaints", dependencies=[Depends(require_key)])
    def add_complaints(session_id: str, req: AddComplaintsRequest):
        """Add complaints the patient mentioned, after the health worker confirms. Their protocols
        follow the complaints already queued, in the order given, before the history sections."""
        st = get_state(session_id)
        P = state["protocols"] or {}
        with st.lock:
            added, skipped = st.session.add_complaints(P, list(dict.fromkeys(req.add)))
            # only real complaint names go to the log; anything else the client sent is just counted
            timing.write(event="add_complaints", session=st.id, added=added,
                         skipped=[n for n, _ in skipped if n in P],
                         skipped_unknown=sum(1 for n, _ in skipped if n not in P))
            return {"added": added, "skipped": [{"name": n, "reason": r} for n, r in skipped],
                    "complaints": complaints_of(st.session), "done": st.session.done, "turn": turn_dto(st.session)}

    @app.post("/v1/sessions/{session_id}/answer", dependencies=[Depends(require_key)])
    async def answer(session_id: str, request: Request):
        st = get_state(session_id)
        b = backend_or_503()
        mime = request.headers.get("content-type", "")
        if demuxer_for(mime) is None:
            raise HTTPException(status_code=415, detail="Send the recording as audio/mp4 (m4a) or audio/wav.")
        t0 = time.monotonic()
        too_large = HTTPException(status_code=413, detail="Recording too large (30 seconds at most).")
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > settings.max_audio_bytes:
            raise too_large
        # read with a cap, so a client that lies about (or leaves out) Content-Length can't fill memory
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.max_audio_bytes:
                raise too_large
            chunks.append(chunk)
        body = b"".join(chunks)

        def work():
            with st.lock:
                s = st.session
                if s.done:
                    raise HTTPException(status_code=409, detail="This intake is finished.")
                turn, records_now = s.current, len(s.records)
                t1 = time.monotonic()
                try:
                    audio = decode_to_16k_mono(body, mime)
                except AudioError as e:
                    raise HTTPException(status_code=400, detail=f"Could not read the recording: {e}") from None
                t2 = time.monotonic()
                prompt_lang = st.lang if st.lang in ae.PROTOCOL_LANGS else "en"
                try:
                    raw = b.listen(turn, prompt_lang, audio)
                except Exception as e:
                    log.exception("generation failed")
                    raise HTTPException(status_code=503, detail=f"Model error: {type(e).__name__}") from None
                t3 = time.monotonic()
                prop, errors = ae.parse_model_output(raw, turn)
                n = len(turn.options)
                if prop is None:
                    out = {"status": "unclear", "transcript": "", "selected": [], "values": {},
                           "other_findings": []}
                else:
                    sel = [k for k in prop["selected"] if 1 <= k <= n]
                    out = {"status": prop["status"], "transcript": prop["transcript"], "selected": sel,
                           "values": {str(k): v for k, v in prop["values"].items() if k in sel},
                           "other_findings": [f for f in prop["other_findings"] if f.strip()]}
                valid = prop is not None and not errors
                st.proposal = (records_now, prop or {}, valid)
                st.audio_turns += 1
                model_ms = int((t3 - t2) * 1000)
                st.model_ms.append(model_ms)
                timing_out = {"decode_ms": int((t2 - t1) * 1000), "model_ms": model_ms,
                              "server_ms": int((time.monotonic() - t0) * 1000),
                              "audio_seconds": round(audio.size / 16000, 2), "upload_bytes": len(body)}
                timing.write(event="answer", session=st.id, turn=records_now + 1, lang=st.lang, mode=turn.mode,
                             status=out["status"], valid=valid, **timing_out)
                return {**out, "valid": valid, "errors": errors, "timing": timing_out,
                        "model_version": b.version,
                        "suggested_complaints": suggested_complaints(state["protocols"] or {}, st.session,
                                                                     out["other_findings"])}

        return await run_in_threadpool(work)

    @app.post("/v1/sessions/{session_id}/confirm", dependencies=[Depends(require_key)])
    def confirm(session_id: str, req: ConfirmRequest):
        st = get_state(session_id)
        with st.lock:
            s = st.session
            number = len(s.records) + 1
            if req.turn is not None and req.action != "end":
                if req.turn < number:           # saved already; the client missed the reply
                    return {"result": "already_saved", "source": s.records[req.turn - 1].source,
                            "done": s.done, "turn": turn_dto(s)}
                if req.turn > number:
                    raise HTTPException(status_code=409, detail="That question hasn't been asked yet.")
            if s.done:
                raise HTTPException(status_code=409, detail="This intake is finished.")
            turn = s.current
            prop = st.proposal_for_current() or {}
            good = st.valid_proposal_for_current()
            heard, findings = prop.get("transcript"), prop.get("other_findings")
            try:
                values = {int(k): v for k, v in req.values.items()}
            except ValueError:
                raise HTTPException(status_code=422, detail="values must be keyed by option number") from None
            if any(not 1 <= n <= len(turn.options) for n in req.selected):
                raise HTTPException(status_code=422, detail=f"option numbers must be between 1 and {len(turn.options)}")
            try:
                if req.action == "answer":
                    clean, errors = ae.validate_answer(turn, req.selected, values)
                    if errors:
                        raise ValueError("; ".join(errors))
                    same = bool(good and good["status"] == "answered"
                                and sorted(good["selected"]) == sorted(req.selected)
                                and {int(k): v for k, v in good["values"].items()} == clean)
                    source = "model" if same else "chw"
                    s.submit(req.selected, values, heard, findings, source=source)
                elif req.action == "unknown":
                    same = bool(good and good["status"] == "unknown")
                    source = "model" if same else "chw"
                    s.mark_unknown(req.selected, heard, findings, source=source)
                elif req.action == "declined":
                    same = bool(good and good["status"] == "declined")
                    source = "model" if same else "chw"
                    s.mark_declined(heard, source=source)
                elif req.action == "skip":
                    source = "chw"
                    s.skip()
                else:
                    source = "chw"
                    s.stop()
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e)) from None
            st.proposal = None
            timing.write(event="confirm", session=st.id, turn=number, action=req.action, source=source,
                         had_proposal=bool(prop))
            return {"result": "ended" if req.action == "end" else "saved", "source": source,
                    "done": s.done, "turn": turn_dto(s)}

    @app.get("/v1/sessions/{session_id}/handoff", dependencies=[Depends(require_key)])
    def handoff(session_id: str):
        st = get_state(session_id)
        with st.lock:
            return handoff_dto(st)

    @app.post("/v1/sessions/{session_id}/hpi", dependencies=[Depends(require_key)])
    def hpi(session_id: str):
        st = get_state(session_id)
        b = backend_or_503()
        with st.lock:
            if not st.session.records:
                raise HTTPException(status_code=409, detail="Nothing recorded yet.")
            t0 = time.monotonic()
            try:
                text, unsupported = b.hpi(st.session, settings.hpi_max_tokens)
            except Exception as e:
                log.exception("HPI failed")
                raise HTTPException(status_code=503, detail=f"Model error: {type(e).__name__}") from None
            ms = int((time.monotonic() - t0) * 1000)
            timing.write(event="hpi", session=st.id, model_ms=ms)
            return {"hpi": text, "unsupported_numbers": list(unsupported), "model_ms": ms,
                    "model_version": b.version}

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = create_app()   # protocols and the model load when uvicorn starts the app (lifespan), not on import
