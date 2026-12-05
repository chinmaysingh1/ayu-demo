"""
ayu_datagen.py  (v2.1: adds Spanish)

Synthetic TRAINING data for the speech -> protocol-answer task: for every question an Ayu
protocol can ask, short patient answers in English, Hindi, Marathi and Spanish, spoken by TTS
with noise, paired with the JSON the model should output.

Spanish (v2.1) uses the question text in ayu_protocol_es.json and Mexican Spanish voices. Each
(question, language) pair has its own random stream, so the English, Hindi and Marathi rows are
identical to v2; generate(..., langs=V2_LANGS) reproduces the v2 dataset exactly.

Design rules taken from the evaluation pilot (intelehealth_synthetic_intake_pilot_v1):
  * Partitions are assigned per question signature BEFORE any answer is written, by hash,
    and every language of a signature inherits it (translations are not independent).
  * Statuses match the pilot's knowledge statuses: answered / unknown / declined (+ unclear).
  * Hedged and corrected answers keep the hedge or the correction.
  * Nothing from the pilot's dialogue is used. An 8-word overlap check against the pilot's
    transcripts (same rule the pilot used against the teaching cases) removes any row that
    matches, and the check result is written to the training manifest.

The phrase banks are a starting point. Native Marathi, Hindi and Spanish speakers should review
and extend them before the data is used for anything beyond a pilot.
"""
from __future__ import annotations

import asyncio
import collections
import dataclasses
import hashlib
import json
import pathlib
import random
import re
import unicodedata
import zipfile

import ayu_engine as ae

GENERATOR_VERSION = "2.1.0"
TRAIN_LANGS = ("en", "hi", "mr", "es")
V2_LANGS = ("en", "hi", "mr")           # the v2 dataset (adapter lora_ayu_intake_v2) had no Spanish
VOICES = {
    "en": ["en-IN-NeerjaNeural", "en-IN-PrabhatNeural"],
    "hi": ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural"],
    "mr": ["mr-IN-AarohiNeural", "mr-IN-ManoharNeural"],
    "es": ["es-MX-DaliaNeural", "es-MX-JorgeNeural"],
}
SAMPLE_RATE = 16000
MAX_SECONDS = 30          # Gemma 4 audio input limit

DEFAULT_CONFIG = {
    "n_per_signature": 3,            # answers per question signature per language (train/val/test)
    "core_min_sections": 3,          # signatures shared by >= this many protocols always train
    "val_frac": 0.05,                # of non-core signatures
    "test_frac": 0.08,               # of non-core signatures ("unseen question" test)
    "test_seen_frac": 0.20,          # of train signatures get one extra, differently worded answer
    "p_unknown": 0.05, "p_declined": 0.02, "p_declined_sensitive": 0.08, "p_unclear": 0.04,
    "p_correction": 0.06, "p_finding": 0.12, "p_hedge": 0.25, "p_range": 0.15,
    "seed": 13,
    # v2.1: more unprompted findings that name other Ayu complaints, sometimes two in one answer, so the
    # model learns to report them (the app offers to add those complaints' protocols to the visit)
    "findings": "v2.1", "p_second_finding": 0.3,
}
V2_CONFIG = {**DEFAULT_CONFIG, "findings": "v2"}   # with langs=V2_LANGS, reproduces the v2 dataset exactly
SENSITIVE_RE = re.compile(r"alcohol|tobacco|smok|drink|pregnan|contracep|birth control|sexual|abortion|"
                          r"miscarr|hiv|menstru|period|obstetric|gravida", re.I)

# --------------------------------------------------------------------------- phrase banks
TEMPLATES = {
    "en": ["{x}.", "{x}, I think.", "I'd say {x}.", "{x}, doctor."],
    "hi": ["{x}।", "जी, {x}।", "मुझे लगता है, {x}।", "{x}, डॉक्टर साहब।"],
    "mr": ["{x}.", "{x}, डॉक्टर.", "मला वाटतं, {x}.", "{x}, असं वाटतं."],
    "es": ["{x}.", "{x}, creo.", "yo diría que {x}.", "{x}, doctor."],   # capitalised after any filler
}
FILLERS = {"en": ["", "", "", "Umm, ", "Well, "], "hi": ["", "", "", "देखिए, ", "हम्म, "],
           "mr": ["", "", "", "अं, ", "बघा, "], "es": ["", "", "", "Eh, ", "Pues, "]}
CONJ = {"en": " and ", "hi": " और ", "mr": " आणि ", "es": " y "}
# Worded so they do not coincide with any pilot dialogue turn (overlap_check verifies this).
NOTHING = {"en": ["None of those, no.", "No, I don't have any of these."],
           "hi": ["इनमें से कोई नहीं है।", "नहीं, इनमें से कुछ भी नहीं है।"],
           "mr": ["यापैकी काहीच नाही.", "नाही, यातलं काहीच नाही."],
           "es": ["nada de eso, no.", "no, no tengo nada de esto."]}
CORRECTION = {"en": ["{a}. No, sorry, {b}.", "{a}... actually, {b}."],
              "hi": ["{a}। नहीं, माफ़ कीजिए, {b}।", "{a}... असल में, {b}।"],
              "mr": ["{a}. नाही, चुकलं, {b}.", "{a}... खरं तर, {b}."],
              "es": ["{a}. No, perdón, {b}.", "{a}... bueno, en realidad {b}."]}
UNKNOWN = {"en": ["I don't know.", "I don't remember.", "I'm not sure, I don't know."],
           "hi": ["पता नहीं।", "याद नहीं है।", "मालूम नहीं।"],
           "mr": ["माहीत नाही.", "आठवत नाही.", "नक्की माहीत नाही."],
           "es": ["No lo sé.", "No me acuerdo.", "No estoy seguro, no sabría decirle."]}
