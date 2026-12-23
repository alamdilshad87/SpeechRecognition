# Flow — Wispr Flow–style voice dictation for Windows

Hold a hotkey, speak, let go. Cleaned-up text is pasted wherever your cursor is (Slack, browser, VS Code, anything). Speech recognition runs **locally** with faster-whisper, so no audio leaves your machine.

## Run

```
start.bat
```

Flow runs in the background, with an icon in the system tray. Messages go to `flow.log`, never what
you said. Use `run.bat` instead to see messages in a console window. Starting Flow twice just opens
the dashboard. To have it always there, turn on **Start with Windows** in Settings.

The first run downloads the speech model (~650 MB for Parakeet; Whisper `base.en` is ~150 MB).

## Use

| Action | What happens |
|---|---|
| **Hold Ctrl+Win**, speak, release | Text is transcribed, cleaned, and pasted |
| **Quick tap Ctrl+Win** | Hands-free mode (red dot and timer). Tap again to finish |
| **Esc** while recording | Cancel |
| Tray icon | Open the dashboard, pause, switch mode, copy the last dictation, start with Windows, quit |

A small pill at the bottom of the screen shows a live waveform while listening and pulsing dots while transcribing.

### Live words
While you talk, a box above the pill shows what Flow has heard so far, so mistakes are easy to spot.
When you let go, the cleaned-up text is pasted. Turn it off in the dashboard (Settings → Show words while I talk).

### Fast and Accurate modes
Pick one on the dashboard's Home page:
- **Fast** (default) uses Parakeet. Quick messages arrive in about a second. After a longer
  dictation, Flow listens to the whole recording once more if that takes 5 seconds or less;
  otherwise each phrase is heard together with the audio before it. Both are far more accurate
  than hearing phrases alone. On a busy computer Flow does less of this to keep the wait short.
- **Accurate** uses Whisper small. It hears names, accents and long stories better. Live words
  still show while you talk; when you let go, Whisper reads the whole recording once, with
  your learned words, vocabulary and on-screen names as hints. Wait: about 3 s for a sentence,
  about 9 s for a one-minute story. The model loads the first time you switch to it.

In **History**, any dictation with a recording has a **Re-check** button: it runs that recording
through Accurate mode and shows the result under the original, with a Copy button.
In Fast mode, dictations longer than 15 seconds are re-checked automatically in the background
(Settings → "Double-check long dictations"). You get the fast text right away; the better version
appears in History a few seconds later.

### Learns your words by itself
- **About you.** Dashboard → Dictionary has a box for a few lines about you: your name, college,
  city, the people you talk about. Flow expects those names from the very first dictation and
  fixes sound-alikes ("Sarum University" → SRM University; acronyms said letter by letter work too).
- **Names on screen.** When you start talking, Flow reads the window you're typing into and
  notes name-like words (Priyanka, OpenAI, Wispr Flow). If you say one and it's misheard as
  something that sounds alike ("pre anka"), Flow writes it the way it appears on screen.
- **Your corrections.** After Flow types, it watches that text box for up to 45 seconds. If you
  change a misheard word ("the chat" → "Tejas"), a "Learned" message flashes and Flow writes it
  right from then on. Rewrites and capital-letter changes aren't learned.
- Screen text is only read into memory and never saved; password boxes are never read. Only the
  learned word pairs are saved (config.json → `learned`). See or delete them in Dashboard →
  Dictionary; turn either feature off in Settings.

### Dashboard
Open **http://localhost:5757**, or click the tray icon. It only works on this laptop.
- **Home**: setup steps, a box to try a dictation in, the Fast/Accurate switch, words today and
  this week, speaking speed, time saved, and the apps you dictate into most
- **History**: search everything you've said, replay your voice, re-check in Accurate mode, see what
  was heard before cleanup, export to a text file, delete one or all. Click a wrong word to fix it
  for good; names Flow fixed by itself are highlighted. If a dictation ever fails, its recording is
  kept here with a **Try again** button
- **Dictionary**: About you, word fixes, snippets, extra words
- **Voice commands**: everything you can say or press
- **Settings**: keys, microphone picker and test, cleanup, learning, theme, sounds, start with
  Windows, privacy, speech engine. Changes apply right away, no restart

The sidebar shows whether Flow is ready, listening or paused, with a **Pause** button.

### Privacy
Speech, text and recordings stay on this laptop. The last 100 recordings are kept in `recordings/`
(change it in Settings; 0 keeps none). Turn off **Save my history** to keep no text or recordings at all.
Only the name of the app you dictate into is saved, never its window title.

### Cleanup & voice commands
- Filler words (um, uh, hmm) are removed, sentences are capitalised, and spacing is tidied
- "new line", "new paragraph", "bullet point"
- "**press enter**" as the last words sends the message (off by default, Settings → Writing)
- Casual in chats: leaves off the last full stop in WhatsApp, Slack, Discord, Telegram and Teams (off by default)
- "...at 3, **no wait**, 4" → "...at 4"
- "**Scratch that**" deletes the previous sentence
- Fumbles are tidied: "I I think" → "I think", "I want to, I need to go" → "I need to go",
  "meet Tuesday, no, Wednesday" → "meet Wednesday", "send it to John, sorry, to Mike" → "send it to Mike"
- `vocabulary` in `config.json`: names and jargon (e.g. `["Dilshad", "Kubernetes"]`) are given to
  Whisper as hints so it spells them right the first time
- `replacements` in `config.json` fix words Whisper keeps getting wrong
- `snippets` expand a spoken phrase into text you've saved ("my sign off")

## Config (`config.json`)
Created from `config.example.json` on first run. It holds your own words, so it is not committed to git.
- `hotkey`: any `keyboard`-library combo, e.g. `"right ctrl"`, `"ctrl+alt"`, `"f8"`
- `model`: `tiny.en` (fastest), `base.en` (default), `small.en`, `medium.en`, `large-v3` (most accurate, slow on CPU)
- `device`: `auto`, `cpu`, or `cuda`
- `microphone`: a microphone's name, or `""` for the Windows default. `mic_ready` keeps it ready so the first word isn't cut off
- `live_transcription`: transcribe each phrase while you're still talking, so only the last bit is left when you let go (default `true`)

### Speech engine
- `engine`: `"parakeet"` (default) or `"whisper"`
- **Parakeet** (NVIDIA Parakeet TDT 0.6B, ~650 MB): fastest here. `parakeet_model` picks the version:
  `nemo-parakeet-tdt-0.6b-v3` (default, heard this user's accent best) or `nemo-parakeet-tdt-0.6b-v2` (English only).
  It can't take hints, so `vocabulary` does nothing with it; put words it gets wrong in `replacements`.
- **Whisper**: uses `model` (`base.en`, `small.en`, ...) and does use `vocabulary` as spelling hints.

Measured on this laptop (i7-10510U), ~4 s sentence:
| Engine | Time | Notes |
|---|---|---|
| `parakeet` (default) | ~0.4 s | best on names and noisy speech |
| whisper `base.en` | ~0.7–1.3 s | more mistakes on names/jargon |
| whisper `small.en` | ~3–4 s | accurate but slow: fixed cost per call on this CPU |

Test with your own voice: `.venv\Scripts\python tools\bench.py mic`

Which engine hears *you* best: `.venv\Scripts\python tools\voicetest.py record`, then `.venv\Scripts\python tools\voicetest.py score`

### Tests
`.venv\Scripts\python -m unittest discover -s tests -t .`

Dictations are saved in `history.jsonl`.

> If text doesn't paste into an app running as Administrator, run Flow as Administrator as well.
