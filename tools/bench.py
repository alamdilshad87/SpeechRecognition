"""Measure how long Flow takes after you let go, on this machine.

Usage:  .venv\\Scripts\\python tools\\bench.py [mic | path\\to\\recording.wav] [model ...]

  mic   record 12 seconds of YOUR voice first (best test of accuracy)
  none  a test sentence is spoken by Windows' built-in voice
Audio is fed in real time, exactly as the microphone would, then we time
how long it takes to get text after "release".
"""
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flow.cleanup import clean  # noqa: E402
from flow.streaming import LiveTranscriber  # noqa: E402
from flow.transcriber import load_transcriber  # noqa: E402

SR = 16000
SCRIPT = ("Hey, can we move the meeting to Thursday afternoon? "
          "I want to go over the budget numbers before we send them to the client. "
          "Also, please remind Sarah to bring the updated slides.")


def tts_wav(path: Path):
    ps = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,"
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,"
        "[System.Speech.AudioFormat.AudioChannel]::Mono);"
        f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak('{SCRIPT}'); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        assert w.getframerate() == SR and w.getnchannels() == 1, "need 16 kHz mono WAV"
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    return data.astype(np.float32) / 32768


def run(model: str, audio: np.ndarray):
    t = time.time()
    tr = load_transcriber({"engine": "parakeet"} if model == "parakeet"
                          else {"engine": "whisper", "model": model})
    print(f"\n== {model} (loaded in {time.time() - t:.1f}s)")

    t = time.time()
    whole = tr.transcribe(audio)
    print(f"  all at once after release : {time.time() - t:.2f}s")

    live = LiveTranscriber(tr.transcribe)
    block = int(SR * 0.03)
    start = time.time()
    for i in range(0, len(audio), block):
        live.feed(audio[i:i + block])
        time.sleep(max(0.0, start + (i + block) / SR - time.time()))
    t = time.time()
    text = live.finish()
    print(f"  live (transcribe-as-you-talk) after release: {time.time() - t:.2f}s")
    print(f"  text: {clean(text, {'remove_fillers': True})}")
    if whole != text:
        print(f"  (all-at-once text: {whole})")


def main():
    args = sys.argv[1:]
    wav = Path(args.pop(0)) if args and args[0].lower().endswith(".wav") else None
    if args and args[0] == "mic":
        args.pop(0)
        import sounddevice as sd
        input("Press Enter, then talk for 12 seconds like you normally would...")
        rec = sd.rec(int(SR * 12), samplerate=SR, channels=1, dtype="float32")
        sd.wait()
        audio = rec[:, 0]
        print("Recorded.")
        for m in args or ["parakeet", "base.en"]:
            run(m, audio)
        return
    models = args or ["parakeet", "base.en"]
    if wav is None:
        wav = Path(tempfile.gettempdir()) / "flow_bench.wav"
        tts_wav(wav)
        print(f"Spoken script: {SCRIPT}")
    audio = load_wav(wav)
    print(f"Audio length: {len(audio) / SR:.1f}s")
    for m in models:
        run(m, audio)


if __name__ == "__main__":
    main()