DECLINED = {"en": ["I don't want to answer that.", "I'd rather not say."],
            "hi": ["मुझे इसका जवाब नहीं देना।", "इस बारे में कुछ नहीं बताना है।"],
            "mr": ["मला याचं उत्तर द्यायचं नाही.", "याबद्दल काही सांगायचं नाही."],
            "es": ["No quiero contestar eso.", "Prefiero no decirlo."]}
UNCLEAR = {"en": ["What?", "Can you say that again?", "My son brought me here."],
           "hi": ["क्या?", "फिर से बोलिए?", "मेरा बेटा मुझे यहाँ लाया है।"],
           "mr": ["काय?", "परत सांगा?", "माझा मुलगा मला इथे घेऊन आला."],
           "es": ["¿Cómo?", "¿Me lo repite, por favor?", "Mi hijo fue el que me trajo."]}

# (canonical English value, English speech, Hindi speech, Marathi speech)
MED_BANK: list[tuple[str, ...]] = [
    ("Paracetamol", "I took paracetamol", "पैरासिटामोल की गोली ली", "पॅरासिटामॉलची गोळी घेतली"),
    ("Pain-relief gel", "I applied a pain gel", "दर्द वाली जेल लगाई", "दुखण्यावर जेल लावलं"),
    ("Ayurvedic oil massage", "massage with ayurvedic oil", "आयुर्वेदिक तेल से मालिश की", "आयुर्वेदिक तेलाने मालिश केली"),
    ("Diclofenac tablets", "diclofenac tablets", "डाइक्लोफेनाक की गोली", "डायक्लोफेनॅकच्या गोळ्या"),
    ("Calcium tablets", "calcium tablets", "कैल्शियम की गोलियाँ", "कॅल्शियमच्या गोळ्या"),
    ("Injection from local doctor", "the village doctor gave an injection",
     "गाँव के डॉक्टर ने इंजेक्शन दिया", "गावातल्या डॉक्टरांनी इंजेक्शन दिलं"),
    ("Metformin", "metformin for sugar", "शुगर के लिए मेटफॉर्मिन", "शुगरसाठी मेटफॉर्मिन"),
    ("Amlodipine", "amlodipine for BP", "बीपी के लिए एम्लोडिपिन", "बीपीसाठी अॅम्लोडिपिन"),
    ("Turmeric paste at home", "I put turmeric paste at home", "घर पर हल्दी का लेप लगाया", "घरी हळदीचा लेप लावला"),
    # The model must not invent a name the patient did not say:
    ("Tablet from chemist, name not known", "some tablet from the chemist, I don't remember the name",
     "केमिस्ट से कोई गोली ली थी, नाम याद नहीं", "केमिस्टकडून कुठली तरी गोळी घेतली, नाव आठवत नाही"),
    ("Syrup, name not known", "a syrup, I don't know which one",
     "कोई सिरप लिया, कौन सा पता नहीं", "कुठलं तरी सिरप घेतलं, कोणतं ते माहीत नाही"),
]
DISEASE_BANK: list[tuple[str, ...]] = [
    ("Thyroid problem", "thyroid problem", "थायराइड की समस्या", "थायरॉईडचा त्रास"),
    ("Kidney stones", "kidney stones", "पथरी", "मुतखडा"),
    ("Cataract", "cataract", "मोतियाबिंद", "मोतीबिंदू"),
    ("Hernia", "hernia", "हर्निया", "हर्निया"),
]
# Free-text descriptions. Generic ones fit any complaint; the MSK ones are only used in MSK sections.
DESC_BANK: list[tuple[str, ...]] = [
    ("Worse in cold weather", "it gets worse when it is cold", "ठंड में ज़्यादा होता है", "थंडीत जास्त होतं"),
    ("Cannot sleep properly because of it", "I cannot sleep properly because of it",
     "इसकी वजह से ठीक से नींद नहीं आती", "यामुळे नीट झोप लागत नाही"),
    ("Worse in the evening", "it is worse in the evening", "शाम को ज़्यादा होता है", "संध्याकाळी जास्त होतं"),
    ("Hard to do housework", "I can't do my housework properly", "घर का काम ठीक से नहीं हो पाता",
     "घरची कामं नीट होत नाहीत"),
]
DESC_BANK_MSK: list[tuple[str, ...]] = [
    ("Started after work in the field", "it started after working in the field",
     "खेत में काम करने के बाद शुरू हुआ", "शेतात काम केल्यानंतर सुरू झालं"),
    ("Cracking sound in the joint", "the joint makes a cracking sound",
     "जोड़ से कट-कट की आवाज़ आती है", "सांध्यातून कटकट आवाज येतो"),
    ("Fell from a two-wheeler", "I fell from the bike", "बाइक से गिर गया था", "गाडीवरून पडलो होतो"),
]
# What patients say when they pick "Other" but cannot describe it. The model must not invent detail.
OTHER_BANK: list[tuple[str, ...]] = [
    ("Something else, not clearly described", "something else, I can't say exactly",
     "कुछ और है, ठीक से बता नहीं सकते", "दुसरं काहीतरी आहे, नीट सांगता येत नाही"),
    ("Something else, not clearly described", "something different, hard to explain",
     "कुछ अलग है, समझा नहीं सकते", "काहीतरी वेगळं आहे, सांगता येत नाही"),
]
FINDINGS: list[tuple[str, ...]] = [
    ("Fever", "I also have fever.", "बुखार भी है।", "ताप पण येतोय."),
    ("Swelling", "There is also swelling.", "सूजन भी है।", "सूज पण आहे."),
    ("Difficulty sleeping", "I can't sleep at night.", "रात को नींद नहीं आती।", "रात्री झोप लागत नाही."),
    ("Weakness", "I feel weak.", "कमज़ोरी लगती है।", "अशक्तपणा वाटतो."),
    ("Morning stiffness", "It is stiff in the morning.", "सुबह जकड़न रहती है।", "सकाळी सांधे आखडतात."),
    ("Back pain", "My back also hurts.", "कमर में भी दर्द है।", "कंबर पण दुखते."),
    ("Headache", "I also get headaches.", "सिर में भी दर्द रहता है।", "डोकं पण दुखतं."),
]
# Spanish wording for every bank row above, keyed by the row's English speech (column 1). It is
# appended as column 4 below, so the rows read (canonical, English, Hindi, Marathi, Spanish).
_ES_SPEECH = {
    "I took paracetamol": "tomé paracetamol",
    "I applied a pain gel": "me puse un gel para el dolor",
    "massage with ayurvedic oil": "masaje con aceite ayurvédico",
    "diclofenac tablets": "pastillas de diclofenaco",
    "calcium tablets": "pastillas de calcio",
    "the village doctor gave an injection": "el doctor del pueblo me puso una inyección",
    "metformin for sugar": "metformina para el azúcar",
    "amlodipine for BP": "amlodipino para la presión",
    "I put turmeric paste at home": "me puse pasta de cúrcuma en casa",
    "some tablet from the chemist, I don't remember the name": "una pastilla de la farmacia, no me acuerdo del nombre",
    "a syrup, I don't know which one": "un jarabe, no sé cuál",
    "thyroid problem": "problema de tiroides",
    "kidney stones": "piedras en el riñón",
    "cataract": "cataratas",
    "hernia": "hernia",
    "it gets worse when it is cold": "se pone peor cuando hace frío",
    "I cannot sleep properly because of it": "por eso no puedo dormir bien",
    "it is worse in the evening": "en la tarde se pone peor",
    "I can't do my housework properly": "no puedo hacer bien el quehacer de la casa",
    "it started after working in the field": "empezó después de trabajar en el campo",
    "the joint makes a cracking sound": "la articulación me truena",
    "I fell from the bike": "me caí de la moto",
    "something else, I can't say exactly": "otra cosa, no sabría decir exactamente",
    "something different, hard to explain": "algo distinto, es difícil de explicar",
    "I also have fever.": "También tengo fiebre.",
    "There is also swelling.": "También está hinchado.",
    "I can't sleep at night.": "En la noche no puedo dormir.",
    "I feel weak.": "Me siento débil.",
    "It is stiff in the morning.": "En la mañana amanece tieso.",
    "My back also hurts.": "También me duele la espalda.",
    "I also get headaches.": "También me dan dolores de cabeza.",
}
for _bank in (MED_BANK, DISEASE_BANK, DESC_BANK, DESC_BANK_MSK, OTHER_BANK, FINDINGS):
    _bank[:] = [row + (_ES_SPEECH[row[1]],) for row in _bank]
