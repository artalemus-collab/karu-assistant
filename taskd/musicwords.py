"""What people say about music -> what to do, or None: "play some jazz", "next song", "turn it down". Whole sentences only,
no model. The commands go to the house's player (Karu Music, if it's installed) or to the phone's own.
"""
import re
import persona

_NAMES = "|".join(re.escape(n.lower()) for n in persona.all_names())   # "hey karu, ..." (a rename needs a restart)
_PRE = re.compile(r"^(?:(?:hey|hi|ok|okay)(?:\s+(?:" + _NAMES + r"))?\s*,?\s+|(?:" + _NAMES + r")\s*,?\s+)?(?:(?:please|can you|could you|would you|will you)\s+)*")
_N = r"(?:\s+(?:the\s+)?(?:music|song|track|one|playback|it))?"
_WANT = r"(?:i want to|i wanna|i'd like to|let's|lets)\s+"
# "listen to"/"hear" also start ordinary sentences ("listen to me", "I want to hear your opinion"), so skip those objects
_EAR = r"(?:(?:" + _WANT + r")?listen to|" + _WANT + r"hear)\s+(?!(?:me|you|your|my|this|that|what|how|why|a|an|about|more)\b)"
_VERB = r"(?:(?:play|put on)\s+|" + _EAR + r")"
_q = lambda s: re.sub(r"^the\s+", "", s)   # "play the beatles" -> "beatles"
_THIS = r"(?:this|that|the)(?:\s+(?:song|track|one|tune))?"
_RULES = [
    (r"i(?: really)? (?:love|like) " + _THIS + r"|(?:i )?love (?:this|that)(?: song| track| one)?|(?:this|that) (?:song|one) is (?:great|amazing|beautiful|so good)"
     r"|(?:save|star|favou?rite) " + _THIS + r"(?: (?:to|in) (?:my )?favou?rites)?", lambda m: {"cmd": "love"}),
    (r"i (?:don'?t|do not|really don'?t) like " + _THIS + r"|i hate " + _THIS + r"|(?:never|don'?t) play " + _THIS + r" again|not (?:this|that) (?:song|one) again",
     lambda m: {"cmd": "dislike"}),
    (r"(?:(?:play|start|turn on|put on)\s+)?(?:the\s+)?(?:radio(?:\s+(?:" + _NAMES + r"))?|(?:" + _NAMES + r")\s+radio)"
     r"|(?:play\s+)?(?:something|more|more songs|songs|music) like (?:this|that)(?:\s+(?:song|track|one))?",
     lambda m: {"cmd": "radio"}),
    (r"(?:(?:play|start|turn on|put on)\s+)?(?:the\s+)?radio (?:like|of|for|with|from)\s+(.+?)|(?:play|start)\s+(?:a\s+)?(.+?)\s+radio"
     r"|play (?:something|songs|music|more) like\s+(.+?)", lambda m: {"cmd": "radio", "query": _q(m.group(1) or m.group(2) or m.group(3))}),
    (r"(?:play|shuffle|put on)\s+(?:my\s+|the\s+)?(?:favou?rites?|favou?rite (?:songs|music|tracks)|loved songs|liked songs)",
     lambda m: {"cmd": "favourites"}),
    # "turn off / switch off the music" (and Whisper's "tur on"): said a lot, and the model took up to 40 s on them
    (r"(?:pause|stop)(?:\s+the)?" + _N + r"|be quiet|silence"
     r"|(?:just\s+)?(?:turn|tur|switch|shut)\s+off\s+(?:the\s+)?(?:current\s+)?(?:music|song)|(?:turn|tur|switch|shut)\s+(?:it|the music)\s+off",
     lambda m: {"cmd": "pause"}),
    (r"(?:resume|continue|unpause|keep playing)(?:\s+the)?" + _N + r"(?:\s+playing)?", lambda m: {"cmd": "resume"}),
    (r"play|" + _VERB + r"(?:some |me some )?(?:music|something|anything)"
     r"|(?:turn|tur|tune|switch)\s+on\s+(?:the\s+|some\s+)?music|(?:turn|tune|switch)\s+the\s+music\s+on"   # (tune: Whisper's "turn")
     r"|sing\s+(?:me\s+)?(?:some\s+)?music"
     r"|(?:just\s+)?(?:put|play)(?:\s+on)?\s+(?:any|some)\s+(?:music|songs?|thing)", lambda m: {"cmd": "playany"}),
    (r"(?:the\s+)?(?:next|skip)(?:\s+(?:this|the))?" + _N + r"|play(?:\s+the)?\s+next(?:\s+(?:song|track|one))?"
     r"|(?:put|switch to|go to|change to|skip to)(?:\s+on)?(?:\s+the)?\s+next(?:\s+(?:song|track|one))?"
     r"|(?:switch|change)\s+(?:the\s+)?(?:song|track)|(?:(?:put on|put|play)\s+)?(?:another|a different)\s+(?:song|track|one)", lambda m: {"cmd": "next"}),
    (r"(?:previous|prev|go back|back)(?:\s+(?:a|the))?" + _N + r"|(?:play|go back to|back to)(?:\s+the)?\s+(?:previous|last)(?:\s+(?:song|track|one))?|(?:the\s+)?last song",
     lambda m: {"cmd": "prev"}),
    (r"(?:volume up|louder|turn (?:it|the volume|the music) up|turn up the (?:volume|music)|raise the volume)(?:\s+a\s+(?:bit|little))?",
     lambda m: {"cmd": "volume", "delta": 15}),
    (r"(?:volume down|quieter|softer|turn (?:it|the volume|the music) down|turn down the (?:volume|music)|lower the volume)(?:\s+a\s+(?:bit|little))?",
     lambda m: {"cmd": "volume", "delta": -15}),
    (r"(?:set\s+)?(?:the\s+)?volume\s+(?:to\s+|at\s+)?(\d{1,3})\s*(?:%|percent)?|turn (?:it|the volume) to (\d{1,3})\s*(?:%|percent)?",
     lambda m: {"cmd": "volume", "value": int(m.group(1) or m.group(2))}),
    (r"mute(?:\s+the music)?", lambda m: {"cmd": "volume", "value": 0}),
    (r"what(?:'s| is)\s+(?:playing|this song|this|the song|on)(?:\s+(?:right\s+)?now)?|(?:what|which) song is (?:this|playing)"
     r"|who(?:'s| is)\s+(?:singing|playing)(?:\s+this)?|(?:what's the )?name of (?:this|the) song", lambda m: {"cmd": "now"}),
    (r"shuffle(?:\s+(?:my|the|all)\s+(?:music|library|songs))?|" + _VERB + r"(?:some |me some )?(?:something\s+)?random(?:\s+(?:music|songs|stuff))?",
     lambda m: {"cmd": "shuffle"}),
    (r"shuffle\s+(?:some\s+)?(.+?)(?:\s+music)?", lambda m: {"cmd": "shuffle", "query": _q(m.group(1)), "genre_first": True}),
    (_VERB + r"(?:me\s+)?some\s+(.+?)(?:\s+music)?", lambda m: {"cmd": "play", "query": _q(m.group(1)), "genre_first": True}),
    (_VERB + r"(?:me\s+)?(.+?)", lambda m: {"cmd": "play", "query": _q(m.group(1))}),
]
_RULES = [(re.compile(p), f) for p, f in _RULES]

def parse(text):
    """Chat/voice text -> command kwargs, or None if it isn't a music command (only whole-message matches)."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if len(t) > 120: return None
    t = _PRE.sub("", t)
    t = re.sub(r"[\s.!?,]+$", "", t)
    t = re.sub(r",?\s+please$", "", t).strip()
    for rx, f in _RULES:
        m = rx.fullmatch(t)
        if m: return f(m)
    return None
