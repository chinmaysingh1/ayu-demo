"""Figures for the v3 evaluation, written to evaluation/figures/. Needs the protocols in server/protocols
(bash scripts/fetch_protocols.sh server/protocols) and the screenshots in docs/screenshots/after."""
import json, math, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from PIL import Image
import pathlib
import sys
from matplotlib import font_manager
A = pathlib.Path(__file__).parent; ROOT = A.parent; OUT = A / "figures"; OUT.mkdir(exist_ok=True)
SHOTS = str(ROOT / "docs" / "screenshots" / "after")
FONT = "Arial" if any("Arial" in f.name for f in font_manager.fontManager.ttflist) else "Liberation Sans"
plt.rcParams.update({"font.family": FONT, "font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "savefig.dpi": 300, "axes.linewidth": 0.8})
TEAL, GREY, ORANGE, INK, LTEAL = "#0C857A", "#9AA5A3", "#B85B00", "#1D2B29", "#86CBC2"

def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - m, c + m

# Correct turns out of 150 per split, (base, fine-tuned), read from v3_stats.json (written by v3_stats.py).
V3 = json.load(open(A / "v3_stats.json"))
KEYS = {"Status": "status_ok", "Options exact": "selection_exact", "Values exact": "values_ok", "Full turn exact": "full"}
EV = {sp: {m: (V3[key]["base"][k][3], V3[key]["ft"][k][3]) for m, k in KEYS.items()}
      for sp, key in (("test", "test"), ("test_unseen", "unseen"))}

# ---------- Accuracy: base vs fine-tuned (v3 adapter), 2 splits
titles = {"test": "A  New questions, trained protocols", "test_unseen": "B  Held-out protocols"}
fig, axes = plt.subplots(1, 2, figsize=(7.0, 3.0), sharey=True)
for c, sp in enumerate(["test", "test_unseen"]):
    ax = axes[c]; ms = list(EV[sp]); x = range(len(ms))
    for j, (lab, col) in enumerate([("Base model, zero-shot", GREY), ("Fine-tuned (LoRA v3)", TEAL)]):
        ks = [EV[sp][m][j] for m in ms]; vals = [100 * k / 150 for k in ks]
        lo = [v - 100 * wilson(k, 150)[0] for v, k in zip(vals, ks)]
        hi = [100 * wilson(k, 150)[1] - v for v, k in zip(vals, ks)]
        xs = [i + (j - 0.5) * 0.36 for i in x]
        ax.bar(xs, vals, 0.34, color=col, label=lab, zorder=2)
        ax.errorbar(xs, vals, yerr=[lo, hi], fmt="none", ecolor=INK, elinewidth=0.8, capsize=2, zorder=3)
        for xx, v in zip(xs, vals):
            ax.text(xx, 71, f"{v:.1f}", ha="center", va="bottom", fontsize=6.5, color="white" if j else INK, rotation=90)
    ax.set_xticks(list(x)); ax.set_xticklabels([m.replace(" exact", "\nexact") for m in ms])
    ax.set_ylim(70, 101.5); ax.set_title(titles[sp] + " (n=150)", loc="left", fontsize=8.5, fontweight="bold")
    ax.yaxis.grid(True, color="#E3E8E7", lw=0.6, zorder=0)
axes[0].set_ylabel("Turns correct (%)")
h_, l_ = axes[0].get_legend_handles_labels()
fig.legend(h_, l_, frameon=False, loc="upper center", ncol=2, fontsize=8, bbox_to_anchor=(0.5, 1.0))
fig.tight_layout(rect=(0, 0, 1, 0.91)); fig.savefig(OUT / "accuracy_v3.png"); plt.close(fig)

# ---------- Figure 4: visit lengths (engine simulation)
vz = json.load(open(A / "visits.json"))
fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.6), sharey=True)
for ax, key, title in [(axes[0], "complaint", "A  Complaint protocol only (app default)"), (axes[1], "hist", "B  With the three history modules")]:
    for lang, col, ls in [("en", TEAL, "-"), ("hi", ORANGE, "--"), ("mr", INK, ":"), ("es", GREY, "-.")]:
        v = vz[f"{lang}_{key}"]["values"]
        bins = range(min(v) - 1, max(v) + 2)
        ax.hist(v, bins=list(range(4, 58)), histtype="step", color=col, ls=ls, lw=1.2,
                label={"en": "English", "hi": "Hindi", "mr": "Marathi", "es": "Spanish"}[lang])
    m = vz[f"en_{key}"]
    ax.axvline(m["median"], color=INK, lw=0.6, alpha=0.6)
    ax.text(m["median"] + 0.6, ax.get_ylim()[1] * 0.92 if False else 0, "", fontsize=7)
    ax.set_title(title, loc="left", fontsize=9, fontweight="bold")
    ax.set_xlabel("Questions asked in one visit")
    ax.yaxis.grid(True, color="#E3E8E7", lw=0.6); ax.set_axisbelow(True)