LANG_COL = {"en": 1, "hi": 2, "mr": 3, "es": 4}
# v2.1 findings: each canonical name is an Ayu complaint, so the server can offer its protocol.
# (canonical, English, Hindi, Marathi, Spanish). Native speakers should review these too.
FINDINGS_EXTRA = [
    ("Knee pain", "My knee hurts too.", "घुटने में भी दर्द है।", "गुडघा पण दुखतो.", "También me duele la rodilla."),
    ("Cough", "I also have a cough.", "खांसी भी है।", "खोकला पण आहे.", "También tengo tos."),
    ("Abdominal pain", "My stomach hurts too.", "पेट में भी दर्द है।", "पोट पण दुखतं.", "También me duele el estómago."),
    ("Dizziness", "I also feel dizzy.", "चक्कर भी आते हैं।", "चक्कर पण येतात.", "También me mareo."),
    ("Vomiting", "I have been vomiting too.", "उल्टी भी हो रही है।", "उलट्या पण होतायत.", "También he estado vomitando."),
    ("Leg swelling", "My legs are swollen too.", "पैरों में सूजन भी है।", "पायांना सूज पण आहे.", "También se me hinchan las piernas."),
    ("Neck pain", "My neck hurts too.", "गर्दन में भी दर्द है।", "मान पण दुखते.", "También me duele el cuello."),
    ("Difficulty breathing", "I also get short of breath.", "सांस भी फूलती है।", "दम पण लागतो.", "También me falta el aire."),
    ("Joint pain", "My other joints hurt too.", "दूसरे जोड़ों में भी दर्द है।", "बाकीचे सांधे पण दुखतात.", "También me duelen otras articulaciones."),
    ("Itching of skin", "My skin itches too.", "त्वचा में खुजली भी है।", "अंगाला खाज पण येते.", "También me pica la piel."),
]
FINDINGS_V21 = FINDINGS + FINDINGS_EXTRA

UNITS = {  # canonical unit -> (en singular, hi singular, hi plural, mr singular, mr plural)
    "hours": ("hour", "घंटे", "घंटों", "तासापासून", "तासांपासून"),
    "days": ("day", "दिन", "दिनों", "दिवसापासून", "दिवसांपासून"),
    "weeks": ("week", "हफ़्ते", "हफ़्तों", "आठवड्यापासून", "आठवड्यांपासून"),
    "months": ("month", "महीने", "महीनों", "महिन्यापासून", "महिन्यांपासून"),
    "years": ("year", "साल", "साल", "वर्षापासून", "वर्षांपासून"),
}
ES_UNITS = {"hours": ("hora", "horas"), "days": ("día", "días"), "weeks": ("semana", "semanas"),
            "months": ("mes", "meses"), "years": ("año", "años")}
RANGES = {"hours": (2, 12), "days": (1, 10), "weeks": (1, 8), "months": (1, 11), "years": (1, 15)}
MONTHS = {
    "en": "January February March April May June July August September October November December".split(),
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
    "mr": "जानेवारी फेब्रुवारी मार्च एप्रिल मे जून जुलै ऑगस्ट सप्टेंबर ऑक्टोबर नोव्हेंबर डिसेंबर".split(),
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(),
}


