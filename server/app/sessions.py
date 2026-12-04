"""
In-memory intake sessions and the JSON shapes the iPhone app reads.

Sessions live only in this process (the plan accepts losing them on a restart). The protocol
engine (ayu_engine.IntakeSession) decides every question; the model only proposes answers, and
nothing is saved until the health worker confirms it.
"""
from __future__ import annotations

import collections
import secrets
import statistics
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

import ayu_engine as ae

LANGS = ae.PROTOCOL_LANGS          # en, hi, mr, es


def _local(label: dict, missing, lang: str):
    """A local string only when one really exists (protocol Hindi / Marathi, or the Spanish table);
    None means the app shows English."""
    return None if lang in missing else label.get(lang)


def localized(label: dict, missing) -> dict:
    return {"en": label["en"], **{lg: _local(label, missing, lg) for lg in ae.LOCAL_LANGS}}


def turn_dto(s: ae.IntakeSession) -> Optional[dict]:
    t = s.current
    if t is None:
        return None
    return {
        "number": len(s.records) + 1,
        "section": t.section,
        "key": t.key,
        "prompt": localized(t.prompt, t.prompt_missing),
        "mode": t.mode,
        "required": t.required,
        "depth": t.depth,
        "options": [{
            "num": o.num,
            "label": localized(o.label, o.missing),
            "input_type": o.input_type,
            "exclusive": o.exclusive,
            "dont_know": o.dont_know,
            "synthetic": o.synthetic,
        } for o in t.options],
        "remaining_queued": s.progress()["queued"],
    }


@dataclass
class SessionState:
    id: str
    session: ae.IntakeSession
    complaint: str
    lang: str
    created: float = field(default_factory=time.time)
    last_used: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)
    # The model's last proposal for the current question: (records count when made, proposal, valid)
    proposal: Optional[tuple] = None
    model_ms: list = field(default_factory=list)
    audio_turns: int = 0

    def proposal_for_current(self) -> Optional[dict]:
        if self.proposal and self.proposal[0] == len(self.session.records):
            return self.proposal[1]
        return None

    def valid_proposal_for_current(self) -> Optional[dict]:
        if self.proposal and self.proposal[0] == len(self.session.records) and self.proposal[2]:
            return self.proposal[1]
        return None


class SessionStore:
    def __init__(self, ttl_min: int = 180, max_sessions: int = 200):
        self.ttl = ttl_min * 60
        self.max = max_sessions
        self._items: "collections.OrderedDict[str, SessionState]" = collections.OrderedDict()
        self._lock = threading.Lock()

    def _purge(self):
        now = time.time()
        for sid in [k for k, v in self._items.items() if now - v.last_used > self.ttl]:
            self._items.pop(sid, None)
        while len(self._items) > self.max:
            self._items.popitem(last=False)

    def add(self, session, complaint, lang) -> SessionState:
        with self._lock:
            self._purge()
            while len(self._items) >= self.max:        # make room: drop the least recently used
                self._items.popitem(last=False)
            sid = secrets.token_urlsafe(12)
            st = SessionState(sid, session, complaint, lang)
            self._items[sid] = st
            return st

    def get(self, sid: str) -> Optional[SessionState]:
        with self._lock:
            self._purge()
            st = self._items.get(sid)
            if st:
                st.last_used = time.time()
                self._items.move_to_end(sid)
            return st

    def __len__(self):
        with self._lock:
            return len(self._items)


def handoff_dto(st: SessionState) -> dict:
    s = st.session
    recs = [dict(r.__dict__) for r in s.records]
    answered = [r for r in s.records if r.status != "not_asked"]
    from_model = sum(1 for r in answered if r.source == "model")
    return {
        "session_id": st.id,
        "done": s.done,
        "patient": s.patient,
        "language": st.lang,
        "complaints": [x for x in s.sections if x not in ae.HISTORY_SECTIONS],
        "sections": s.sections,
        "protocol_commit": ae.PROTOCOL_COMMIT,
        "structured_note": s.structured_note(),
        "red_flags": s.red_flags(),
        "records": recs,
        "stats": {
            "questions_recorded": len(answered),
            "answered_by_voice": st.audio_turns,
            "accepted_from_model": from_model,
            "set_by_health_worker": len(answered) - from_model,
            "model_ms_median": int(statistics.median(st.model_ms)) if st.model_ms else None,
        },
    }
