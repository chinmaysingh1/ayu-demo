"""Small helpers shared by the scripts: talk to the demo API and rebuild engine turns from its JSON."""
from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

SERVER = pathlib.Path(__file__).resolve().parent.parent / "server"
sys.path.insert(0, str(SERVER))

import ayu_engine as ae  # noqa: E402


class ApiError(RuntimeError):
    def __init__(self, status, detail):
        super().__init__(f"HTTP {status}: {detail}")
        self.status, self.detail = status, detail


class Api:
    def __init__(self, url: str, key: str, timeout: float = 120):
        self.url, self.key, self.timeout = url.rstrip("/"), key, timeout

    def call(self, method: str, path: str, body=None, content_type: str = "application/json"):
        data = None
        if body is not None:
            data = body if isinstance(body, (bytes, bytearray)) else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"X-API-Key": self.key, "Content-Type": content_type,
                                              "Accept": "application/json"})
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                out = json.loads(r.read().decode() or "null")
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode()).get("detail")
            except Exception:
                detail = e.reason
            raise ApiError(e.code, detail) from None
        return out, int((time.monotonic() - t0) * 1000)


def turn_from_dto(d: dict) -> ae.Turn:
    """The engine Turn for a question the API sent (labels missing in a language fall back to English)."""
    def lab(x):
        return {lg: x.get(lg) or x["en"] for lg in ae.PROTOCOL_LANGS}

    def miss(x):
        return frozenset(lg for lg in ae.LOCAL_LANGS if not x.get(lg))

    opts = [ae.Option(o["num"], lab(o["label"]), o["input_type"], o["exclusive"], o["synthetic"], miss(o["label"]))
            for o in d["options"]]
    return ae.Turn(d["section"], d["key"], lab(d["prompt"]), d["mode"], opts, d["required"], d["depth"],
                   opts[0].input_type if d["mode"] == "value" else None, miss(d["prompt"]))


def confirm_body_for(status: str, selected, values, turn=None) -> dict:
    """The /confirm body for a status. `turn` is the question's number: with it the server saves a
    repeated confirm only once."""
    if status == "answered":
        body = {"action": "answer", "selected": list(selected), "values": {str(k): v for k, v in (values or {}).items()}}
    elif status == "unknown":
        body = {"action": "unknown", "selected": list(selected), "values": {}}
    elif status == "declined":
        body = {"action": "declined", "selected": [], "values": {}}
    else:
        body = {"action": "skip", "selected": [], "values": {}}
    if turn is not None:
        body["turn"] = turn
    return body


def select_complaints(config: dict, spec: str) -> list:
    """Complaint entries from /v1/config: 'all', 'msk', 'pilot' or a comma-separated list of names."""
    entries = config["complaints"]
    key = spec.strip().lower()
    if key == "all":
        return entries
    if key == "msk":
        return [c for c in entries if c["group"] == "msk"]
    if key == "pilot":
        return [c for c in entries if c["name"] in ae.PILOT_COMPLAINTS]
    by_lower = {c["name"].lower(): c for c in entries}
    out = []
    for part in (p.strip() for p in spec.split(",") if p.strip()):
        if part.lower() not in by_lower:
            raise SystemExit(f"Unknown complaint {part!r}. Names are as in the app, e.g. 'Knee pain', 'Cough'.")
        out.append(by_lower[part.lower()])
    return out


def fits(entry: dict, age: float, sex: str) -> bool:
    """Whether a complaint's own sex and age limits (from /v1/config) allow this patient."""
    if entry.get("sex") and entry["sex"] != sex:
        return False
    if entry.get("min_age") is not None and age < entry["min_age"]:
        return False
    return entry.get("max_age") is None or age <= entry["max_age"]


# ---- the app's demo library (ios/AyuIntake/DemoLibrary_<lang>.json)
def strip_languages(obj, keep):
    """Drop other languages' wording from {'en','hi','mr','es'} label objects to keep the app small."""
    if isinstance(obj, dict):
        if "en" in obj and set(obj) <= {"en", "hi", "mr", "es"}:
            return {k: v for k, v in obj.items() if k in keep}
        return {k: strip_languages(v, keep) for k, v in obj.items()}
    if isinstance(obj, list):
        return [strip_languages(x, keep) for x in obj]
    return obj


def library_path(target, lang) -> pathlib.Path:
    """A folder means <folder>/DemoLibrary_<lang>.json; a .json path is used as it is."""
    t = pathlib.Path(target)
    return t if t.suffix == ".json" else t / f"DemoLibrary_{lang}.json"


def load_library(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"cases": {}}


def save_library(path: pathlib.Path, lib: dict) -> None:
    lib["cases"] = dict(sorted(lib["cases"].items()))
    path.write_text(json.dumps(lib, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