# --------------------------------------------------------------------------- phrases
def spoken_label(label, lang, rng):
    """Protocol labels read like forms ('Mild pain (1 to less than 3)'). Make them speakable."""
    main = re.sub(r"\s*\(.*?\)", "", label).strip()
    paren = re.findall(r"\((.*?)\)", label)
    if paren and re.search(r"[^\W\d_]", paren[0]) and not re.search(r"\d", paren[0]) and rng.random() < 0.4:
        main = paren[0].strip()
    main = main.replace("&", {"en": "and", "es": "y"}.get(lang, "/")).replace("/", " ")
    main = re.sub(r"\s+", " ", main).strip(" ,.-")
    if lang not in ("en", "es"):
        return main
    return " ".join(w if (len(w) > 1 and w.isupper()) else w.lower() for w in main.split())


def _dur_words(lang, unit, n):
    if lang == "es":
        return ES_UNITS[unit][0 if n == 1 else 1]
    en_s, hi_s, hi_p, mr_s, mr_p = UNITS[unit]
    return {"en": en_s if n == 1 else en_s + "s", "hi": hi_s if n == 1 else hi_p, "mr": mr_s if n == 1 else mr_p}[lang]


def duration_phrase(lang, rng, cfg):
    """(spoken, canonical). Exact, hedged ('about') and range forms; canonical keeps the hedge."""
    unit = rng.choice(list(UNITS))
    lo, hi = RANGES[unit]
    n = rng.randint(lo, hi)
    x = rng.random()
    if x < cfg["p_range"] and n < hi:
        m = n + 1
        u = _dur_words(lang, unit, 2)
        if lang == "es":      # its own branch, so the other languages draw exactly as in v2
            spoken = rng.choice([f"{n} o {m} {u}", f"de {n} a {m} {u}"])
        else:
            spoken = {"en": rng.choice([f"{n} or {m} {u}", f"{n} to {m} {u}"]),
                      "hi": f"{n} या {m} {u} से", "mr": f"{n} किंवा {m} {u}"}[lang]
        return spoken, ae.normalize_duration(f"{n}-{m} {unit}")
    u = _dur_words(lang, unit, n)
    if x < cfg["p_range"] + cfg["p_hedge"]:
        if lang == "es":
            spoken = rng.choice([f"unos {n} {u}", f"como {n} {u}", f"más o menos {n} {u}"])
        else:
            spoken = {"en": rng.choice([f"about {n} {u}", f"around {n} {u}", f"maybe {n} {u}"]),
                      "hi": rng.choice([f"लगभग {n} {u} से", f"करीब {n} {u} से"]),
                      "mr": rng.choice([f"साधारण {n} {u}", f"जवळपास {n} {u}"])}[lang]
        return spoken, ae.normalize_duration(f"about {n} {unit}")
    if lang == "es":
        spoken = rng.choice([f"desde hace {n} {u}", f"hace {n} {u}", f"{n} {u}"])
    else:
        spoken = {"en": rng.choice([f"for {n} {u}", f"since {n} {u}", f"{n} {u}"]),
                  "hi": rng.choice([f"{n} {u} से", f"पिछले {n} {u} से"]),
                  "mr": rng.choice([f"{n} {u}", f"गेल्या {n} {u}"])}[lang]
    return spoken, ae.normalize_duration(f"{n} {unit}")


def number_phrase(lang, rng, cfg):
    n = rng.randint(1, 10)
    if rng.random() < cfg["p_hedge"]:
        return {"en": f"about {n}", "hi": f"लगभग {n}", "mr": f"साधारण {n}", "es": f"unos {n}"}[lang], f"about {n}"
    return {"en": f"{n}", "hi": f"{n}", "mr": f"{n}", "es": f"{n}"}[lang], str(n)


def date_phrase(lang, rng):
    m, y = rng.randrange(12), rng.randint(2015, 2025)
    spoken = {"en": f"in {MONTHS['en'][m]} {y}", "hi": f"{MONTHS['hi'][m]} {y} में",
              "mr": f"{MONTHS['mr'][m]} {y} मध्ये", "es": f"en {MONTHS['es'][m]} de {y}"}[lang]
    return spoken, f"{MONTHS['en'][m]} {y}"


def text_phrase(turn, opt_label, lang, rng):
    """Free-text value chosen to fit the question: medicines, diseases, 'Other', or a description."""
    ctx = f"{turn.key} {turn.prompt['en']} {opt_label}".lower()
    if re.search(r"medic|drug|treatment|medicine|remed", ctx):
        bank = MED_BANK
    elif re.search(r"disease|cancer|surgery|reason|tumou?r", ctx):
        bank = DISEASE_BANK
    elif opt_label.strip().lower() == "other":
        bank = OTHER_BANK
    else:
        bank = DESC_BANK + (DESC_BANK_MSK if turn.section in ae.MSK_COMPLAINTS else [])
    row = rng.choice(bank)
    return row[LANG_COL[lang]], row[0]


def value_phrase(input_type, turn, opt_label, lang, rng, cfg):
    if input_type == "duration":
        return duration_phrase(lang, rng, cfg)
    if input_type == "date":
        return date_phrase(lang, rng)
    if input_type == "number":
        return number_phrase(lang, rng, cfg)
    return text_phrase(turn, opt_label, lang, rng)


def pick_finding(turn, lang, rng, bank=FINDINGS, exclude=()):
    """An unprompted symptom that is NOT one of this question's options and NOT the complaint itself."""
    taken = [o.label["en"].lower() for o in turn.options] + [turn.section.lower()] + [e.lower() for e in exclude]

    def contains(a, b):
        return bool(re.search(rf"\b{re.escape(b)}\b", a))
    ok = [f for f in bank if not any(contains(t, f[0].lower()) or contains(f[0].lower(), t)
                                         for t in taken if t)]
    return rng.choice(ok) if ok else None


