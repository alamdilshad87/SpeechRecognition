"""Work out which words the user corrected in text Flow pasted.

Only small swaps that still sound a bit like the original are learned:
fixing "the chat" -> "Tejas" teaches Flow; rewriting the sentence does not.
"""
import difflib
import re

from flow.sounds import STOP, similarity

MIN_SOUND = 0.45   # how alike the old and new words must sound
MAX_CHANGES = 3    # more changed spots than this = a rewrite, learn nothing
MAX_WORDS = 3

_EDGE = re.compile(r"^\W+|\W+$")


def _bare(word: str) -> str:
    return _EDGE.sub("", word)


def edit_fixes(pasted: str, before: str, after: str) -> list:
    """[(wrong_lower, right), ...] for each word swap the user made in the pasted text.

    before: the text box right after pasting; after: the text box once the user edited it.
    """
    pasted = (pasted or "").strip()
    if not pasted or not before or not after:
        return []
    start = before.rfind(pasted)
    if start < 0:
        return []
    end = start + len(pasted)

    spans = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", before)]
    mine = {k for k, (s, e, _) in enumerate(spans) if s < end and e > start}
    a = [_bare(w) for _, _, w in spans]
    b_raw = after.split()
    b = [_bare(w) for w in b_raw]

    sm = difflib.SequenceMatcher(a=[w.lower() for w in a], b=[w.lower() for w in b],
                                 autojunk=False)
    changes = [op for op in sm.get_opcodes()
               if op[0] != "equal" and mine & set(range(op[1], max(op[2], op[1] + 1)))]
    if len(changes) > MAX_CHANGES:
        return []

    fixes = []
    for tag, i1, i2, j1, j2 in changes:
        if tag != "replace" or not (1 <= i2 - i1 <= MAX_WORDS and 1 <= j2 - j1 <= MAX_WORDS):
            continue
        if not set(range(i1, i2)) <= mine:
            continue
        wrong = " ".join(a[i1:i2]).lower()
        right = " ".join(b[j1:j2])
        if not wrong or not right or wrong == right.lower():
            continue
        if all(w in STOP for w in (wrong + " " + right.lower()).split()):
            continue  # grammar tweak, not a misheard word
        if similarity(wrong, right) < MIN_SOUND:
            continue
        fixes.append((wrong, right))
    return fixes
