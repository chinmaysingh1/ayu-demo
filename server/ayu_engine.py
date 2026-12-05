"""
ayu_engine.py  (v2.1: adds Spanish)

Parse Intelehealth Ayu protocols (v3.1 JSON) and run them as a deterministic intake
state machine. The language model never decides what to ask next: this module does.
The model only turns one spoken answer into a structured, validated proposal.

Answer semantics follow the evaluation pilot (intelehealth_synthetic_intake_pilot_v1):
  answered = the patient gave an answer that maps to the options
  unknown  = the patient says they do not know          (pilot knowledge_status "unknown")
  declined = the patient will not answer                (pilot "declined")
  unclear  = no usable answer; the engine re-asks once  (recorded as "unable" if it persists)
  not_asked questions are recorded as such when a visit ends early, never filled in.
Hedged values keep their hedge ("about 3 weeks", "2-3 weeks") so uncertainty is not lost.

Protocol quirks handled here (all confirmed on commit 8172eab, the commit the pilot audited):
  * root.options are questions ordered by `index`; answers may carry `input-type` or follow-ups
  * `havingNestedQuestion` is unreliable, so follow-ups are detected from tree structure
  * gender "0" = female only, "1" = male only; age-min / age-max are {year, month(s), days}
  * isRequired appears as true / "True" / "required" / "reqiured"
  * a few English labels are placeholders or corrupted; see LABEL_FIXES
  * "Other" is flagged exclusive in 56 places and non-exclusive in 274; treated as non-exclusive
  * 36 bare "Describe" leaves have no input-type; they are treated as free-text inputs
  * a few Hindi / Marathi strings are placeholders or untranslated ("nested-question", "Constant");
    they count as missing, so no English text is shown or spoken as if it were Hindi / Marathi

Languages: the protocols ship English, Hindi and Marathi. Spanish comes from ayu_protocol_es.json
(next to this file), keyed by the English label: a machine translation that native speakers and
clinicians still have to review. A string missing there counts as missing, like a missing Hindi
string. English, Hindi and Marathi prompts are byte-identical to v2, so the v2 adapter still fits.
"""
from __future__ import annotations

import collections
import copy
import json
import pathlib
import re
import subprocess
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

PROTOCOL_REPO = "https://github.com/Intelehealth/intelehealth-ayu-protocols.git"
PROTOCOL_COMMIT = "8172eabe7381605ac401197a10a6ed99b012c42d"   # same commit the evaluation pilot audited
PROTOCOL_VERSION = "v3.1"

PROTOCOL_LANGS = ("en", "hi", "mr", "es")    # languages the question text exists in
LOCAL_LANGS = PROTOCOL_LANGS[1:]             # shown next to the English question in prompts and the app
DEVANAGARI_LANGS = ("hi", "mr")              # shipped inside the Ayu protocols (display-hi / display-mr)
TRANSLATION_FILES = {"es": "ayu_protocol_es.json"}   # added by this project, keyed by English label
SPEECH_LANGS = ("en", "hi", "mr", "es")
LANG_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi", "es": "Spanish"}
STATUSES = ("answered", "unknown", "declined", "unclear")

# Musculoskeletal complaints (orthopedic / joint-care focus)
MSK_COMPLAINTS = [
    "Knee pain", "Hip pain", "Joint pain", "Joint swelling", "Back pain", "Neck pain",
    "Ankle Pain", "Ankle swelling", "Elbow pain", "Wrist pain", "Pain in upper limb",
    "Leg pain", "Calf pain", "Muscle pain", "Limping", "Fall", "Injury",
]
# v3.1 JSON complaints the evaluation pilot maps its 12 scenario families to (source_manifest.json).
# Protocol documentation may be used in every split; the pilot's dialogue never is.
PILOT_COMPLAINTS = [
    "Cough", "Knee pain", "Leg swelling", "Blurred vision", "Heartburn", "Chest tightness",
    "Numbness and tingling of skin", "Urinary frequency", "Back pain", "Abdominal pain",
    "Irregular periods", "Difficulty breathing", "Skin rash",
]
HISTORY_SECTIONS = ["Past Medical History", "Social & Family History", "Menstrual & Obstetric History"]
NOT_COMPLAINTS = set(HISTORY_SECTIONS) | {"Physical Examination"}

NONE_LABELS = {"en": "None of these", "hi": "इनमें से कोई नहीं", "mr": "यापैकी काहीही नाही", "es": "Ninguno de estos"}
SPEECH_INPUT_TYPES = {"text", "duration", "number", "date"}   # "camera" cannot be answered by voice

# English labels that are placeholders or corrupted in v3.1. The Hindi / Marathi strings of the
# Cough node both read "abdominal pain", which is what the corrupted English was meant to say.
LABEL_FIXES = {
    "EnteAbdominal painr Text": "Abdominal pain",
    "[Enter additional information]": "Additional information",
    "Enter additional information": "Additional information",
    "Enter number": "Number",
}
EXCLUSIVITY_OVERRIDES = {"other": False, "none": True}
# Leaves that are clearly free-text prompts but lack an input-type in the JSON
INPUT_LABEL_RE = re.compile(r"^(describe|specify|please specify|other details|enter details)$", re.I)
DONT_KNOW_RE = re.compile(r"^(don'?t know|do not know|unknown|not sure)$", re.I)


# --------------------------------------------------------------------------- loading
def find_protocol_dir(repo_dir, version=PROTOCOL_VERSION):
    d = pathlib.Path(repo_dir) / "protocols" / version / "All Protocols (JSON)"
    if not d.exists():
        raise FileNotFoundError(f"No JSON protocols at {d}")
    return d


def load_protocols(repo_dir, version=PROTOCOL_VERSION):
    """Every protocol JSON file as {name: root_node}. Name = file stem (folder ' chiefComplaints' has a leading space)."""
    return {f.stem.strip(): json.loads(f.read_text(encoding="utf-8"))
            for f in sorted(find_protocol_dir(repo_dir, version).rglob("*.json"))}