# --------------------------------------------------------------------------- one example
def _half_english(label, lang):
    """A Hindi / Marathi protocol label that is partly English ('less than 5 मिनट', in Constipation)
    would put English words in a Hindi voice's mouth. Acronyms such as BP or IUCD are fine, and so is
    English inside a parenthesis with digits ('(1 से less than 3)'), which spoken_label never reads."""
    return lang in ae.DEVANAGARI_LANGS and bool(re.search(r"[a-z]{2,}", re.sub(r"\(.*?\)", "", label)))


def allowed_options(turn, lang):
    """Options whose label can be spoken in this language (no English fallback read by a Marathi voice)."""
    return [o for o in turn.options if o.synthetic or lang == "en"
            or (lang not in o.missing and not _half_english(o.label[lang], lang))]


def make_example(turn, lang, rng, i=0, perm=None, cfg=None):
    """Returns (utterance, target) or None when this turn cannot be voiced in this language."""
    cfg = {**DEFAULT_CONFIG, **(cfg or {})}
    allowed = turn.options if turn.mode == "value" else allowed_options(turn, lang)
    answerable = [o for o in allowed if not o.dont_know]
    dont_know = [o for o in allowed if o.dont_know]
    if turn.mode == "value" and not allowed:
        return None
    if turn.mode != "value" and not answerable:
        return None
    filler = rng.choice(FILLERS[lang])
    sensitive = bool(SENSITIVE_RE.search(f"{turn.section} {turn.key} {turn.prompt['en']}"))
    p_dec = cfg["p_declined_sensitive"] if sensitive else cfg["p_declined"]
    x = rng.random()

    if x < cfg["p_unknown"]:
        sel = [dont_know[0].num] if dont_know else []
        return rng.choice(UNKNOWN[lang]), dict(status="unknown", selected=sel, values={}, other_findings=[])
    if x < cfg["p_unknown"] + p_dec:
        return rng.choice(DECLINED[lang]), dict(status="declined", selected=[], values={}, other_findings=[])
    if x < cfg["p_unknown"] + p_dec + cfg["p_unclear"]:
        return rng.choice(UNCLEAR[lang]), dict(status="unclear", selected=[], values={}, other_findings=[])

    # ---- answered
    nums = [o.num for o in answerable]
    perm = [n for n in (perm or nums) if n in nums] or nums
    if turn.mode == "value":
        selected = [1]
    elif turn.mode == "single":
        selected = [perm[i % len(perm)]]
    else:
        ex = [n for n in nums if turn.options[n - 1].exclusive]
        nonex = [n for n in nums if not turn.options[n - 1].exclusive]
        if ex and (rng.random() < 0.2 or not nonex):
            selected = [rng.choice(ex)]
        else:
            k = min(len(nonex), rng.choices([1, 2, 3], weights=[0.6, 0.3, 0.1])[0])
            first = perm[i % len(perm)] if perm[i % len(perm)] in nonex else rng.choice(nonex)
            rest = rng.sample([n for n in nonex if n != first], k=k - 1)
            selected = sorted([first] + rest)

    values, parts = {}, []
    for s in selected:
        opt = turn.options[s - 1]
        is_none = opt.synthetic or re.match(r"^(none|no|nothing)\b", opt.label["en"], re.I)
        if is_none and not opt.input_type and turn.mode == "multi" and rng.random() < 0.5:
            parts.append(None)
            continue
        if opt.input_type:
            v_spoken, v_canon = value_phrase(opt.input_type, turn, opt.label["en"], lang, rng, cfg)
            values[s] = v_canon
            lab = spoken_label(opt.label[lang], lang, rng)
            parts.append(v_spoken if turn.mode == "value" else f"{lab}, {v_spoken}")
        else:
            parts.append(spoken_label(opt.label[lang], lang, rng))

    corrected = False
    if rng.random() < cfg["p_correction"] and len(selected) == 1 and parts[0] is not None:
        opt = turn.options[selected[0] - 1]
        if turn.mode == "value" and opt.input_type == "duration":
            wrong, _ = duration_phrase(lang, rng, cfg)
            if wrong != parts[0]:
                utt = rng.choice(CORRECTION[lang]).format(a=wrong, b=parts[0])
                corrected = True
        elif turn.mode == "single" and not opt.input_type:
            others = [n for n in nums if n != selected[0] and not turn.options[n - 1].input_type]
            if others:
                wrong = spoken_label(turn.options[rng.choice(others) - 1].label[lang], lang, rng)
                if wrong != parts[0]:
                    utt = rng.choice(CORRECTION[lang]).format(a=wrong, b=parts[0])
                    corrected = True
    if not corrected:
        if parts == [None]:
            utt = filler + rng.choice(NOTHING[lang])
        else:
            utt = filler + rng.choice(TEMPLATES[lang]).format(x=CONJ[lang].join(p for p in parts if p))

    if lang in ("en", "es"):
        utt = utt[:1].upper() + utt[1:]
    findings = []
    if rng.random() < cfg["p_finding"]:
        v2 = cfg.get("findings") == "v2"
        bank = FINDINGS if v2 else FINDINGS_V21
        f = pick_finding(turn, lang, rng, bank)
        if f:
            findings = [f[0]]
            utt = f"{utt} {f[LANG_COL[lang]]}"
            if not v2 and rng.random() < cfg["p_second_finding"]:     # in the order the patient says them
                g = pick_finding(turn, lang, rng, bank, exclude=[f[0]])
                if g:
                    findings.append(g[0])
                    utt = f"{utt} {g[LANG_COL[lang]]}"
    return utt, dict(status="answered", selected=selected, values=values, other_findings=findings)


# --------------------------------------------------------------------------- signatures and splits
def signature_id(turn):
    return hashlib.sha256(turn.signature().encode("utf-8")).hexdigest()[:12]


def _unit_hash(*parts):
    return int(hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:8], 16) / 2 ** 32


