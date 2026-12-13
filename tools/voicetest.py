"""Find which speech engine hears YOUR voice best.

  .venv\\Scripts\\python tools\\voicetest.py record   # read sentences aloud (about 3 minutes)
  .venv\\Scripts\\python tools\\voicetest.py score    # test every engine on those recordings

Recordings stay in the voicetest\\ folder on this laptop.
Add your own sentences (one per line) to voicetest\\extra.txt before recording.
"""
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "voicetest"
SR = 16000

SENTENCES = [
    "I'm going to write a new blog post about productivity tonight.",
    "Can you send me the updated file before the meeting tomorrow?",
    "I'll be using this speech recognition tool for my prompts.",
    "Priyanka and Arjun are coming over for dinner on Saturday.",
    "Please book a cab to the airport for seven in the morning.",
    "The new update fixed the login bug but the app is still slow.",
    "Let's discuss the marketing strategy with the whole team next week.",
    "I think we should use Python for the backend and React for the frontend.",
    "Honestly, I wasn't sure about it at first, but it turned out really well.",
    "Remind me to call my mother and pay the electricity bill.",
]


def sentences():
    extra = OUT / "extra.txt"
    more = [l.strip() for l in extra.read_text(encoding="utf-8").splitlines()
            if l.strip()] if extra.exists() else []
    return SENTENCES + more


# ---------------- scoring helpers ----------------
def words(text: str) -> list:
    text = text.lower().replace("-", " ")
    return re.sub(r"[^a-z0-9' ]", " ", text).split()


def wer(ref: str, hyp: str) -> float:
    """Word error rate: (substitutions + insertions + deletions) / words in ref."""
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / max(1, len(r))


def save_wav(path: Path, audio: np.ndarray):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


# ---------------- record ----------------
def record():
    import sounddevice as sd
    OUT.mkdir(exist_ok=True)
    items = sentences()
    print(f"\nYou'll read {len(items)} sentences. Speak the way you normally dictate.")
    print("For each: press Enter, read it, press Enter again when done.  (type r + Enter to redo)\n")
    try:
        dev = sd.query_devices(kind="input")["name"]
        print(f"Microphone: {dev}\n")
    except Exception:  # noqa: BLE001
        pass
    refs = []
    i = 0
    while i < len(items):
        text = items[i]
        print(f"[{i + 1}/{len(items)}]  \"{text}\"")
        input("   Enter to start > ")
        chunks = []
        stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                                callback=lambda d, *_: chunks.append(d[:, 0].copy()))
        stream.start()
        input("   recording... Enter to stop > ")
        stream.stop()
        stream.close()
        audio = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        note = "too quiet" if peak < 0.05 else "clipping (too loud)" if peak > 0.99 else "ok"
        print(f"   {len(audio) / SR:.1f}s, level {peak:.2f} ({note})")
        if input("   Enter to keep, r to redo > ").strip().lower() == "r":
            continue
        save_wav(OUT / f"{i:02d}.wav", audio)
        refs.append(text)
        i += 1
    (OUT / "refs.txt").write_text("\n".join(refs) + "\n", encoding="utf-8")
    print(f"\nDone. Saved to {OUT}. Run 'python tools\voicetest.py score' next.")


# ---------------- score ----------------
def engines():
    """name -> loader returning transcribe(audio) -> str. Loaded one at a time to save RAM."""
    from flow.transcriber import ParakeetTranscriber, Transcriber

    return {
        "parakeet-v3 (current)": lambda: ParakeetTranscriber(model="nemo-parakeet-tdt-0.6b-v3"),
        "parakeet-v2": lambda: ParakeetTranscriber(model="nemo-parakeet-tdt-0.6b-v2"),
        "whisper base.en": lambda: Transcriber("base.en"),
        "whisper small.en": lambda: Transcriber("small.en"),
        "whisper medium.en": lambda: Transcriber("medium.en"),
        "whisper large-v3-turbo": lambda: Transcriber("large-v3-turbo", language="en"),
    }


def chunked(tr, audio) -> str:
    """Same splitting Flow does while you talk, run faster than real time."""
    from flow.streaming import LiveTranscriber
    live = LiveTranscriber(tr.transcribe)
    block = int(SR * 0.03)
    for i in range(0, len(audio), block):
        live.feed(audio[i:i + block])
    return live.finish()


def score(only=None):
    refs = (OUT / "refs.txt").read_text(encoding="utf-8").splitlines()
    clips = [load_wav(OUT / f"{i:02d}.wav") for i in range(len(refs))]
    secs = sum(len(c) for c in clips) / SR
    peaks = [float(np.max(np.abs(c))) for c in clips]
    print(f"{len(clips)} recordings, {secs:.0f}s total, mic peak level avg {np.mean(peaks):.2f} "
          f"(min {min(peaks):.2f})")
    report = []
    for name, load in engines().items():
        if only and not any(o in name for o in only):
            continue
        print(f"\n== {name}: loading...", flush=True)
        t = time.time()
        tr = load()
        print(f"   loaded in {time.time() - t:.0f}s")
        errs, times, cerrs = [], [], []
        for ref, audio in zip(refs, clips):
            t = time.time()
            hyp = tr.transcribe(audio)
            times.append(time.time() - t)
            errs.append(wer(ref, hyp))
            mark = "  " if errs[-1] == 0 else "!!"
            print(f"   {mark} {times[-1]:5.2f}s  {errs[-1]:4.0%}  {hyp}")
            if name.startswith("parakeet"):
                cerrs.append(wer(ref, chunked(tr, audio)))
        row = (name, float(np.mean(errs)), float(np.mean(times)),
               float(np.mean(cerrs)) if cerrs else None)
        report.append(row)
        del tr
    print("\n================ RESULTS (lower error is better) ================")
    print(f"{'engine':26} {'word errors':>12} {'time/clip':>10} {'errors when chopped':>20}")
    for name, e, t, c in sorted(report, key=lambda r: r[1]):
        print(f"{name:26} {e:12.1%} {t:9.2f}s {('' if c is None else f'{c:.1%}'):>20}")
    print("\nReference sentences:")
    for i, r in enumerate(refs):
        print(f"   {i:02d}: {r}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "record":
        record()
    elif cmd == "score":
        score(sys.argv[2:] or None)
    else:
        print(__doc__)