def load_translations(folder=None):
    """{lang: {English label: wording}} from the translation files next to this module (or in `folder`).
    A missing file gives an empty table, so that language falls back to English and is marked missing."""
    folder = pathlib.Path(folder) if folder else pathlib.Path(__file__).resolve().parent
    out = {}
    for lg, name in TRANSLATION_FILES.items():
        path = folder / name
        out[lg] = json.loads(path.read_text(encoding="utf-8"))["strings"] if path.exists() else {}
    return out


TRANSLATIONS = load_translations()


def protocol_commit(repo_dir):
    try:
        return subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None


# --------------------------------------------------------------------------- helpers
def truthy(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in {"true", "1", "yes", "required", "reqiured"}


def clean(text):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return re.sub(r"\*+$", "", text).strip()


def has_local(text):
    """True if a Hindi / Marathi protocol string is real: it has Devanagari, or is an acronym such as 'IUCD'."""
    t = clean(text)
    if not t:
        return False
    if any("\u0900" <= c <= "\u097F" for c in t):
        return True
    return t.replace(" ", "").isalpha() and t.replace(" ", "").isupper()


def _en_label(node, en_key="text"):
    en = clean(node.get(en_key) or node.get("text"))
    return LABEL_FIXES.get(en, en)


def local_label(node, lg, en=None):
    """A node's wording in one local language, or None if there is none (Hindi / Marathi from the
    protocol itself, Spanish from the translation table)."""
    if lg in DEVANAGARI_LANGS:
        v = node.get(f"display-{lg}")
        return clean(v) if has_local(v) else None
    return TRANSLATIONS.get(lg, {}).get(_en_label(node) if en is None else en) or None


def labels(node, en_key="text"):
    """{'en','hi','mr','es'} wording. A missing local string falls back to English; see missing_local()."""
    en = _en_label(node, en_key)
    return {"en": en, **{lg: local_label(node, lg, en) or en for lg in LOCAL_LANGS}}


def missing_local(node, en_key="text"):
    en = _en_label(node, en_key)
    return frozenset(lg for lg in LOCAL_LANGS if not local_label(node, lg, en))


def as_question(lg, text, missing=()):
    """An answer label turned into a question ('Vomiting' -> 'Vomiting?'; Spanish opens with '¿')."""
    return f"¿{text}?" if lg == "es" and lg not in missing else text + "?"


def input_type_of(node):
    """The node's input-type, or 'text' for a bare 'Describe'-style leaf that lacks one."""
    it = node.get("input-type")
    if it:
        return it
    if not node.get("options") and INPUT_LABEL_RE.match(clean(node.get("text"))):
        return "text"
    return None


def is_dont_know(label_en):
    return bool(DONT_KNOW_RE.match(label_en.strip()))


def age_years(spec):
    if spec is None or spec == "":
        return None
    if isinstance(spec, dict):
        y = float(spec.get("year", 0) or 0)
        m = float(spec.get("month", spec.get("months", 0)) or 0)
        d = float(spec.get("days", 0) or 0)
        return y + m / 12 + d / 365
    try:
        return float(spec)
    except (TypeError, ValueError):
        return None


def is_visible(node, patient):
    """Protocol gender and age filters. patient = {'age': years, 'gender': 'F' or 'M'}."""
    if not patient:
        return True
    g = str(node.get("gender", "")).strip()
    pg = (patient.get("gender") or "").upper()[:1]
    if (g == "0" and pg == "M") or (g == "1" and pg == "F"):
        return False
    age = patient.get("age")
    if age is not None:
        lo, hi = age_years(node.get("age-min")), age_years(node.get("age-max"))
        if lo is not None and age < lo:
            return False
        if hi is not None and hi > 0 and age > hi:
            return False
    return True


def visible_children(node, patient):
    return [c for c in (node.get("options") or [])
            if is_visible(c, patient) and c.get("input-type", "") != "camera"]


def sort_by_index(nodes):
    def key(item):
        i, n = item
        try:
            return (float(n.get("index")), i)
        except (TypeError, ValueError):
            return (1e9, i)
    return [n for _, n in sorted(enumerate(nodes), key=key)]


# --------------------------------------------------------------------------- values
_UNIT = r"(hours?|hrs?|days?|weeks?|wks?|months?|mos?|years?|yrs?)"
_UNIT_BASE = {"h": "hour", "d": "day", "w": "week", "m": "month", "y": "year"}
_HEDGE = re.compile(r"\b(about|around|approximately|approx|roughly|nearly|almost|maybe|perhaps)\b|~", re.I)
_NUM = r"(\d+(?:\.\d+)?)"


_WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
              "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
              "couple of": 2}


def _words_to_digits(s):
    """English number words to digits: 'two or three weeks' -> '2 or 3 weeks', 'a month' -> '1 month'."""
    for w in sorted(_WORD_NUMS, key=len, reverse=True):
        s = re.sub(rf"\b{w}\b", str(_WORD_NUMS[w]), s)
    return re.sub(r"\b(a|an)\s+(?=(hour|day|week|month|year)s?\b)", "1 ", s)


# Spanish values ("unos 3 días", "de 2 a 3 semanas", "más de un año") are rewritten to the English
# forms above before parsing, so every language normalises to the same canonical English value.
# The rewrite only runs when a Spanish unit, number or qualifier word is present, so English,
# Hindi and Marathi values are parsed exactly as in v2.
_ES_HINT = re.compile(r"\b(horas?|d[ií]as?|semanas?|mes(es)?|a[ñn]os?|un|una|uno|unos|unas|dos|tres|cuatro|"
                      r"cinco|seis|siete|ocho|nueve|diez|doce|quince|veinte|treinta|m[aá]s|menos|"
                      r"aproximadamente|alrededor|como|casi|hace|desde|entre|o|ó|y)\b")
_ES_WORD_NUMS = {"un par de": 2, "uno": 1, "una": 1, "un": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
                 "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12,
                 "quince": 15, "veinte": 20, "treinta": 30}
_ES_UNITS = [(r"horas", "hours"), (r"hora", "hour"), (r"d[ií]as", "days"), (r"d[ií]a", "day"),
             (r"semanas", "weeks"), (r"semana", "week"), (r"meses", "months"), (r"mes", "month"),
             (r"a[ñn]os", "years"), (r"a[ñn]o", "year")]