def collect_signatures(protocols, sections, holdout_sections=()):
    """{signature_id: {'turn': Turn, 'sections': [...], 'keys': [...]}} over training + held-out protocols."""
    groups = collections.OrderedDict()
    for name in list(sections) + [h for h in holdout_sections if h not in sections]:
        for t in ae.iter_turns(name, protocols[name]):
            g = groups.setdefault(signature_id(t), {"turn": t, "sections": [], "keys": []})
            if name not in g["sections"]:
                g["sections"].append(name)
            if t.key not in g["keys"]:
                g["keys"].append(t.key)
    return groups


def assign_partitions(groups, holdout_sections, cfg=None):
    """
    Decided per signature before any answer is generated:
      test_unseen : the question exists only in held-out protocols (never trained on)
      train       : 'core' questions shared by many protocols (Since, Onset, Severity ...) always train
      test / val  : a hashed share of the remaining questions (unseen-question tests)
    """
    cfg = {**DEFAULT_CONFIG, **(cfg or {})}
    out = {}
    for sid, g in groups.items():
        if all(s in holdout_sections for s in g["sections"]):
            out[sid] = "test_unseen"
        elif sum(s not in holdout_sections for s in g["sections"]) >= cfg["core_min_sections"]:
            out[sid] = "train"
        else:
            u = _unit_hash("ayu-split-v2", sid)
            out[sid] = ("test" if u < cfg["test_frac"] else
                        "val" if u < cfg["test_frac"] + cfg["val_frac"] else "train")
    return out


def _row(sid, part, turn, lang, utt, tgt, i):
    uid = hashlib.sha256(f"{sid}|{lang}|{part}|{i}|{utt}".encode("utf-8")).hexdigest()[:16]
    return {
        "uid": uid, "signature_id": sid, "partition": part, "section": turn.section, "key": turn.key,
        "lang": lang, "mode": turn.mode, "n_options": len(turn.options), "turn": turn.to_dict(),
        "utterance": utt, "user_text": ae.build_user_text(turn, lang),
        "target": {"transcript": utt, **tgt},
        "target_json": ae.target_json(utt, tgt["status"], tgt["selected"], tgt["values"], tgt["other_findings"]),
        "generator_version": GENERATOR_VERSION, "protocol_commit": ae.PROTOCOL_COMMIT,
    }


def generate(protocols, sections, holdout_sections, langs=TRAIN_LANGS, cfg=None):
    """Returns (rows, groups, partitions). Deterministic for a given config and protocol commit."""
    cfg = {**DEFAULT_CONFIG, **(cfg or {})}
    groups = collect_signatures(protocols, sections, holdout_sections)
    parts = assign_partitions(groups, holdout_sections, cfg)
    rows = []
    for sid, g in groups.items():
        part = parts[sid]
        homes = g["sections"] if part == "test_unseen" else [s for s in g["sections"] if s not in holdout_sections]
        for lang in langs:
            rng = random.Random(f"{cfg['seed']}|{sid}|{lang}")
            perm = list(range(1, len(g["turn"].options) + 1))
            rng.shuffle(perm)
            seen_utts = set()
            for i in range(cfg["n_per_signature"]):
                turn = dataclasses.replace(g["turn"], section=rng.choice(homes))
                ex = make_example(turn, lang, rng, i, perm, cfg)
                if ex is None:
                    break
                seen_utts.add(ex[0])
                rows.append(_row(sid, part, turn, lang, ex[0], ex[1], i))
            if part == "train" and seen_utts and _unit_hash("ayu-test-seen-v2", sid) < cfg["test_seen_frac"]:
                for attempt in range(12):           # a new wording of a question the model trains on
                    turn = dataclasses.replace(g["turn"], section=rng.choice(homes))
                    ex = make_example(turn, lang, rng, cfg["n_per_signature"] + attempt, perm, cfg)
                    if ex and ex[0] not in seen_utts:
                        rows.append(_row(sid, "test_seen", turn, lang, ex[0], ex[1], 1000 + attempt))
                        break
    return rows, groups, parts


def split_rows(rows):
    out = {k: [] for k in ("train", "val", "test_seen", "test", "test_unseen")}
    for r in rows:
        out[r["partition"]].append(r)
    return out


# --------------------------------------------------------------------------- pilot overlap check
def _read_pilot(path, name):
    """Read one file from the pilot package, given the .zip or the unzipped folder."""
    path = pathlib.Path(path)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            member = next(m for m in z.namelist() if m.endswith("/" + name) or m == name)
            return z.read(member).decode("utf-8")
    return next(path.rglob(pathlib.Path(name).name)).read_text(encoding="utf-8")


def load_pilot_audit_counts(path):
    """issue_counts from the pilot's own protocol audit (source_audit/ayu_v3.1_json_audit.json)."""
    audit = json.loads(_read_pilot(path, "source_audit/ayu_v3.1_json_audit.json"))
    return audit["commit"], audit["issue_counts"]


def load_pilot_turns(path):
    """All dialogue turns from the pilot's model_inputs.jsonl, tagged with partition (zip or folder)."""
    def read(name):
        return _read_pilot(path, name)

    labels = {}
    for line in read("evaluator_labels.jsonl").splitlines():
        if line.strip():
            lab = json.loads(line)
            labels[lab["input_id"]] = lab["provenance"]["partition"]
    turns = []
    for line in read("model_inputs.jsonl").splitlines():
        if line.strip():
            r = json.loads(line)
            for t in r["turns"]:
                turns.append({"input_id": r["input_id"], "turn_id": t["turn_id"], "speaker": t["speaker"],
                              "language": r["language"], "partition": labels.get(r["input_id"]), "text": t["text"]})
    return turns


def _tokens(text):
    return ae.match_text(text).split()