axes[0].set_xlim(4, 22); axes[1].set_xlim(15, 57); axes[0].set_xticks(range(5, 23, 5))
axes[0].set_ylabel("Simulated visits")
axes[1].legend(frameon=False, fontsize=7.5, loc="upper right")
fig.tight_layout(); fig.savefig(OUT / "visit_lengths.png"); plt.close(fig)

# ---------- Figure 2: screenshots
files = ["04-consent", "23-interview-hindi-proposal", "10-interview-suggestion", "15-handoff-top"]
labels = ["A  Consent", "B  Proposal (Hindi)", "C  Mentioned complaint", "D  Handoff"]
fig, axes = plt.subplots(1, 4, figsize=(7.0, 3.9))
for ax, f, l in zip(axes, files, labels):
    im = Image.open(f"{SHOTS}/{f}--iphone-17-light-large.jpg"); w, h = im.size
    im = im.crop((0, 0, w, int(w * 1.55)))
    ax.imshow(im); ax.set_axis_off(); ax.set_title(l, loc="left", fontsize=8.5, fontweight="bold")
    for s in ("left", "right", "top", "bottom"): ax.spines[s].set_visible(True)
fig.tight_layout(w_pad=0.6); fig.savefig(OUT / "app_screens.png"); plt.close(fig)

# ---------- Figure 1: architecture
fig, ax = plt.subplots(figsize=(7.0, 3.3)); ax.set_xlim(0, 100); ax.set_ylim(0, 48); ax.set_axis_off()
def box(x, y, w, h, title, body, fc, ec):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=fc, ec=ec, lw=1))
    ax.text(x + 1.2, y + h - 1.6, title, fontsize=8.2, fontweight="bold", va="top", color=INK)
    ax.text(x + 1.2, y + h - 5.3, body, fontsize=7, va="top", color="#33413F", linespacing=1.35)
def arrow(x1, y1, x2, y2, t="", dy=1.2, c=INK):
    ax.annotate("", (x2, y2), (x1, y1), arrowprops=dict(arrowstyle="-|>", color=c, lw=1, shrinkA=0, shrinkB=0))
    if t: ax.text((x1 + x2) / 2, (y1 + y2) / 2 + dy, t, fontsize=6.6, ha="center", color=c)
ax.text(1, 46.5, "iPhone app (health worker)", fontsize=7.5, color=ORANGE, fontweight="bold")
ax.text(52, 46.5, "GPU server (cloud pod, FastAPI)", fontsize=7.5, color=TEAL, fontweight="bold")
box(1, 25, 22, 19, "1  Question shown", "Patient's language,\nEnglish underneath.\nHealth worker reads it\nand taps the mic.", "#FFF4E8", ORANGE)
box(1, 2, 22, 19, "5  Confirm or fix", "Proposal shown as chips\nwith \"Heard: ...\".\nOne tap saves it, or the\nhealth worker corrects it.", "#FFF4E8", ORANGE)
box(52, 25, 21, 19, "2  Decode", "ffmpeg to 16 kHz mono,\nin memory. Audio is\ndiscarded after the\nrequest.", "#E7F4F2", TEAL)
box(77, 25, 22, 19, "3  Model proposes", "Gemma 4 E4B (4-bit)\n+ LoRA adapter (v3).\nJSON: status, options,\nvalues, other findings.", "#E7F4F2", TEAL)
box(52, 2, 47, 19, "4  Protocol engine validates and decides", "Checks the proposal against the question's options\nand input types. Nothing is saved until the health\nworker confirms. Then the engine, not the model,\npicks the next question.", "#E7F4F2", TEAL)
arrow(23.8, 37, 51.2, 37, "audio clip, HTTPS + API key", dy=1.6)
arrow(73.8, 34.5, 76.2, 34.5)
arrow(88, 24.2, 88, 21.8)
arrow(51.2, 13, 23.8, 13, "proposal (not saved)")
arrow(23.8, 7, 51.2, 7, "confirmed answer", dy=-3.2)
arrow(12, 21.8, 12, 24.2)
ax.text(13, 23, "next question", fontsize=6.6, ha="left", va="center", color=INK)
fig.savefig(OUT / "architecture.png", bbox_inches="tight"); plt.close(fig)