_ES_QUAL = [(r"m[aá]s o menos", "about"), (r"m[aá]s de", "more than"), (r"menos de", "less than"),
            (r"aproximadamente|alrededor de|cerca de|como|unos|unas", "about"), (r"casi", "almost")]


def _spanish_to_english(s):
    """'unos 3 días' -> 'about 3 days', 'de 2 a 3 semanas' -> '2 to 3 weeks'. Input is lower-case."""
    if not _ES_HINT.search(s):
        return s
    for pat, rep in _ES_QUAL:
        s = re.sub(rf"\b(?:{pat})\b", rep, s)
    for w in sorted(_ES_WORD_NUMS, key=len, reverse=True):
        s = re.sub(rf"\b{w}\b", str(_ES_WORD_NUMS[w]), s)
    for pat, rep in _ES_UNITS:
        s = re.sub(rf"\b{pat}\b", rep, s)
    return re.sub(rf"{_NUM}\s+(?:a|o|ó|y)\s+{_NUM}", r"\1 to \2", s)


def _num(s):
    return s[:-2] if s.endswith(".0") else s


def match_text(text):
    """Lower-case, punctuation to spaces, keep letters / marks / digits of every script (Devanagari safe)."""
    out = []
    for ch in unicodedata.normalize("NFC", str(text or "")).lower():
        cat = unicodedata.category(ch)
        out.append(ch if cat[0] in "LMN" else " ")
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _unit(u, n):
    base = _UNIT_BASE[u[0].lower()]
    return base if n == "1" else base + "s"


def normalize_duration(text):
    """'3 week' -> '3 weeks'; 'about 3 weeks' -> 'about 3 weeks'; '2 to 3 weeks' -> '2-3 weeks';
    'more than a year' is not parsed (no digits) and returns None. Hedges are kept on purpose."""
    s = _words_to_digits(_spanish_to_english(clean(text).lower()))
    m = re.search(rf"{_NUM}\s*(?:-|–|to|or)\s*{_NUM}\s*{_UNIT}\b", s)
    if m:
        a, b = _num(m.group(1)), _num(m.group(2))
        if a != b:
            return f"{a}-{b} {_unit(m.group(3), 'many')}"
    m = re.search(rf"(more than|over|less than|under)?\s*{_NUM}\s*{_UNIT}\b", s)
    if not m:
        return None
    n = _num(m.group(2))
    qual = {"more than": "more than ", "over": "more than ", "less than": "less than ",
            "under": "less than "}.get(m.group(1) or "", "")
    if not qual and (_HEDGE.search(s[:m.start()]) or re.search(r"\bor so\b", s[m.end():])):
        qual = "about "
    return f"{qual}{n} {_unit(m.group(3), n)}"


def normalize_number(text):
    s = _words_to_digits(_spanish_to_english(clean(text).lower()))
    m = re.search(rf"{_NUM}\s*(?:-|–|to|or)\s*{_NUM}", s)
    if m and _num(m.group(1)) != _num(m.group(2)):
        return f"{_num(m.group(1))}-{_num(m.group(2))}"
    m = re.search(_NUM, s)
    if not m:
        return None
    return ("about " if _HEDGE.search(s[:m.start()]) else "") + _num(m.group(1))


def normalize_value(input_type, value):
    value = clean(value)
    if not value:
        return None
    if input_type == "duration":
        return normalize_duration(value)
    if input_type == "number":
        return normalize_number(value)
    return value


def comparable(input_type, value):
    """Form used when scoring: normalised, and for free text lower-cased without punctuation."""
    v = normalize_value(input_type, value) if input_type else clean(value)
    if v is None:
        return None
    if input_type in (None, "text", "date"):
        v = match_text(v)
    return v


# --------------------------------------------------------------------------- turns
@dataclass
class Option:
    num: int
    label: dict
    input_type: Optional[str] = None   # value captured inline when this option is chosen
    exclusive: bool = False            # "None" style options that cannot be combined
    synthetic: bool = False            # added by the engine, not in the protocol
    missing: frozenset = frozenset()   # languages with no translated label in the protocol
    node: Optional[dict] = field(default=None, repr=False, compare=False)
    input_node: Optional[dict] = field(default=None, repr=False, compare=False)

    @property
    def dont_know(self):
        return is_dont_know(self.label["en"])


@dataclass
class Turn:
    section: str
    key: str              # short English label, e.g. "Onset"
    prompt: dict          # question wording per protocol language
    mode: str             # "single" | "multi" | "value"
    options: list
    required: bool = True
    depth: int = 1
    input_type: Optional[str] = None
    prompt_missing: frozenset = frozenset()

    def to_dict(self):
        return {
            "section": self.section, "key": self.key, "prompt": self.prompt, "mode": self.mode,
            "required": self.required, "depth": self.depth, "input_type": self.input_type,
            "prompt_missing": sorted(self.prompt_missing),
            "options": [{"num": o.num, "label": o.label, "input_type": o.input_type, "exclusive": o.exclusive,
                         "synthetic": o.synthetic, "missing": sorted(o.missing)} for o in self.options],
        }

    @classmethod
    def from_dict(cls, d):
        opts = [Option(o["num"], o["label"], o.get("input_type"), o.get("exclusive", False),
                       o.get("synthetic", False), frozenset(o.get("missing", []))) for o in d["options"]]
        return cls(d["section"], d["key"], d["prompt"], d["mode"], opts, d.get("required", True),
                   d.get("depth", 1), d.get("input_type"), frozenset(d.get("prompt_missing", [])))

    def signature(self):
        """Identity of a question independent of which protocol it appears in."""
        return json.dumps([self.prompt["en"], self.mode,
                           [[o.label["en"], o.input_type, o.exclusive] for o in self.options]],
                          ensure_ascii=False)


def inline_input(opt_node):
    """An answer needs a value if it is an input itself, or has exactly one child that is an input."""
    it = input_type_of(opt_node)
    if it in SPEECH_INPUT_TYPES:
        return it, opt_node
    kids = [c for c in (opt_node.get("options") or []) if c.get("input-type", "") != "camera"]
    if len(kids) == 1 and input_type_of(kids[0]) in SPEECH_INPUT_TYPES and not kids[0].get("options"):
        return input_type_of(kids[0]), kids[0]
    return None, None


