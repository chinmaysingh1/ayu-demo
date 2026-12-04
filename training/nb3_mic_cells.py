"""Source of the in-Colab microphone cells for notebook 3 (kept here so they can be tested)."""

RECORDER_CELL = r'''import base64, subprocess, tempfile
import numpy as np
from IPython.display import Javascript, Markdown, Audio, display
from google.colab import output

# Runs in the browser, inside this notebook's output area. Colab's own camera and audio snippets
# use the same approach (getUserMedia + MediaRecorder + eval_js), which is why it works here when
# the embedded Gradio preview does not.
RECORDER_JS = """
async function recordAnswer(maxMs) {
  const box = document.createElement('div');
  box.style.margin = '6px 0';
  const btn = document.createElement('button');
  btn.textContent = '⏺ Start recording';
  btn.style.fontSize = '15px';
  btn.style.padding = '6px 14px';
  const info = document.createElement('span');
  info.style.marginLeft = '10px';
  box.append(btn, info);
  document.body.appendChild(box);
  google.colab.output.setIframeHeight(document.documentElement.scrollHeight, true);
  await new Promise(resolve => { btn.onclick = resolve; });
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: true});
  } catch (e) {
    box.remove();
    return 'ERROR ' + e.name + ': ' + e.message;
  }
  const recorder = new MediaRecorder(stream);
  const chunks = [];
  recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
  recorder.start();
  btn.textContent = '⏹ Stop';
  const t0 = Date.now();
  const timer = setInterval(() => {
    info.textContent = 'recording ' + Math.round((Date.now() - t0) / 1000) + ' s (stops at ' + maxMs / 1000 + ' s)';
  }, 250);
  await new Promise(resolve => { btn.onclick = resolve; setTimeout(resolve, maxMs); });
  clearInterval(timer);
  const stopped = new Promise(resolve => { recorder.onstop = resolve; });
  recorder.stop();
  await stopped;
  stream.getTracks().forEach(t => t.stop());
  box.remove();
  const blob = new Blob(chunks, {type: recorder.mimeType || 'audio/webm'});
  return await new Promise(resolve => {
    const reader = new FileReader();
    reader.onloadend = () => resolve(reader.result);
    reader.readAsDataURL(blob);
  });
}
"""


def decode_recording(data_url, max_seconds=30):
    """Browser data URL (webm/opus in Chrome and Firefox, mp4 in Safari) -> 16 kHz mono float32."""
    header, b64 = data_url.split(",", 1)
    suffix = ".mp4" if "mp4" in header else ".ogg" if "ogg" in header else ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix) as f:
        f.write(base64.b64decode(b64))
        f.flush()
        pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", f.name, "-ac", "1", "-ar", "16000",
                              "-f", "f32le", "pipe:1"], capture_output=True, check=True).stdout
    return np.frombuffer(pcm, dtype=np.float32).copy()[: 16000 * max_seconds]


def record_answer(max_seconds=30):
    """Show a Start / Stop button, record from the browser microphone, return 16 kHz audio."""
    display(Javascript(RECORDER_JS))
    result = output.eval_js(f"recordAnswer({int(max_seconds * 1000)})")
    if result.startswith("ERROR"):
        raise RuntimeError(
            f"The browser did not give this page the microphone ({result[6:]}). Click the icon at the left of "
            "the address bar, set Microphone to Allow, and check that the browser itself may use the "
            "microphone (on a Mac: System Settings > Privacy & Security > Microphone). Then run the cell again.")
    return decode_recording(result, max_seconds)


def is_silent(audio):
    return len(audio) < 1600 or float(np.sqrt(np.mean(audio ** 2))) < 1e-3

print("Recorder ready.")'''

INTAKE_CELL = r'''HELP = ("Enter = accept · numbers to correct (2 or 1,3) · r = record again · "
        "dk = doesn't know · dec = declined · s = skip · end = end visit > ")


def describe(t, prop):
    if prop["status"] != "answered":
        return prop["status"]
    parts = []
    for n in prop["selected"]:
        lab = t.options[n - 1].label["en"] if 1 <= n <= len(t.options) else f"option {n}?"
        v = prop["values"].get(n)
        parts.append(f"{n}. {lab}" + (f" ({v})" if v else ""))
    return ", ".join(parts) or "nothing selected"


def mic_intake(complaint, patient, lang="mr", include_history=False):
    """A full visit by voice, inside Colab. You confirm or correct every answer by typing."""
    plang = lang if lang in ae.PROTOCOL_LANGS else "en"     # en, hi, mr, es; anything else shows English
    s = ae.IntakeSession(P, [complaint], patient, include_history=include_history)
    while not s.done:
        t = s.current
        local = plang in ae.LOCAL_LANGS and plang not in t.prompt_missing
        print("\n" + "=" * 72)
        print(f"[{t.section} · question {len(s.records) + 1}]  {t.prompt[plang] if local else t.prompt['en']}")
        if local:
            print(f"   {t.prompt['en']}")
        print(f"   ({ae.MODE_HINTS[t.mode]})")
        for o in t.options:
            loc = f" / {o.label[plang]}" if plang in ae.LOCAL_LANGS and plang not in o.missing else ""
            print(f"   {o.num}. {o.label['en']}{loc}" + (f"   [{o.input_type}]" if o.input_type else ""))

        audio = record_answer()
        if is_silent(audio):
            print("⚠ The recording is empty or silent. Check the microphone selected in your browser, then answer again.")
            continue
        display(Audio(audio, rate=16000))
        prop, errors, raw = ai.listen(model, processor, t, plang, audio)
        if prop is None:
            print(f"Model output could not be read ({'; '.join(errors)}). Raw: {raw[:200]}")
        else:
            print(f"Heard: {prop['transcript']}\nModel: {describe(t, prop)}")
            if prop["other_findings"]:
                print("Also mentioned:", ", ".join(prop["other_findings"]))
            if errors:
                print("Check:", "; ".join(errors))

        cmd = input(HELP).strip().lower()
        heard = prop["transcript"] if prop else None
        try:
            if cmd == "r":
                continue
            elif cmd == "end":
                s.stop()
            elif cmd == "s":
                s.skip()
            elif cmd == "dk":
                s.mark_unknown([o.num for o in t.options if o.dont_know][:1], heard)
            elif cmd == "dec":
                s.mark_declined(heard)
            elif cmd == "":
                if prop is None or errors:
                    print("Nothing valid to accept: type the right option numbers, or r to record again.")
                elif s.apply(prop, source="model") == "ask_again":
                    print("Unclear answer: ask the question again.")
            else:
                nums = [int(x) for x in cmd.replace(" ", "").split(",") if x]
                vals = {}
                for n in nums:
                    if 1 <= n <= len(t.options) and t.options[n - 1].input_type:
                        default = (prop or {}).get("values", {}).get(n, "")
                        typed = input(f"   value for '{t.options[n - 1].label['en']}' "
                                      f"({t.options[n - 1].input_type}) [{default}] > ").strip()
                        vals[n] = typed or default
                s.submit(nums, vals, heard, prop["other_findings"] if prop else None, source="chw")
        except ValueError as e:
            print("   ✗", e)

    print("\n" + s.structured_note())
    hpi, unsupported = ai.write_hpi(model, processor, s)
    display(Markdown(ai.doctor_handoff(s, hpi, unsupported)))
    return s'''

RUN_CELL = r'''# This cell waits for you: press Start recording, answer, press Stop, then confirm in the text box.
mic_session = mic_intake("Knee pain", {"age": 58, "gender": "F"}, lang="mr")'''