def overlap_check(rows, pilot_turns, n=8, min_exact_tokens=4):
    """
    Flags generated utterances that share any n-word sequence with a pilot turn (n=8, the rule the
    pilot used), or that equal a pilot patient-side turn of at least `min_exact_tokens` words.
    Returns {'flagged': {uid: [reasons]}, 'checked_rows', 'pilot_turns'}.
    """
    grams, whole = {}, {}
    for t in pilot_turns:
        toks = _tokens(t["text"])
        for j in range(len(toks) - n + 1):
            grams.setdefault(" ".join(toks[j:j + n]), f"{t['partition']}:{t['input_id']}:{t['turn_id']}")
        if t["speaker"] != "chw" and len(toks) >= min_exact_tokens:
            whole.setdefault(" ".join(toks), f"{t['partition']}:{t['input_id']}:{t['turn_id']}")
    flagged = collections.defaultdict(list)
    for r in rows:
        toks = _tokens(r["utterance"])
        for j in range(len(toks) - n + 1):
            g = " ".join(toks[j:j + n])
            if g in grams:
                flagged[r["uid"]].append(f"{n}-gram '{g}' in {grams[g]}")
        joined = " ".join(toks)
        if joined in whole:
            flagged[r["uid"]].append(f"exact match with {whole[joined]}")
    return {"flagged": dict(flagged), "checked_rows": len(rows), "pilot_turns": len(pilot_turns)}


# --------------------------------------------------------------------------- validation
def _devanagari_share(text):
    """Share of letters that are Devanagari, ignoring all-caps acronyms (BP, IUCD). None if no letters."""
    text = re.sub(r"\b[A-Z]{2,}\b", " ", text)
    letters = [c for c in text if unicodedata.category(c)[0] == "L"]
    if not letters:
        return None
    return sum(0x0900 <= ord(c) <= 0x097F for c in letters) / len(letters)


def validate_rows(rows, groups, partitions, holdout_sections, langs=TRAIN_LANGS):
    """Blocking integrity checks. Returns a list of {'check','checked','failed','examples'}."""
    results = []

    def check(name, items, bad_fn):
        bad = [x for x in items if bad_fn(x)]
        results.append({"check": name, "checked": len(items), "failed": len(bad),
                        "examples": [str(b)[:160] for b in bad[:3]]})

    check("uid unique", list(collections.Counter(r["uid"] for r in rows).items()), lambda kv: kv[1] > 1)

    def target_bad(r):
        turn = ae.Turn.from_dict(r["turn"])
        prop, errs = ae.parse_model_output(r["target_json"], turn)
        if prop is None or errs:
            return True
        t = r["target"]
        return (prop["status"] != t["status"] or sorted(prop["selected"]) != sorted(t["selected"])
                or prop["transcript"] != r["utterance"])
    check("target JSON parses and passes the engine's validation", rows, target_bad)
    check("status-specific shape (no values unless answered)", rows,
          lambda r: r["target"]["status"] != "answered" and (r["target"]["values"] or r["target"]["other_findings"]))
    check("transcript equals the spoken utterance, non-empty, < 300 chars", rows,
          lambda r: not r["utterance"].strip() or len(r["utterance"]) >= 300 or r["target"]["transcript"] != r["utterance"])
    check("prompt is exactly what build_user_text produces", rows,
          lambda r: r["user_text"] != ae.build_user_text(ae.Turn.from_dict(r["turn"]), r["lang"]))
    check("English rows contain no Devanagari", [r for r in rows if r["lang"] == "en"],
          lambda r: (_devanagari_share(r["utterance"]) or 0) > 0)
    check("Hindi / Marathi rows are Devanagari apart from acronyms and digits",
          [r for r in rows if r["lang"] in ("hi", "mr")],
          lambda r: _devanagari_share(r["utterance"]) not in (None, 1.0))
    check("Hindi / Marathi prompts never show English text as the local question",
          [r for r in rows if r["lang"] in ("hi", "mr") and r["lang"] not in r["turn"]["prompt_missing"]],
          lambda r: _devanagari_share(r["turn"]["prompt"][r["lang"]]) == 0.0)
    check("no placeholder or corrupted label text spoken", rows,
          lambda r: re.search(r"\bEnte|\[Enter|Enter (number|text|additional)|%", r["utterance"]))
    check("unprompted finding is not one of the question's own options", rows,
          lambda r: any(f.lower() == o["label"]["en"].lower() for f in r["target"]["other_findings"]
                        for o in r["turn"]["options"]))
    by_sig = collections.defaultdict(set)
    for r in rows:
        by_sig[r["signature_id"]].add("train" if r["partition"] == "test_seen" else r["partition"])
    check("every signature sits in exactly one partition", list(by_sig.items()), lambda kv: len(kv[1]) != 1)
    check("row partition equals its signature's assigned partition", rows,
          lambda r: r["partition"] != partitions[r["signature_id"]] and not
          (r["partition"] == "test_seen" and partitions[r["signature_id"]] == "train"))
    check("test_unseen questions never occur in a training protocol",
          [r for r in rows if r["partition"] == "test_unseen"],
          lambda r: any(s not in holdout_sections for s in groups[r["signature_id"]]["sections"]))
    check("no training row comes from a held-out protocol",
          [r for r in rows if r["partition"] in ("train", "val", "test", "test_seen")],
          lambda r: r["section"] in holdout_sections)
    train_utts = {(r["signature_id"], r["lang"], r["utterance"]) for r in rows if r["partition"] == "train"}
    check("test_seen wording differs from every training row of the same question",
          [r for r in rows if r["partition"] == "test_seen"],
          lambda r: (r["signature_id"], r["lang"], r["utterance"]) in train_utts)
    if "es" in langs:     # added in v2.1, after the v2 checks so their order is unchanged
        check("Spanish rows contain no Devanagari", [r for r in rows if r["lang"] == "es"],
              lambda r: (_devanagari_share(r["utterance"]) or 0) > 0)
        check("Spanish prompts never show the English question as the Spanish one",
              [r for r in rows if r["lang"] == "es" and "es" not in r["turn"]["prompt_missing"]],
              lambda r: r["turn"]["prompt"]["es"] == r["turn"]["prompt"]["en"])
    return results