def _make_option(i, k, multi):
    it, inode = inline_input(k)
    lab = labels(k)
    exclusive = truthy(k.get("exclude-from-multi-choice"))
    exclusive = EXCLUSIVITY_OVERRIDES.get(lab["en"].lower(), exclusive) if multi else exclusive
    return Option(i, lab, it, exclusive, False, missing_local(k), k, inode)


def question_turn(qnode, section, patient, depth=1):
    kids = visible_children(qnode, patient)
    if not kids:
        return None
    if len(kids) == 1 and inline_input(kids[0])[0]:
        mode = "value"
    elif truthy(qnode.get("multi-choice")) or str(qnode.get("display", "")).strip().endswith("*"):
        mode = "multi"
    else:
        mode = "single"
    opts = [_make_option(i, k, mode == "multi") for i, k in enumerate(kids, 1)]
    if mode == "multi" and not any(o.exclusive for o in opts):
        opts.append(Option(len(opts) + 1, dict(NONE_LABELS), None, True, True))
    required = truthy(qnode.get("isRequired")) if "isRequired" in qnode else True
    return Turn(section, clean(qnode.get("text")), labels(qnode, "display"), mode, opts, required, depth,
                opts[0].input_type if mode == "value" else None, missing_local(qnode, "display"))


def value_turn(input_node, parent_label, parent_missing, section, depth):
    """A follow-up that only asks for a value, e.g. 'Hypertension: Duration'."""
    it = input_type_of(input_node)
    own = labels(input_node, "display")
    if input_node.get("display"):
        prompt, pmiss = own, missing_local(input_node, "display")
    else:
        prompt = {lg: f"{parent_label.get(lg, parent_label['en'])}: {own[lg]}" for lg in PROTOCOL_LANGS}
        pmiss = missing_local(input_node, "display") | frozenset(parent_missing)
    opt = Option(1, labels(input_node), it, False, False, missing_local(input_node), input_node, input_node)
    return Turn(section, f"{parent_label['en']}: {labels(input_node)['en']}", prompt, "value",
                [opt], truthy(input_node.get("isRequired", False)), depth, it, pmiss)


def subquestion_turn(opt_node, section, patient, depth):
    """An answer whose children are bare leaves (e.g. 'Vomiting' -> No / Yes) acts as a question."""
    kids = visible_children(opt_node, patient)
    lab, miss = labels(opt_node), missing_local(opt_node)
    opts = [_make_option(i, k, False) for i, k in enumerate(kids, 1)]
    return Turn(section, lab["en"], {lg: as_question(lg, lab[lg], miss) for lg in PROTOCOL_LANGS}, "single",
                opts, True, depth, None, miss)


def followups(turn, selected, patient):
    """Queue items triggered by the chosen options, in protocol order."""
    items = []
    for num in selected:
        opt = turn.options[num - 1]
        if opt.synthetic or opt.node is None:
            continue
        kids = [k for k in visible_children(opt.node, patient) if k is not opt.input_node]
        if not kids:
            continue
        if all(not k.get("options") and not input_type_of(k) for k in kids):
            items.append(("subq", opt.node, None, None, turn.depth + 1))
            continue
        generic = opt.label["en"].strip().lower() in {"yes", "no"}   # "Yes: Duration" reads badly
        ctx = ({"en": turn.key, **{lg: turn.prompt.get(lg, turn.key) for lg in LOCAL_LANGS}} if generic
               else opt.label)
        ctx_missing = turn.prompt_missing if generic else opt.missing
        for k in kids:
            if input_type_of(k) in SPEECH_INPUT_TYPES:
                items.append(("value", k, ctx, ctx_missing, turn.depth + 1))
            elif k.get("options"):
                items.append(("question", k, None, None, turn.depth + 1))
    return items


def build_turn(kind, node, parent_label, parent_missing, section, patient, depth):
    if kind == "question":
        return question_turn(node, section, patient, depth)
    if kind == "value":
        return value_turn(node, parent_label, parent_missing or frozenset(), section, depth)
    return subquestion_turn(node, section, patient, depth)


# --------------------------------------------------------------------------- validation
def validate_answer(turn, selected, values=None):
    """Check an *answered* proposal against the turn. Returns (clean_values, errors)."""
    errors, values = [], {int(k): v for k, v in (values or {}).items()}
    n = len(turn.options)
    if not selected:
        return {}, ["no option selected"]
    if any((not isinstance(s, int)) or s < 1 or s > n for s in selected):
        return {}, [f"option numbers must be between 1 and {n}"]
    if len(set(selected)) != len(selected):
        errors.append("duplicate options")
    if turn.mode in ("single", "value") and len(set(selected)) > 1:
        errors.append("this question takes exactly one option")
    if turn.mode == "multi" and len(set(selected)) > 1 and any(turn.options[s - 1].exclusive for s in selected):
        errors.append("an exclusive option (e.g. 'None') cannot be combined with others")
    clean_values = {}
    for s in dict.fromkeys(selected):
        opt = turn.options[s - 1]
        if opt.input_type:
            v = normalize_value(opt.input_type, values.get(s))
            if v is None and (turn.required or turn.mode == "value"):
                hint = ' like "3 weeks"' if opt.input_type == "duration" else ""
                errors.append(f"option {s} needs a {opt.input_type} value{hint}")
            elif v is not None:
                clean_values[s] = v
    return clean_values, errors


def validate_proposal(turn, prop):
    """Status-aware check of a parsed model proposal. Returns (clean_values, errors)."""
    status, selected = prop.get("status"), prop.get("selected") or []
    if status not in STATUSES:
        return {}, [f"status must be one of {STATUSES}"]
    if status == "answered":
        return validate_answer(turn, selected, prop.get("values"))
    if status == "unknown":
        bad = [s for s in selected if not (1 <= s <= len(turn.options) and turn.options[s - 1].dont_know)]
        return {}, ([f"with status unknown, only a \"Don't know\" option may be selected (got {bad})"] if bad else [])
    if selected:
        return {}, [f"with status {status}, selected must be empty"]
    return {}, []


