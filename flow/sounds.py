"""Sound-alike matching: swap misheard words for names Flow knows.

A "sound key" folds spellings that sound the same ("Priyanka" / "priyanca",
"Wispr" / "whisper") so a misheard name can be matched to the real one.
Matching is deliberately strict: a wrong swap is worse than a missed one.
"""
import re
from collections import Counter

from rapidfuzz import fuzz, process

THRESHOLD = 0.84

STOP = set("""
a an the and or but if so of to in on at by for from with as is are was were be been am
i me my we our us you your he him his she her it its they them their this that these those
there here what which who whom when where why how all any some no not yes ok okay do does
did done have has had will would can could should shall may might must just also very
too then than now new one two three up down out off over into about after before again
hi hello hey thanks thank please sure well oh uh um yeah yep nope
""".split())

_FOLD = [("wh", "w"), ("ph", "f"), ("gh", "g"), ("ck", "k"), ("sch", "sk"), ("sh", "s"),
         ("th", "t"), ("dh", "d"), ("kh", "k"), ("bh", "b"), ("x", "ks"), ("q", "k"),
         ("z", "s"), ("v", "w"), ("y", "i")]


def _letters(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def sound_key(s: str) -> str:
    s = re.sub(r"([^aeiou])er$", r"\1r", _letters(s))
    for a, b in _FOLD:
        s = s.replace(a, b)
    s = re.sub(r"c(?=[eiy])", "s", s).replace("c", "k")
    s = re.sub(r"(.)\1+", r"\1", s)
    return re.sub(r"[aeiou]+", "a", s)


def similarity(a: str, b: str) -> float:
    la, lb = _letters(a), _letters(b)
    if not la or not lb:
        return 0.0
    ka, kb = sound_key(a), sound_key(b)
    return 0.6 * fuzz.ratio(ka, kb) / 100 + 0.4 * fuzz.ratio(la, lb) / 100


_LETTER_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "ay bee see dee ee ef jee aitch eye jay kay el em en oh pee queue ar es tee you vee "
    "doubleyou ex why zed").split()))


def _spelled(term: str) -> str:
    """'SRM University' -> 'es ar em University': how an acronym is said aloud."""
    return " ".join(" ".join(_LETTER_NAMES[c] for c in w.lower()) if 2 <= len(w) <= 6
                    and w.isalpha() and w.isupper() else w for w in term.split())


_TOKEN = re.compile(r"\S+")
_EDGE = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)


