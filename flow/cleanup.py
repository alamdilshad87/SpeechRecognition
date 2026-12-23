"""Turn raw transcripts into clean, ready-to-send text."""
import re

FILLERS = r"(?:,\s*)?\b(?:um+|uh+|erm+|uhm+|hmm+|mm+)\b[,.]?\s*"

# Spoken formatting commands.
COMMANDS = [
    (r"(?:,\s*|\s+|^)\bnew paragraph\b[,.]?\s*", "\n\n"),
    (r"(?:,\s*|\s+|^)\bnew line\b[,.]?\s*", "\n"),
    (r"(?:,\s*|\s+|^)\bbullet point\b[,.]?\s*", "\n- "),
]


def _apply_dict(text: str, mapping: dict) -> str:
    for spoken, written in mapping.items():
        text = re.sub(rf"\b{re.escape(spoken)}\b[.,]?", lambda _m, w=written: w, text, flags=re.I)
    return text


def _fix_backtrack(text: str) -> str:
    """'Hi Bob. Scratch that. Hi Rob.' -> 'Hi Rob.'"""
    return re.sub(r"[^.!?\n]*[.!?,]?\s*\bscratch that\b[.!?,]?\s*", "", text, flags=re.I)


# Unambiguous markers: need only whitespace around them.
_STRONG = re.compile(
    r",?\s+\b(?:no,? wait|wait,? no|no,? sorry|actually,? no|or rather)\b[,.]?\s+", re.I)
# Everyday words that are only a correction when wrapped in commas: "Tuesday, no, Wednesday".
_WEAK = re.compile(r",\s*\b(?:sorry|i mean|no)\b\s*,\s*", re.I)
_WORD = re.compile(r"[\w']+")


def _norm(word: str) -> str:
    return word.strip(".,!?;:").lower()


def _apply_corrections(text: str) -> str:
    """Replace the words a speaker corrected.

    'meet Tuesday, no, Wednesday'     -> 'meet Wednesday'
    'meet at 3 pm, no wait, 4 pm'     -> 'meet at 4 pm'
    'send it to John, sorry, to Mike' -> 'send it to Mike'
    """
    pos = 0
    while True:
        m = _STRONG.search(text, pos) or _WEAK.search(text, pos)
        if not m:
            return text
        before, after = text[:m.start()], text[m.end():]
        cut = max(before.rfind(c) for c in ".!?\n") + 1
        head, clause = before[:cut], before[cut:].split()
        corr = [_norm(w) for w in re.split(r"[,.!?\n]", after, 1)[0].split()]
        if not clause or not corr:
            pos = m.end()
            continue
        tail = [_norm(w) for w in clause[-4:]]
        offset = len(clause) - len(tail)
        if corr[0] in tail:                       # "to John" ... "to Mike"
            drop = offset + len(tail) - 1 - tail[::-1].index(corr[0])
        elif corr[-1] in tail and len(corr) <= len(tail):   # "3 pm" ... "4 pm"
            end = offset + len(tail) - 1 - tail[::-1].index(corr[-1])
            drop = max(0, end + 1 - len(corr))
        else:                                     # "10" ... "20 dollars"
            drop = len(clause) - 1
        kept = " ".join(clause[:drop])
        prefix = (head + (" " if head and kept else "") + kept).rstrip()
        text = (prefix + " " + after) if prefix else after
        pos = len(prefix)


_DANGLING = ("to|the|a|an|of|for|and|is|was|should|will|can|would|could|must|"
             "want|need|i'm|we're|it's|going")
_FALSE_START = re.compile(
    rf"(^|[.!?\n]\s*)(([\w']+)(?:\s+[\w']+){{0,4}}?\s+(?:{_DANGLING}))\s*(?:,|-+|—|\.\.\.|…)\s*(?=\3\b)",
    re.I)


def _drop_false_starts(text: str) -> str:
    """'I want to, I need to go' -> 'I need to go'. 'I came, I saw' is left alone."""
    return _FALSE_START.sub(r"\1", text)


_REPEAT = re.compile(r"\b((?:[\w']+\s+){0,2}[\w']+)(?:[\s,]+\1\b)+", re.I)
_KEEP_DOUBLE = {"that", "had"}


def _dedupe_repeats(text: str) -> str:
    """'I I think' -> 'I think'; 'I want to I want to go' -> 'I want to go'."""
    def repl(m):
        phrase = m.group(1)
        return m.group(0) if phrase.lower() in _KEEP_DOUBLE else phrase
    return _REPEAT.sub(repl, text)


_ENTER = re.compile(r"[\s,]*\bpress enter\b[.!]?\s*$", re.I)


def split_enter(text: str, cfg: dict):
    """(text, press_enter): a closing "press enter" is a command when that setting is on."""
    if cfg.get("press_enter") and _ENTER.search(text):
        return _ENTER.sub("", text).rstrip(), True
    return text, False


def chat_style(text: str) -> str:
    """Chat messages read friendlier without the last full stop."""
    return text[:-1] if text.endswith(".") and not text.endswith("..") else text


def clean(text: str, cfg: dict) -> str:
    if not text:
        return ""
    if cfg.get("remove_fillers", True):
        text = re.sub(FILLERS, " ", text, flags=re.I)
        text = _fix_backtrack(text)
        text = _apply_corrections(text)
        text = _drop_false_starts(text)
        text = _dedupe_repeats(text)
    text = _apply_dict(text, cfg.get("snippets", {}))
    text = _apply_dict(text, cfg.get("replacements", {}))
    for wrong, right in (cfg.get("learned") or {}).items():
        text = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", lambda _m, r=right: r, text, flags=re.I)
    for pat, rep in COMMANDS:
        text = re.sub(pat, rep, text, flags=re.I)

    # Tidy whitespace and punctuation.
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([,.!?;:])", r"\1", text)
    text = re.sub(r"([,.!?])\1+", r"\1", text)
    text = re.sub(r" *\n *", "\n", text).strip()

    # Capitalise sentence starts and line starts.
    text = re.sub(r"(^|[.!?]\s+|\n-?\s*)([a-z])",
                  lambda m: m.group(1) + m.group(2).upper(), text)
    text = re.sub(r"\bi\b", "I", text)
    return text