# --------------------------------------------------------------------------- session
@dataclass
class AnswerRecord:
    section: str
    key: str
    prompt_en: str
    mode: str
    depth: int
    status: str                      # answered | unknown | declined | unable | skipped | not_asked
    selected: list = field(default_factory=list)   # English option labels
    values: dict = field(default_factory=dict)     # English option label -> value
    transcript: Optional[str] = None
    other_findings: list = field(default_factory=list)
    source: str = "chw"              # model | chw | sim


STATUS_TEXT = {
    "unknown": "patient does not know",
    "declined": "patient declined to answer",
    "unable": "no clear answer after asking again",
    "skipped": "skipped by health worker (not asked)",
    "not_asked": "not asked (visit ended before this question)",
}


class IntakeSession:
    """
    Deterministic walk through one or more Ayu protocols.

        s = IntakeSession(protocols, ["Knee pain"], {"age": 52, "gender": "F"})
        while not s.done:
            turn = s.current                  # what to ask
            s.submit([2], {})                 # or s.apply(parsed_model_proposal)
        print(s.structured_note())
    """

    def __init__(self, protocols, complaints, patient, include_history=True, max_attempts=2):
        self.patient = dict(patient or {})
        self.max_attempts = max_attempts
        self._stopped = False
        self.records, self.sections = [], []
        self.queue = collections.deque()
        missing = [c for c in complaints if c not in protocols]
        if missing:
            raise KeyError(f"Unknown protocol(s): {missing}")
        names = list(complaints) + ([h for h in HISTORY_SECTIONS if h in protocols] if include_history else [])
        for name in names:
            root = protocols[name]
            if not is_visible(root, self.patient):
                continue
            self.sections.append(name)
            for q in sort_by_index(visible_children(root, self.patient)):
                self.queue.append((name, "question", q, None, None, 1))
        self._current, self._attempts = None, 0
        self._advance()

    @property
    def done(self):
        return self._current is None

    @property
    def current(self):
        return self._current

    def _advance(self):
        self._current, self._attempts = None, 0
        while self.queue:
            section, kind, node, plabel, pmiss, depth = self.queue.popleft()
            t = build_turn(kind, node, plabel, pmiss, section, self.patient, depth)
            if t is not None and t.options:
                self._current = t
                return

    def _record(self, status, selected=(), values=None, transcript=None, findings=(), source="chw"):
        t = self._current
        self.records.append(AnswerRecord(t.section, t.key, t.prompt["en"], t.mode, t.depth, status,
                                         [t.options[s - 1].label["en"] for s in selected],
                                         {t.options[s - 1].label["en"]: v for s, v in (values or {}).items()},
                                         transcript, list(findings or []), source))

    def submit(self, selected, values=None, transcript=None, other_findings=None, source="chw"):
        """Record an answer (option numbers, 1-based) and queue its follow-ups."""
        t = self._current
        if t is None:
            raise RuntimeError("Session is finished")
        selected = [int(s) for s in selected]
        clean_values, errors = validate_answer(t, selected, values)
        if errors:
            raise ValueError("; ".join(errors))
        self._record("answered", selected, clean_values, transcript, other_findings, source)
        for item in reversed(followups(t, selected, self.patient)):
            self.queue.appendleft((t.section,) + item)
        self._advance()

    def mark_unknown(self, selected=(), transcript=None, other_findings=None, source="chw"):
        """Patient does not know. A protocol "Don't know" option may be passed as `selected`."""
        t = self._current
        if any(not t.options[s - 1].dont_know for s in selected):
            raise ValueError("only a \"Don't know\" option can be recorded as unknown")
        self._record("unknown", list(selected), None, transcript, other_findings, source)
        self._advance()

    def mark_declined(self, transcript=None, source="chw"):
        self._record("declined", transcript=transcript, source=source)
        self._advance()

    def unclear(self, transcript=None):
        """No usable answer. Returns True if the question should be asked again."""
        self._attempts += 1
        if self._attempts < self.max_attempts:
            return True
        self._record("unable", transcript=transcript)
        self._advance()
        return False

    def skip(self):
        self._record("skipped")
        self._advance()

    def add_complaints(self, protocols, names):
        """
        Add complaints mid-visit, in the order given (for example the order the patient mentioned
        them). Their protocols are asked after the complaints already queued and before the history
        sections; the question on screen does not change. The engine, not the model, decides what
        each protocol asks. Returns (added, skipped) with skipped = [(name, reason)].
        """
        added, skipped = [], []
        for name in names:
            if self._stopped:
                skipped.append((name, "the visit has ended"))
            elif name not in protocols or name in NOT_COMPLAINTS:
                skipped.append((name, "not an Ayu complaint"))
            elif name in self.sections:
                skipped.append((name, "already in this visit"))
            elif not is_visible(protocols[name], self.patient):
                skipped.append((name, "does not apply to this patient's age or sex"))
            else:
                root = protocols[name]
                items = [(name, "question", q, None, None, 1) for q in sort_by_index(visible_children(root, self.patient))]
                pos = next((i for i, it in enumerate(self.queue) if it[0] in HISTORY_SECTIONS), len(self.queue))
                for k, it in enumerate(items):
                    self.queue.insert(pos + k, it)
                spos = next((i for i, x in enumerate(self.sections) if x in HISTORY_SECTIONS), len(self.sections))
                self.sections.insert(spos, name)
                added.append(name)
        if added and self._current is None and not self._stopped:
            self._advance()          # the visit had finished: carry on with the new complaints
        return added, skipped

    def stop(self):
        """End the visit now. Every remaining question is recorded as not asked (never filled in)."""
        self._stopped = True
        while self._current is not None:
            self._record("not_asked")
            self._current = None
            while self.queue:
                section, kind, node, plabel, pmiss, depth = self.queue.popleft()
                t = build_turn(kind, node, plabel, pmiss, section, self.patient, depth)
                if t is not None and t.options:
                    self._current = t
                    break

    def apply(self, prop, source="model"):
        """Apply a parsed, validated proposal. Returns 'saved', 'ask_again' or 'moved_on'."""
        _, errors = validate_proposal(self._current, prop)
        if errors:
            raise ValueError("; ".join(errors))
        st = prop["status"]
        if st == "answered":
            self.submit(prop["selected"], prop["values"], prop.get("transcript"), prop.get("other_findings"), source)
            return "saved"
        if st == "unknown":
            self.mark_unknown(prop.get("selected") or [], prop.get("transcript"), prop.get("other_findings"), source)
            return "saved"
        if st == "declined":
            self.mark_declined(prop.get("transcript"), source)
            return "saved"
        return "ask_again" if self.unclear(prop.get("transcript")) else "moved_on"

    def progress(self):
        return {"recorded": len(self.records), "queued": len(self.queue) + (0 if self.done else 1)}

    def structured_note(self):
        """Deterministic, Ayu-style note. This is the source of truth for the doctor."""
        p = self.patient
        age = p.get("age", "?")
        age = int(age) if isinstance(age, float) and age.is_integer() else age
        lines = [f"Patient: {age} y, {p.get('gender', '?')}"]
        by_section = collections.OrderedDict()
        for r in self.records:
            by_section.setdefault(r.section, []).append(r)
        for section, recs in by_section.items():
            lines.append(f"\n► {section}")
            for r in recs:
                if r.status == "answered":
                    ans = (next(iter(r.values.values()), "") if r.mode == "value" else
                           ", ".join(f"{s} ({r.values[s]})" if s in r.values else s for s in r.selected))
                else:
                    ans = f"[{STATUS_TEXT[r.status]}]"
                lines.append(f"{'  ' * r.depth}• {r.key}: {ans}")
        extra = collections.OrderedDict()      # one line per symptom, however often it was repeated
        for r in self.records:
            for f in r.other_findings:
                e = extra.setdefault(f.strip().lower(), {"label": f.strip(), "sections": [], "n": 0})
                e["n"] += 1
                if r.section not in e["sections"]:
                    e["sections"].append(r.section)
        if extra:
            lines.append("\n► Patient also mentioned (unprompted)")
            lines += [f"  • {e['label']} (during {', '.join(e['sections'])}"
                      + (f"; mentioned {e['n']} times)" if e["n"] > 1 else ")") for e in extra.values()]
        return "\n".join(lines)

    def red_flags(self, rules=None):
        return evaluate_red_flags(self.records, rules or RED_FLAG_RULES)

    def to_json(self):
        return {"patient": self.patient, "sections": self.sections, "protocol_commit": PROTOCOL_COMMIT,
                "records": [r.__dict__ for r in self.records], "red_flags": self.red_flags()}


