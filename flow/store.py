"""Flow's files on disk: config.json, history.jsonl and recordings/.

Everything the dashboard reads or changes goes through here, so the app and
the dashboard always agree and a bad edit can never corrupt config.json.
"""
import difflib
import hashlib
import json
import os
import re
import secrets
import threading
import wave
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
TYPING_WPM = 40

_str = lambda v: isinstance(v, str)                                        # noqa: E731
_bool = lambda v: isinstance(v, bool)                                      # noqa: E731
_int = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0  # noqa: E731
_num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0  # noqa: E731


def _hotkey(v):
    if not _str(v) or not v.strip():
        return False
    import keyboard
    try:
        keyboard.parse_hotkey(v)
        return True
    except ValueError:
        return False


_strmap = lambda v: isinstance(v, dict) and all(_str(k) and k.strip() and _str(x)  # noqa: E731
                                                for k, x in v.items())

SCHEMA = {
    "hotkey": _hotkey,
    "tap_to_lock_ms": _int,
    "engine": lambda v: v in ("parakeet", "whisper"),
    "parakeet_model": _str,
    "model": _str,
    "device": lambda v: v in ("auto", "cpu", "cuda"),
    "compute_type": _str,
    "language": _str,
    "live_transcription": _bool,
    "live_preview": _bool,
    "cpu_threads": _int,
    "remove_fillers": _bool,
    "restore_clipboard": _bool,
    "min_duration_s": _num,
    "sound_cues": _bool,
    "keep_recordings": _int,
    "vocabulary": lambda v: isinstance(v, list) and all(_str(x) for x in v),
    "replacements": _strmap,
    "snippets": _strmap,
    "learned": _strmap,
    "learn_from_edits": _bool,
    "mode": lambda v: v in ("fast", "accurate"),
    "accurate_model": lambda v: _str(v) and v.strip() != "",
    "use_screen_words": _bool,
    "about_me": lambda v: _str(v) and len(v) <= 2000,
    "auto_recheck": _bool,
    "auto_recheck_s": _num,
    "microphone": _str,
    "mic_ready": _bool,
    "press_enter": _bool,
    "chat_style": _bool,
    "save_history": _bool,
    "idle_pill": _bool,
    "setup_done": _bool,
}
DEFAULTS = {"live_preview": True, "keep_recordings": 100, "learned": {},
            "mode": "fast", "accurate_model": "small.en",
            "learn_from_edits": True, "use_screen_words": True,
            "about_me": "", "auto_recheck": True, "auto_recheck_s": 15,
            "microphone": "", "mic_ready": True, "press_enter": False, "chat_style": False,
            "save_history": True, "idle_pill": True, "setup_done": False}
_ID = re.compile(r"^[\w-]{1,64}$")


