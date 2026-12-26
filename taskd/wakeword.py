"""Is this "hey Karu"? wake.js's rules (the dashboard) in Python, for the phone: its small on-device engine triggers
loosely, and Whisper's words decide here (/phone/wake-check). Same lists, from persona.json."""
import re, unicodedata
import persona

NOISE = {"thank you", "thank you so much", "thank you very much", "thanks", "thanks for watching", "thank you for watching",
         "you", "bye", "bye bye", "goodbye", "oh", "uh", "um", "hmm", "mm", "okay", "so", "the end", "subtitles by the amara org community",
         "merci", "merci beaucoup", "merci davoir regarde", "sous titres realises par la communaute damara org", "sous titrage st 501", "au revoir", "euh", "ah"}


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c)).lower()
    s = re.sub(r"[’`]", "'", s)
    s = re.sub(r"[^a-z0-9' ]+", " ", s).replace("'", "")
    return re.sub(r"\s+", " ", s).strip()


def is_noise(text):
    t = str(text or "").strip()
    if re.fullmatch(r"[\[(].*[\])]", t): return True
    n = norm(t)
    return not n or n in NOISE


def levenshtein(a, b):
    if not a: return len(b)
    if not b: return len(a)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(prev[j - 1] if x == y else 1 + min(prev[j - 1], prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def _closest(word, words, max_d):
    best = None
    for a in words:
        if abs(len(a) - len(word)) > max_d + 2: continue
        d = levenshtein(word, a)
        if best is None or d < best[1]: best = (a, d)
    return best


def word_match(word, p=None):
    """(alias, distance), unless it's at least as close to a wake_exclude name (the partner)."""
    p = p or persona.persona()
    max_d = p.get("wake_fuzzy_distance") or 0
    alias = _closest(word, p.get("wake_aliases") or [], max_d)
    if not alias or alias[1] > max_d: return None
    excl = _closest(word, p.get("wake_exclude") or [], max_d)
    if excl and excl[1] <= max_d and excl[1] <= alias[1]: return None
    return alias


# how Whisper writes "hey" in an accent ("Hei, Karu."), and the name itself opening the sentence: for the phone, where the
# on-device engine has already heard something like it, not for the dashboard, where this is all there is
ANY_ACCENT_HEY = ["hei", "hay", "he", "heh", "eh", "ey", "hej", "ay", "aye", "hee"]
PLAIN_NAME = {"karu", "karoo", "karou", "heikaru", "hikaru", "heykaru", "hekaru", "akaru"}   # (Whisper runs them together)
ANY_ACCENT_NAMES = ["karu", "karoo", "caru", "karou", "caroo", "carou", "karru", "karo", "kahroo", "kuru", "curu", "carew"]


def match(text, lang="en", p=None, any_accent=False):
    """{"rest", "alias", "distance"} when the words start with the wake phrase (within the first three words), else None."""
    p = p or persona.persona()
    if is_noise(text): return None
    w = norm(text).split(" ")
    first = list(p.get("wake_first_words") or []) + (list(p.get("wake_first_words_fr") or []) if lang == "fr" else [])
    if any_accent:
        first += ANY_ACCENT_HEY
        if w[0] in PLAIN_NAME: return {"rest": " ".join(w[1:]), "alias": w[0], "distance": 0}
        # exact, not one letter off: on clips that let in Karl, Kiru, Paru, Kari, Kara... and Whisper writes the name right
        names = ANY_ACCENT_NAMES + [a.lower() for a in (p.get("aliases") or [])]
        p = {**p, "wake_aliases": names, "wake_fuzzy_distance": 0}
    for i in range(2):
        if i + 1 < len(w) and w[i] in first:
            m = word_match(w[i + 1], p)
            if m: return {"rest": " ".join(w[i + 2:]), "alias": m[0], "distance": m[1]}
    return None