# --------------------------------------------------------------------------- red flags
# PROVISIONAL, UNREVIEWED rules for an orthopedic / joint-care pilot. Each one needs a clinician's
# sign-off and an authoritative source before anyone relies on it (same status as the pilot's
# escalation expectations). A rule fires when every group in "all" has at least one regex match
# among the answered options and values within one section.
RED_FLAG_RULES = [
    {"name": "Hot swollen joint with fever: consider septic arthritis",
     "sections": ["Knee pain", "Hip pain", "Joint pain", "Joint swelling", "Ankle Pain",
                  "Ankle swelling", "Elbow pain", "Wrist pain"],
     "all": [[r"swelling", r"redness"], [r"^fever$", r"chills"]]},
    {"name": "Injury with inability to walk or bear weight: consider fracture",
     "sections": None,
     "all": [[r"^injury$", r"sprain", r"fall", r"history of injury"],
             [r"unable to bear weight", r"unable to walk"]]},
    {"name": "Back pain with bladder symptoms or leg weakness: consider cauda equina / cord compression",
     "sections": ["Back pain"],
     "all": [[r"incontinence of urine", r"retention of urine", r"weakness of lower limbs"]]},
    {"name": "Back or neck pain with fever, weight loss or night sweats: consider infection (e.g. spinal TB) or malignancy",
     "sections": ["Back pain", "Neck pain"],
     "all": [[r"^fever$", r"weight loss", r"night sweats"]]},
    {"name": "Worst possible pain reported",
     "sections": None,
     "all": [[r"worst pain possible"]]},
]

# Keyword screen over transcripts and unprompted statements. Hits are prompts for the health
# worker to check, not diagnoses.
KEYWORD_FLAGS = {
    "Possible chest pain": [r"chest pain", r"सीने में दर्द", r"छाती में दर्द", r"छातीत दुख", r"dolor (de|en el) pecho"],
    "Possible breathing difficulty": [r"can'?t breathe", r"सांस (नहीं|लेने में)", r"श्वास घ्यायला", r"no puedo respirar"],
    "Possible loss of consciousness": [r"unconscious", r"fainted", r"बेहोश", r"बेशुद्ध", r"me desmay"],
}


def evaluate_red_flags(records, rules=RED_FLAG_RULES):
    hits = []
    for rule in rules:
        for s in sorted({r.section for r in records}):
            if rule["sections"] is not None and s not in rule["sections"]:
                continue
            answers = [a.lower() for r in records if r.section == s and r.status == "answered"
                       for a in list(r.selected) + list(r.values.values())]
            if all(any(re.search(rx, a) for rx in group for a in answers) for group in rule["all"]):
                hits.append({"flag": rule["name"], "section": s, "kind": "rule"})
    text = " ".join(filter(None, [r.transcript for r in records] +
                           [f for r in records for f in r.other_findings])).lower()
    for name, rxs in KEYWORD_FLAGS.items():
        if any(re.search(rx, text) for rx in rxs):
            hits.append({"flag": name, "section": None, "kind": "keyword"})
    return hits