# ---------- Questions per complaint protocol, coloured by whether v3 trained on it
sys.path.insert(0, str(ROOT / "server"))
import ayu_engine as ae  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
P = ae.load_protocols(str(ROOT / "server" / "protocols"))
comp = sorted([n for n in P if n not in ae.NOT_COMPLAINTS], key=lambda n: -sum(1 for _ in ae.iter_turns(n, P[n])))
q = [sum(1 for _ in ae.iter_turns(n, P[n])) for n in comp]
hold = {"Ear pain", "Toothache", "Red eye"}
fig, ax = plt.subplots(figsize=(7.0, 8.2))
ax.barh(range(len(comp)), q, color=[ORANGE if n in hold else TEAL for n in comp], height=0.75)
ax.set_yticks(range(len(comp))); ax.set_yticklabels(comp, fontsize=5.8); ax.invert_yaxis()
ax.set_xlabel("Questions in the protocol (all branches)"); ax.set_ylim(len(comp) - 0.4, -0.6)
ax.legend(handles=[Patch(color=TEAL, label=f"In the v3 training data ({len(comp) - len(hold)} complaints)"),
                   Patch(color=ORANGE, label="Held out (test_unseen, 3 complaints)")], frameon=False, loc="lower right", fontsize=7.5)
fig.tight_layout(); fig.savefig(OUT / "questions_per_protocol.png"); plt.close(fig)

# ---------- Supplementary Figure S2: more screens
files = ["31-interview-no-ai", "41-interview-live-proposal", "42-interview-slow-network", "43-interview-error-503",
         "16-handoff-middle", "22-interview-marathi", "23-interview-spanish-proposal", "30-setup-infant"]
labels = ["A  Patient declined AI", "B  Live proposal, timing", "C  Slow network", "D  Server busy (503)",
          "E  Handoff, answers", "F  Marathi question", "G  Spanish proposal", "H  Infant complaint"]
fig, axes = plt.subplots(2, 4, figsize=(7.0, 7.6))
for ax, f, l in zip(axes.flat, files, labels):
    im = Image.open(f"{SHOTS}/{f}--iphone-17-light-large.jpg"); w, h = im.size
    ax.imshow(im.crop((0, 0, w, int(w * 1.6)))); ax.set_axis_off(); ax.set_title(l, loc="left", fontsize=7.5, fontweight="bold")
fig.tight_layout(w_pad=0.5, h_pad=0.8); fig.savefig(OUT / "app_screens_more.png"); plt.close(fig)

# ---------- Supplementary Figure S3: accessibility text size and dark mode
files = [("09-interview-proposal", "iphone-17-light-large", "A  Default text"), ("09-interview-proposal", "iphone-17-light-accessibility-extra-large", "B  Largest accessibility text"),
         ("09-interview-proposal", "iphone-17-dark-large", "C  Dark mode"), ("09-interview-proposal", "iphone-se-3rd-generation-light-large", "D  iPhone SE (small screen)")]
fig, axes = plt.subplots(1, 4, figsize=(7.0, 3.9))
for ax, (f, d, l) in zip(axes, files):
    im = Image.open(f"{SHOTS}/{f}--{d}.jpg"); w, h = im.size
    ax.imshow(im.crop((0, 0, w, min(h, int(w * 1.75))))); ax.set_axis_off(); ax.set_title(l, loc="left", fontsize=7.5, fontweight="bold")
fig.tight_layout(w_pad=0.5); fig.savefig(OUT / "app_text_size_dark_mode.png"); plt.close(fig)
print("done")