def apply_terms(text: str, terms: list, threshold: float = THRESHOLD):
    """Swap 1-3 heard words for a known term when they sound alike.

    Returns (new_text, [(heard, term), ...]).
    """
    terms = [t.strip() for t in dict.fromkeys(terms or []) if t and len(_letters(t)) >= 3]
    if not text or not terms:
        return text, []
    toks = [(m.start(), m.end(), _EDGE.match(m.group()).groups()) for m in _TOKEN.finditer(text)]
    # Each term is matched as written and, for acronyms, as spoken letter by letter.
    forms = {t: dict.fromkeys([t, _spelled(t)]) for t in terms}
    key_terms = {}
    for t, fs in forms.items():
        for f in fs:
            key_terms.setdefault(sound_key(f), []).append((t, f))
    by_key = list(key_terms)
    max_n = min(5, max(len(f.split()) for fs in forms.values() for f in fs))
    sizes = range(1, max(3, max_n) + 1)

    # Words that already spell a known term are right: nothing may swallow them.
    lower_terms = {t.lower() for t in terms}
    exact = set()
    for i in range(len(toks)):
        for n in (1, 2, 3):
            core = " ".join(p[2][1] for p in toks[i:i + n])
            if i + n <= len(toks) and core.lower() in lower_terms:
                exact.update(range(i, i + n))

    cands = []
    for i in range(len(toks)):
        for n in sizes:
            j = i + n
            if j > len(toks):
                break
            parts = toks[i:j]
            # punctuation inside the window means it spans a phrase break
            if any(p[2][2] for p in parts[:-1]) or any(p[2][0] for p in parts[1:]):
                break
            core = " ".join(p[2][1] for p in parts)
            words = core.lower().split()
            if not words or all(w in STOP for w in words) or len(_letters(core)) < 3:
                continue
            wkey = sound_key(core)
            for _k, _score, idx in process.extract(wkey, by_key, scorer=fuzz.ratio,
                                                    score_cutoff=70, limit=3):
                for term, form in key_terms[by_key[idx]]:
                    if core.lower() == term.lower():
                        continue  # already right; never re-case a real word
                    if len(form.split()) not in range(n - 1, n + 2):
                        continue
                    lc, lt = _letters(core), _letters(form)
                    if lc == _letters(term) and core.replace(" ", "") == term.replace(" ", ""):
                        continue
                    if wkey[:1] != by_key[idx][:1]:
                        continue
                    if min(len(lc), len(lt)) / max(len(lc), len(lt)) < 0.6:
                        continue
                    score = similarity(core, form)
                    if score >= threshold:
                        # A small word at the edge ("at Saruman University") loses to
                        # the window without it, so it's only eaten when it's part of
                        # the mishearing ("the jazz" -> Tejas).
                        tw = term.lower().split()
                        edge = (words[0] in STOP and words[0] != tw[0]) or (
                            words[-1] in STOP and words[-1] != tw[-1])
                        cands.append((score - (0.1 if edge else 0), n, i, j, term, core))

    cands.sort(key=lambda c: (-c[0], -c[1]))
    taken, chosen = set(exact), []
    for score, n, i, j, term, core in cands:
        if taken.isdisjoint(range(i, j)):
            taken.update(range(i, j))
            chosen.append((i, j, term, core))
    if not chosen:
        return text, []

    chosen.sort()
    out, pos, swaps = [], 0, []
    for i, j, term, core in chosen:
        start, end = toks[i][0], toks[j - 1][1]
        out.append(text[pos:start])
        out.append(toks[i][2][0] + term + toks[j - 1][2][2])
        pos = end
        swaps.append((core, term))
    out.append(text[pos:])
    return "".join(out), swaps


_WORD = re.compile(r"[A-Za-z][A-Za-z0-9'’-]*")


def _name_like(text: str, m) -> bool:
    w = m.group()
    if len(w) < 3 or w.lower() in STOP:
        return False
    if any(c.isupper() for c in w[1:]) and not w.isupper():
        return True  # OpenAI, iPhone
    if not w[0].isupper():
        return False
    before = text[:m.start()].rstrip(" \t")
    return bool(before) and before[-1] not in ".!?:\n\"'([{•-"


def screen_terms(text: str, limit: int = 300) -> list:
    """Name-like words (and runs of up to 3) from on-screen text, most frequent first."""
    if not text:
        return []
    counts = Counter()
    run, last_end = [], -1
    for m in _WORD.finditer(text):
        if _name_like(text, m):
            if run and text[last_end:m.start()] == " " and len(run) < 3:
                run.append(m.group())
            else:
                run = [m.group()]
            counts[m.group()] += 1
            if len(run) > 1:
                counts[" ".join(run)] += 1
            last_end = m.end()
        else:
            run = []
    return [t for t, _ in counts.most_common(limit)]


def about_terms(text: str, limit: int = 100) -> list:
    """Names in the user's "About me" text: capitalised words and runs of up to 3.

    Unlike screen_terms, a name at the start of a sentence counts: people write
    "Dilshad here." about themselves.
    """
    out = []
    for line in (text or "").splitlines():
        run = []
        for m in re.finditer(r"[A-Za-z][A-Za-z0-9'’-]*|[^\sA-Za-z]+|\s+", line):
            w = m.group()
            if w.isspace() and w == " " and run:
                continue
            ok = (w[0].isalpha() and len(w) >= 2 and w.lower() not in STOP
                  and "'" not in w and "’" not in w
                  and (w[0].isupper() or any(c.isupper() for c in w[1:])))
            if ok and len(run) < 3:
                run.append(w)
                continue
            if run:
                out.append(" ".join(run))
            run = [w] if ok else []
        if run:
            out.append(" ".join(run))
    return [t for t in dict.fromkeys(out) if len(_letters(t)) >= 3][:limit]
