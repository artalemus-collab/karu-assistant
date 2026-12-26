"""What was heard, set right by what Karu just said: a word that sounds like one of his and fits nowhere else becomes his.

Whisper hears each turn without the conversation: right after Karu read the weather station ("... and the pressure is
969"), "What does it mean, that pressure?" came out "that treasure" , and Karu talked about treasure.
Whisper's hint (the container's --initial-prompt) is fixed when it starts, so it can't follow the conversation; this
does it after. Strict, since a wrong swap is worse than none. Replayed on all 694 past turns , a looser
version (5+ letters) made 13 swaps and 11 were wrong (play -> player, light -> right, worry -> sorry, and the owner's
"pressure" said four times -> "treasure", the word Karu had echoed); this one makes the one right swap and no other:
- Karu's word has 7+ letters, and isn't one he only repeated from the owner's previous message (his echo of a mishearing
  would otherwise undo the owner's correction);
- the heard word looks like it (length within 2, same ending or start, close letters) but isn't another form of the
  same word (technique/techniques, want/wanted);
- a word the owner says twice in the turn is meant, never swapped; and every swap is logged.

    heard.fix("What does it mean, that treasure?", "... and the pressure is 969.")  -> "What does it mean, that pressure?"
"""
import difflib, logging, os, re

log = logging.getLogger("voice")
MIN_LEN = 7          # Karu's word: shorter ones ("light", "worry", "caused") have too many neighbours
CLOSE = 0.75         # difflib ratio: treasure/pressure 0.75, measure/pressure 0.53
# common words that are never a mishearing of something else worth swapping
KEEP = {"there", "their", "where", "which", "these", "those", "think", "thing", "things", "thank", "thanks", "about", "would",
        "could", "should", "really", "right", "little", "maybe", "today", "tomorrow", "something", "anything", "nothing",
        "everything", "music", "video", "please", "again", "still", "other", "another", "every", "never", "after", "before"}
WORD_RE = re.compile(r"[A-Za-z][A-Za-z']*")


def _words(s):
    return [w.lower() for w in WORD_RE.findall(s or "")]


def _alike(heard, his):
    if abs(len(heard) - len(his)) > 2: return False
    if len(os.path.commonprefix([heard, his])) >= min(len(heard), len(his)) - 2: return False   # another form of it
    if not (heard[-3:] == his[-3:] or heard[:2] == his[:2]): return False
    return difflib.SequenceMatcher(None, heard, his).ratio() >= CLOSE


def fix(text, last_reply, prev_heard=""):
    """-> text with a misheard word set to Karu's (the case kept as heard), or text as it was. prev_heard: what the owner
    said before that reply (Karu's echo of it isn't his)."""
    if not text or not last_reply: return text
    echoed = set(_words(prev_heard))
    his = {w for w in _words(last_reply) if len(w) >= MIN_LEN and "'" not in w and w not in echoed}
    if not his: return text
    mine, said = set(_words(last_reply)), _words(text)
    def swap(m):
        w = m.group(0)
        lw = w.lower()
        if len(lw) < 4 or lw in mine or lw in KEEP or "'" in lw or said.count(lw) > 1: return w
        best = max(his, key=lambda h: difflib.SequenceMatcher(None, lw, h).ratio())
        if not _alike(lw, best): return w
        out = best.capitalize() if w[0].isupper() else best
        log.info(f"heard: {w!r} -> {out!r} (Karu had just said it)")
        return out
    return WORD_RE.sub(swap, text)