# --------------------------------------------------------------------------- model I/O
# The SAME builders are used for training data and for inference. Keep them in sync.
SYSTEM_PROMPT = (
    "You are a clinical intake assistant helping a community health worker in rural India. "
    "You hear one spoken answer from a patient to one protocol question. Map the answer to the "
    "numbered options. Record only what the patient said: never guess, never invent medicine names, "
    "and keep hedges such as 'about'. Reply with JSON only."
)
VALUE_HINTS = {
    "duration": 'a duration like "3 weeks", "about 3 weeks" or "2-3 weeks" (hours, days, weeks, months, years)',
    "number": 'digits, e.g. "3", "about 3" or "2-3"',
    "date": 'the date as spoken, in English (e.g. "March 2025")',
    "text": "a short English rendering of what the patient said",
}
MODE_HINTS = {
    "single": "choose exactly one option",
    "multi": "choose all options that apply",
    "value": "option 1 with the value the patient gave",
}
RULES_LINE = (
    'status: "answered"; "unknown" if the patient does not know (select a "Don\'t know" option if there is '
    'one, otherwise leave selected empty); "declined" if the patient will not answer; "unclear" if there is '
    'no usable answer. If the patient corrects themselves, use the correction.'
)
JSON_LINE = (
    'Reply with JSON: {"transcript": "<patient words, original language>", "status": "<status>", '
    '"selected": [<option numbers>], "values": {"<option number>": "<value>"}, '
    '"other_findings": ["<other symptoms mentioned, in English>"]}'
)


def build_user_text(turn, lang):
    """Prompt text for one turn. The local wording is shown only where it exists (never English posing
    as Hindi, Marathi or Spanish). English, Hindi and Marathi output is identical to v2."""
    lines = [f"Section: {turn.section}"]
    local = lang in LOCAL_LANGS
    if local and lang not in turn.prompt_missing and turn.prompt.get(lang):
        lines.append(f"Question asked ({LANG_NAMES[lang]}): {turn.prompt[lang]}")
    lines += [f"Question (English): {turn.prompt['en']}", f"Answer type: {MODE_HINTS[turn.mode]}", "Options:"]
    for o in turn.options:
        loc_label = o.label.get(lang, o.label["en"])
        loc = (f" ({loc_label})" if local and lang not in o.missing and loc_label != o.label["en"] else "")
        need = f"  [needs value: {VALUE_HINTS[o.input_type]}]" if o.input_type else ""
        lines.append(f"{o.num}. {o.label['en']}{loc}{need}")
    lines += [RULES_LINE, JSON_LINE]
    return "\n".join(lines)


def build_messages(turn_or_text, lang, audio, answer_json=None):
    """
    Gemma 4 chat messages. Google's model card recommends audio AFTER the text instruction;
    whatever order is used, training and inference must match (this function guarantees it).
    `audio` is a 16 kHz mono float array (or a path/URL at inference time).
    """
    text = turn_or_text if isinstance(turn_or_text, str) else build_user_text(turn_or_text, lang)
    msgs = [
        {"role": "system", "content": [{"type": "text", "text": SYSTEM_PROMPT}]},
        {"role": "user", "content": [{"type": "text", "text": text}, {"type": "audio", "audio": audio}]},
    ]
    if answer_json is not None:
        msgs.append({"role": "assistant", "content": [{"type": "text", "text": answer_json}]})
    return msgs


def target_json(transcript, status, selected=(), values=None, other_findings=()):
    obj = {"transcript": transcript, "status": status, "selected": list(selected),
           "values": {str(k): v for k, v in (values or {}).items()},
           "other_findings": list(other_findings or [])}
    return json.dumps(obj, ensure_ascii=False)


def parse_model_output(text, turn=None):
    """Extract and check the JSON answer. Returns (proposal or None, errors)."""
    s = str(text)
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        return None, ["no JSON object in output"]
    try:
        obj = json.loads(s[a:b + 1])
    except json.JSONDecodeError as e:
        return None, [f"invalid JSON: {e.msg}"]
    if not isinstance(obj, dict):
        return None, ["JSON is not an object"]
    try:
        status = obj.get("status")
        if status is None and "unclear" in obj:          # tolerate the v1 output format
            status = "unclear" if truthy(obj["unclear"]) else "answered"
        prop = {
            "transcript": str(obj.get("transcript", "")),
            "status": str(status or "answered").strip().lower(),
            "selected": [int(x) for x in (obj.get("selected") or [])],
            "values": {int(k): str(v) for k, v in (obj.get("values") or {}).items()},
            "other_findings": [str(x) for x in (obj.get("other_findings") or [])],
        }
    except (TypeError, ValueError, AttributeError) as e:
        return None, [f"wrong field types: {e}"]
    errors = []
    if turn is not None:
        prop["values"], errors = validate_proposal(turn, prop)
    return prop, errors


def score(pred, gold, turn=None, errors=None):
    """
    Per-example metrics. pred from parse_model_output (None if unparseable); gold = target dict;
    turn = Turn or turn dict (for value normalisation); errors = validation errors for pred.
    A proposal that fails validation scores 0 on selection and values but keeps json/status credit.
    """
    zero = {"json_ok": 0, "status_ok": 0, "selection_exact": 0, "values_ok": 0, "findings_exact": 0}
    if pred is None:
        return zero
    if isinstance(turn, dict):
        turn = Turn.from_dict(turn)
    types = {o.num: o.input_type for o in turn.options} if turn else {}
    valid = not errors
    g_vals = {int(k): comparable(types.get(int(k)), v) for k, v in gold.get("values", {}).items()}
    p_vals = {int(k): comparable(types.get(int(k)), v) for k, v in pred.get("values", {}).items()}
    norm_f = lambda xs: sorted({x.strip().lower() for x in xs})  # noqa: E731
    return {
        "json_ok": 1,
        "status_ok": int(pred["status"] == gold["status"]),
        "selection_exact": int(valid and sorted(pred["selected"]) == sorted(gold["selected"])),
        "values_ok": int(valid and all(p_vals.get(k) == v for k, v in g_vals.items())),
        "findings_exact": int(norm_f(pred.get("other_findings", [])) == norm_f(gold.get("other_findings", []))),
    }


def unsupported_numbers(generated, source):
    """Numbers in an LLM summary that do not appear in the structured note (cheap hallucination check)."""
    src = set(re.findall(r"\d+(?:\.\d+)?", source))
    return sorted({n for n in re.findall(r"\d+(?:\.\d+)?", generated) if n not in src})