def _norm(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


def word_diff(raw: str, text: str) -> list:
    """Word-level diff: [{"w": word, "op": "same" | "del" | "add"}] (del = only in raw)."""
    a, b = raw.split(), text.split()
    out = []
    sm = difflib.SequenceMatcher(a=[_norm(w) for w in a], b=[_norm(w) for w in b], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out += [{"w": w, "op": "same"} for w in b[j1:j2]]
        else:
            out += [{"w": w, "op": "del"} for w in a[i1:i2]]
            out += [{"w": w, "op": "add"} for w in b[j1:j2]]
    return out


def _words(text: str) -> int:
    return len(text.split())


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.config_path = self.root / "config.json"
        self.history_path = self.root / "history.jsonl"
        self.rec_dir = self.root / "recordings"
        self._lock = threading.RLock()
        example = self.root / "config.example.json"
        if not self.config_path.exists() and example.exists():
            self.config_path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

    # ---------------- config ----------------
    def load_config(self) -> dict:
        with self._lock, open(self.config_path, encoding="utf-8") as f:
            return {**DEFAULTS, **json.load(f)}

    def save_config(self, patch: dict) -> dict:
        if not isinstance(patch, dict):
            raise ValueError("settings must be an object")
        for k, v in patch.items():
            if k not in SCHEMA:
                raise ValueError(f"unknown setting {k!r}")
            if not SCHEMA[k](v):
                raise ValueError(f"invalid value for {k!r}")
        with self._lock:
            with open(self.config_path, encoding="utf-8") as f:
                on_disk = json.load(f)
            on_disk.update(patch)
            self._write_atomic(self.config_path,
                               json.dumps(on_disk, indent=2, ensure_ascii=False) + "\n")
            return {**DEFAULTS, **on_disk}

    def add_fix(self, wrong: str, right: str) -> dict:
        wrong, right = (wrong or "").strip().lower(), (right or "").strip()
        if not wrong or not right:
            raise ValueError("both the wrong and the right word are needed")
        with self._lock:
            reps = dict(self.load_config().get("replacements", {}))
            reps[wrong] = right
            return self.save_config({"replacements": reps})

    def add_learned(self, wrong: str, right: str) -> dict:
        wrong, right = " ".join((wrong or "").lower().split()), (right or "").strip()
        if not wrong or not right:
            raise ValueError("both the wrong and the right word are needed")
        with self._lock:
            learned = dict(self.load_config().get("learned", {}))
            learned[wrong] = right
            return self.save_config({"learned": learned})

    # ---------------- history ----------------
    @staticmethod
    def _id_for(rec: dict) -> str:
        if rec.get("id"):
            return rec["id"]
        h = hashlib.sha1(f"{rec.get('time')}|{rec.get('raw')}".encode()).hexdigest()[:8]
        return f"old-{h}"

    def _read(self) -> list:
        """[(line, record_or_None)] in file order; corrupt lines kept as (line, None)."""
        if not self.history_path.exists():
            return []
        out = []
        for line in self.history_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                out.append((line, rec if isinstance(rec, dict) else None))
            except json.JSONDecodeError:
                out.append((line, None))
        return out

    def append_history(self, raw, text, audio_s, proc_s, audio: np.ndarray | None = None,
                       mode: str | None = None, fixes=None, app: str = "",
                       failed: bool = False) -> dict:
        """fixes: [(heard, written), ...] sound-alike name swaps made in this dictation.
        failed: transcription broke; the recording is kept so it can be tried again."""
        with self._lock:
            rec = {"id": f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}",
                   "time": datetime.now().isoformat(timespec="seconds"),
                   "raw": raw, "text": text,
                   "audio_s": round(float(audio_s), 2), "proc_s": round(float(proc_s), 2)}
            if mode:
                rec["mode"] = mode
            if fixes:
                rec["fixes"] = [list(f) for f in fixes]
            if app:
                rec["app"] = app
            if failed:
                rec["failed"] = True
            with open(self.history_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if audio is not None and len(audio):
                self._save_wav(rec["id"], audio)
                self._prune()
            return rec

    def history(self, limit: int = 200, q: str = "") -> list:
        """Newest first. q: only dictations containing this text, however old."""
        with self._lock:
            recs = [r for _, r in self._read() if r]
        if q.strip():
            q = q.strip().lower()
            recs = [r for r in recs if any(q in str(r.get(k, "")).lower()
                                           for k in ("text", "raw", "accurate", "app"))]
        out = []
        for r in reversed(recs[-limit:] if limit else recs):
            rid = self._id_for(r)
            out.append({**r, "id": rid, "has_audio": self.audio_path(rid) is not None,
                        "diff": word_diff(r.get("raw", ""), r.get("text", ""))})
        return out

    def delete_history(self, rid: str) -> bool:
        with self._lock:
            rows = self._read()
            kept = [line for line, r in rows if not (r and self._id_for(r) == rid)]
            if len(kept) == len(rows):
                return False
            self._write_atomic(self.history_path, "".join(l + "\n" for l in kept))
            p = self.audio_path(rid)
            if p:
                p.unlink()
            return True

    def clear_history(self):
        """Delete every dictation and every recording."""
        with self._lock:
            self._write_atomic(self.history_path, "")
            if self.rec_dir.is_dir():
                for wav in self.rec_dir.glob("*.wav"):
                    wav.unlink()

    def export_text(self) -> str:
        """Everything dictated, oldest first, as plain text."""
        with self._lock:
            recs = [r for _, r in self._read() if r and r.get("text")]
        return "\n\n".join(f"{r.get('time', '').replace('T', ' ')}"
                           f"{' · ' + r['app'] if r.get('app') else ''}\n{r['text']}" for r in recs)

    def set_accurate(self, rid: str, text: str) -> bool:
        """Save the Accurate (re-checked) version of a dictation."""
        with self._lock:
            rows, found, out = self._read(), False, []
            for line, r in rows:
                if r and self._id_for(r) == rid:
                    r = {**r, "id": rid, "accurate": text}
                    if r.pop("failed", None):  # nothing was typed: this is its text now
                        del r["accurate"]
                        r["raw"] = r["text"] = text
                    line, found = json.dumps(r, ensure_ascii=False), True
                out.append(line)
            if found:
                self._write_atomic(self.history_path, "".join(l + "\n" for l in out))
            return found

    # ---------------- recordings ----------------
    def load_audio(self, rid: str) -> np.ndarray | None:
        p = self.audio_path(rid)
        if not p:
            return None
        with wave.open(str(p), "rb") as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        return pcm.astype(np.float32) / 32767

    def audio_path(self, rid: str) -> Path | None:
        if not isinstance(rid, str) or not _ID.match(rid):
            return None
        p = self.rec_dir / f"{rid}.wav"
        return p if p.is_file() else None

    def _save_wav(self, rid: str, audio: np.ndarray):
        self.rec_dir.mkdir(exist_ok=True)
        pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
        with wave.open(str(self.rec_dir / f"{rid}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm.tobytes())

    def _prune(self):
        keep_n = self.load_config().get("keep_recordings", 100)
        ids = [self._id_for(r) for _, r in self._read() if r]
        with_audio = [i for i in ids if (self.rec_dir / f"{i}.wav").is_file()]
        keep = set(with_audio[-keep_n:]) if keep_n else set()
        for wav in self.rec_dir.glob("*.wav"):
            if wav.stem not in keep:
                wav.unlink()

    # ---------------- stats ----------------
    def stats(self, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        with self._lock:
            recs = [r for _, r in self._read() if r and not r.get("failed")]
        today, week_start = now.date(), now - timedelta(days=7)

        def bucket(rows):
            return {"count": len(rows), "words": sum(_words(r.get("text", "")) for r in rows)}

        def when(r):
            try:
                return datetime.fromisoformat(r["time"])
            except (KeyError, ValueError):
                return None

        timed = [(when(r), r) for r in recs]
        days = []
        for back in range(6, -1, -1):
            d = today - timedelta(days=back)
            rows = [r for t, r in timed if t and t.date() == d]
            days.append({"date": d.isoformat(), **bucket(rows)})

        waits = [r.get("proc_s", 0) for r in recs[-50:]]
        words = sum(_words(r.get("text", "")) for r in recs)
        spoken_min = sum(r.get("audio_s", 0) for r in recs) / 60
        reps = self.load_config().get("replacements", {})
        hits = []
        for wrong, right in reps.items():
            pat = re.compile(rf"\b{re.escape(wrong)}\b", re.I)
            n = sum(len(pat.findall(r.get("raw", ""))) for r in recs)
            if n:
                hits.append({"wrong": wrong, "right": right, "count": n})
        hits.sort(key=lambda h: -h["count"])

        used = {t.date() for t, _ in timed if t}
        day, streak = today if today in used else today - timedelta(days=1), 0
        while day in used:
            streak, day = streak + 1, day - timedelta(days=1)
        apps = Counter(r["app"] for r in recs if r.get("app"))

        return {
            "today": bucket([r for t, r in timed if t and t.date() == today]),
            "week": bucket([r for t, r in timed if t and t > week_start]),
            "all": bucket(recs),
            "avg_wait_s": round(sum(waits) / len(waits), 2) if waits else 0.0,
            "minutes_saved": round(max(0.0, words / TYPING_WPM - spoken_min), 1),
            "days": days,
            "fix_hits": hits[:10],
            "streak": streak,
            "wpm": round(words / spoken_min) if spoken_min else 0,
            "apps": [{"app": a, "count": n} for a, n in apps.most_common(5)],
        }

    # ---------------- helpers ----------------
    @staticmethod
    def _write_atomic(path: Path, text: str):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