def validate_audio(rows, audio_dir, min_s=0.4, max_s=MAX_SECONDS):
    import numpy as np
    import soundfile as sf
    res = []
    for r in rows:
        p = pathlib.Path(audio_dir) / r.get("audio", f"{r['uid']}.wav")
        problem = None
        if not p.exists():
            problem = "missing"
        else:
            info = sf.info(str(p))
            if info.samplerate != SAMPLE_RATE or info.channels != 1:
                problem = f"format {info.samplerate} Hz x {info.channels}"
            elif not (min_s <= info.duration <= max_s):
                problem = f"duration {info.duration:.2f} s"
            else:
                y, _ = sf.read(str(p), dtype="float32")
                if float(np.sqrt(np.mean(y ** 2))) < 1e-3 or float(np.abs(y).max()) > 1.0:
                    problem = "silent or clipped"
        if problem:
            res.append((r["uid"], problem))
    return res


# --------------------------------------------------------------------------- audio
def pink_noise(n, rng):
    import numpy as np
    white = np.random.default_rng(rng.randint(0, 2 ** 31)).standard_normal(n)
    spec = np.fft.rfft(white)
    spec /= np.sqrt(np.maximum(np.arange(len(spec)), 1))
    x = np.fft.irfft(spec, n)
    return x / (np.abs(x).max() + 1e-9)


def augment(y, rng, noise_bank=None, sr=SAMPLE_RATE):
    """Random gain, leading/trailing silence, background noise at 5-30 dB SNR. Returns (audio, info)."""
    import numpy as np
    gain = rng.uniform(0.5, 1.0)
    y = y.astype("float32") * gain
    pad = lambda: np.zeros(int(sr * rng.uniform(0.1, 0.7)), dtype="float32")  # noqa: E731
    y = np.concatenate([pad(), y, pad()])
    real = bool(noise_bank) and rng.random() < 0.7
    if real:
        clip = rng.choice(noise_bank)
        start = rng.randint(0, max(0, len(clip) - len(y)))
        noise = np.resize(clip[start:start + len(y)], len(y))
    else:
        noise = pink_noise(len(y), rng)
    snr_db = rng.uniform(5, 30)
    p_sig = float(np.mean(y ** 2)) + 1e-9
    p_noise = float(np.mean(noise ** 2)) + 1e-9
    y = y + noise * np.sqrt(p_sig / (p_noise * 10 ** (snr_db / 10)))
    peak = float(np.abs(y).max())
    if peak > 0.99:
        y = y * (0.99 / peak)
    y = y[: sr * MAX_SECONDS]
    return y.astype("float32"), {"gain": round(gain, 3), "snr_db": round(snr_db, 1),
                                 "noise": "recorded" if real else "pink"}


def load_noise_bank(folder, sr=SAMPLE_RATE):
    """Optional: real background noise (clinic waiting room, fan, street) recorded at the sites."""
    import librosa
    folder = pathlib.Path(folder)
    if not folder.exists():
        return []
    return [librosa.load(str(f), sr=sr, mono=True)[0]
            for f in sorted(folder.glob("*")) if f.suffix.lower() in {".wav", ".mp3", ".m4a", ".ogg", ".flac"}]


async def speak(text, lang, wav_path, rng=None, noise_bank=None, add_noise=True, retries=3):
    """Text -> 16 kHz mono wav. Returns provenance dict (voice, rate, pitch, noise) or None on failure."""
    import edge_tts
    import librosa
    import soundfile as sf
    rng = rng or random.Random()
    wav = pathlib.Path(wav_path)
    voice = rng.choice(VOICES[lang])
    rate, pitch = f"{rng.randint(-20, 10):+d}%", f"{rng.randint(-8, 8):+d}Hz"
    mp3 = wav.with_suffix(".mp3")
    for attempt in range(retries):
        try:
            await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(str(mp3))
            break
        except Exception:  # network hiccups: back off and retry
            if attempt == retries - 1:
                return None
            await asyncio.sleep(2 * (attempt + 1))
    y, _ = librosa.load(str(mp3), sr=SAMPLE_RATE, mono=True)
    mp3.unlink(missing_ok=True)
    info = {"voice": voice, "rate": rate, "pitch": pitch}
    if add_noise:
        y, aug = augment(y, rng, noise_bank)
        info.update(aug)
    sf.write(str(wav), y[: SAMPLE_RATE * MAX_SECONDS], SAMPLE_RATE)
    return info


async def _tts_one(row, out_dir, sem, noise_bank, seed):
    wav = pathlib.Path(out_dir) / f"{row['uid']}.wav"
    side = wav.with_suffix(".json")          # provenance sidecar, so a resumed run keeps it
    row["audio"] = wav.name
    if wav.exists() and side.exists():
        row["tts"] = json.loads(side.read_text())
        return True
    rng = random.Random(f"{seed}|tts|{row['uid']}")   # same voice and noise for a row on every run
    async with sem:
        info = await speak(row["utterance"], row["lang"], wav, rng, noise_bank)
    if info is None:
        return False
    row["tts"] = info
    side.write_text(json.dumps(info))
    return True


async def synthesize(rows, out_dir, concurrency=8, seed=13, noise_bank=None):
    """Write one 16 kHz wav per row. Re-running resumes; returns the number of failures."""
    from tqdm.auto import tqdm
    pathlib.Path(out_dir).mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(concurrency)
    tasks = [_tts_one(r, out_dir, sem, noise_bank, seed) for r in rows]
    ok = [await c for c in tqdm(asyncio.as_completed(tasks), total=len(tasks))]
    return sum(not x for x in ok)


# --------------------------------------------------------------------------- files
def write_jsonl(rows, path):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