# --------------------------------------------------------------------------- other complaints
# How patients (and the model's English "other_findings") often name a problem, mapped to the Ayu
# complaint whose protocol covers it. Names that already match a complaint need no entry. v3.1 has
# no Fever or Headache protocol, so those stay findings.
COMPLAINT_ALIASES = {
    "backache": "Back pain", "back ache": "Back pain", "lower back pain": "Back pain", "low back pain": "Back pain",
    "stomach pain": "Abdominal pain", "stomach ache": "Abdominal pain", "stomachache": "Abdominal pain",
    "belly pain": "Abdominal pain", "tummy pain": "Abdominal pain",
    "breathlessness": "Difficulty breathing", "shortness of breath": "Difficulty breathing",
    "short of breath": "Difficulty breathing", "sore throat": "Throat pain", "earache": "Ear pain",
    "ear ache": "Ear pain", "tooth ache": "Toothache", "rash": "Skin rash", "itching": "Itching of skin",
    "itchy skin": "Itching of skin", "giddiness": "Dizziness", "dizzy": "Dizziness", "tired": "Tiredness",
    "swollen legs": "Leg swelling", "swelling of legs": "Leg swelling", "swelling of feet": "Leg swelling",
    "swollen feet": "Leg swelling", "vomit": "Vomiting", "joint pains": "Joint pain", "body pain": "Muscle pain",
    "body ache": "Muscle pain", "palpitation": "Palpitations", "blocked nose": "Nasal congestion",
    "stuffy nose": "Nasal congestion", "burning urination": "Painful urination",
    "pain when urinating": "Painful urination", "knee ache": "Knee pain", "neck ache": "Neck pain",
}


def match_complaints(texts, protocols):
    """Ayu complaints named in free-text findings, in the order first mentioned. A finding that names a
    complaint ('Knee pain', 'pain in left knee pain') or a known alias ('backache') maps to it; anything
    else (fever, headache, difficulty sleeping) maps to nothing."""
    names = {n.lower(): n for n in protocols if n not in NOT_COMPLAINTS}
    out = []
    for t in texts or []:
        k = re.sub(r"\s+", " ", match_text(t))
        hit = names.get(k) or names.get(COMPLAINT_ALIASES.get(k, "").lower())
        if not hit:
            inside = [n for low, n in names.items() if re.search(rf"\b{re.escape(low)}\b", k)]
            inside += [COMPLAINT_ALIASES[a] for a in COMPLAINT_ALIASES if re.search(rf"\b{re.escape(a)}\b", k)
                       and COMPLAINT_ALIASES[a] in protocols]
            hit = max(inside, key=len) if inside else None
        if hit and hit not in out:
            out.append(hit)
    return out


# --------------------------------------------------------------------------- enumeration
def iter_turns(protocol_name, root, patient=None, max_depth=6):
    """Every turn a protocol can produce, whatever the answers. patient=None applies no gender/age filter."""
    def walk_question(qnode, depth):
        t = question_turn(qnode, protocol_name, patient, depth)
        if t is None or depth > max_depth:
            return
        yield t
        yield from walk_options(t, depth)

    def walk_options(t, depth):
        for o in t.options:
            if o.synthetic or o.node is None:
                continue
            for kind, node, plabel, pmiss, d in followups(copy.copy(t), [o.num], patient):
                if kind == "question":
                    yield from walk_question(node, d)
                elif kind == "value":
                    yield value_turn(node, plabel, pmiss or frozenset(), protocol_name, d)
                else:
                    st = subquestion_turn(node, protocol_name, patient, d)
                    yield st
                    yield from walk_options(st, d)

    for q in sort_by_index(visible_children(root, patient)):
        yield from walk_question(q, 1)


# --------------------------------------------------------------------------- audit
def audit_protocols(repo_dir, version=PROTOCOL_VERSION):
    """
    Re-implements the pilot's protocol checks (same definitions) so the counts can be compared
    with source_audit/ayu_v3.1_json_audit.json, plus the repairs and overrides this engine applies.
    """
    counts, examples = collections.Counter(), collections.defaultdict(list)

    def note(kind, detail):
        counts[kind] += 1
        if len(examples[kind]) < 3:
            examples[kind].append(detail)

    def walk(node, path, fname, ids):
        nid = node.get("id")
        if nid in ids:
            note("duplicate_id", f"{fname}: {nid}")
        ids.add(nid)
        for k in ("text", "display", "display-hi", "display-mr"):
            v = node.get(k)
            if isinstance(v, str) and v != v.strip():
                note("untrimmed_whitespace", f"{path} {k}")
        if "index" in node or node.get("isRequired") is not None:
            if not node.get("display"):
                note("question_missing_english_display", path)
            for lg in ("display-hi", "display-mr"):
                if not (node.get(lg) or "").strip():
                    note(f"question_missing_{lg}", path)
            if "isRequired" in node and not isinstance(node["isRequired"], bool):
                note("non_boolean_isRequired", f"{path} = {node['isRequired']!r}")
        if node.get("havingNestedQuestion") and not node.get("options"):
            note("havingNestedQuestion_without_options", path)
        t = clean(node.get("text"))
        if t in LABEL_FIXES:
            note("engine_repair: English label replaced", f"{path}: {t!r} -> {LABEL_FIXES[t]!r}")
        if not node.get("input-type") and input_type_of(node) == "text":
            note("engine_repair: 'Describe' leaf treated as text input", path)
        for lg in ("display-hi", "display-mr"):
            v = node.get(lg)
            if clean(v) and not has_local(v):
                note("engine_repair: non-Devanagari translation treated as missing", f"{path} {lg}={v!r}")
        if str(node.get("exclude-from-multi-choice", "")).lower() == "true" and t.lower() == "other":
            note("engine_repair: 'Other' treated as non-exclusive", path)
        for i, c in enumerate(node.get("options", []) or []):
            walk(c, f"{path}/{i}:{c.get('text', '?')}", fname, ids)

    files = sorted(find_protocol_dir(repo_dir, version).rglob("*.json"))
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        walk(data, data.get("text", f.stem), f.stem, set())
    return {"files": len(files), "counts": dict(counts), "examples": dict(examples)}
