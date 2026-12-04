"""
The complaint list: every Ayu complaint with its wording in each language, who it applies to
(the protocol's own sex and age filters) and an example patient it fits. The app, the scripts
and the demo-mode generator all use this, so none of them is tied to one complaint.
"""
from __future__ import annotations

import hashlib
import re
from typing import Optional

import ayu_engine as ae

from .sessions import localized

# Tried in order when a complaint needs an example patient (demo cases, scripted runs).
EXAMPLE_PATIENTS = [(58, "F"), (45, "M"), (28, "F"), (35, "M"), (8, "F"), (1, "M")]
ADULTS = [(58, "F"), (45, "M"), (34, "F"), (62, "M")]


def complaint_names(P: dict) -> list:
    return sorted(k for k in P if k not in ae.NOT_COMPLAINTS)


def limits(root: dict) -> dict:
    """The protocol's own filters, read the way ayu_engine.is_visible applies them."""
    g = str(root.get("gender", "")).strip()
    lo, hi = ae.age_years(root.get("age-min")), ae.age_years(root.get("age-max"))
    return {"sex": {"0": "F", "1": "M"}.get(g),
            "min_age": round(lo, 3) if lo else None,
            "max_age": round(hi, 3) if hi and hi > 0 else None}


def applies(P: dict, name: str, age: float, sex: str) -> bool:
    return name in ae.IntakeSession(P, [name], {"age": float(age), "gender": sex}).sections


REPRODUCTIVE = re.compile(r"menstru|period|pregnan|breast|vaginal|obstetric", re.I)


def example_patient(P: dict, name: str, age: Optional[float] = None, sex: Optional[str] = None) -> dict:
    """The given patient if the protocol applies to them, otherwise the first example that fits
    (a woman of 28 for menstrual and pregnancy complaints, a 1-year-old for infant ones)."""
    if age is not None and sex and applies(P, name, age, sex):
        return {"age": float(age), "sex": sex}
    order = list(EXAMPLE_PATIENTS)
    # a stable mix of adult men and women across complaints, so both protocol branches get used
    k = int(hashlib.sha256(name.encode("utf-8")).hexdigest(), 16) % len(ADULTS)
    order = [ADULTS[k]] + order
    if REPRODUCTIVE.search(name) or limits(P[name])["sex"] == "F":
        order.insert(0, (28, "F"))
    for a, s in order:
        if applies(P, name, a, s):
            return {"age": float(a), "sex": s}
    raise ValueError(f"no example patient fits {name}")


def catalog(P: dict) -> list:
    out = []
    for name in complaint_names(P):
        lab, miss = ae.labels(P[name]), ae.missing_local(P[name])
        out.append({"name": name, "label": {**localized(lab, miss), "en": name},
                    "group": "msk" if name in ae.MSK_COMPLAINTS else "other",
                    **limits(P[name]), "example_patient": example_patient(P, name)})
    return out


def select(P: dict, spec: str) -> list:
    """'all', 'msk', 'pilot', or a comma-separated list of complaint names (case-insensitive)."""
    names = complaint_names(P)
    key = spec.strip().lower()
    if key == "all":
        return names
    if key == "msk":
        return [n for n in names if n in ae.MSK_COMPLAINTS]
    if key == "pilot":
        return [n for n in names if n in ae.PILOT_COMPLAINTS]
    by_lower = {n.lower(): n for n in names}
    out = []
    for part in (p.strip() for p in spec.split(",") if p.strip()):
        if part.lower() not in by_lower:
            raise ValueError(f"unknown complaint {part!r}")
        out.append(by_lower[part.lower()])
    return out


def suggested_complaints(P: dict, session, findings) -> list:
    """Ayu complaints named in a proposal's findings that are not in the visit yet and fit the patient,
    in the order the patient mentioned them. The health worker decides whether to add them."""
    return [n for n in ae.match_complaints(findings, P)
            if n not in session.sections and ae.is_visible(P[n], session.patient)]


def complaints_of(session) -> list:
    return [x for x in session.sections if x not in ae.HISTORY_SECTIONS]
