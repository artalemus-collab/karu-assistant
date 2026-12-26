"""Karu Music's player (https://github.com/artalemus-collab/karu-music) when it's installed next to Karu, else a stand-in.

`import music` gives the real module when config.py found it. Without it this file is what you get: nothing plays, a
request for music is answered "Karu Music isn't installed", and the rest of Karu works as always.
"""
import importlib.util, os, re, sys, threading
import config

if config.MUSIC_DIR:
    _spec = importlib.util.spec_from_file_location(__name__, os.path.join(config.MUSIC_DIR, "music.py"))
    _real = importlib.util.module_from_spec(_spec)
    sys.modules[__name__] = _real   # (Python hands out what stands here once this file has run)
    _spec.loader.exec_module(_real)
else:
    from fastapi import APIRouter, Depends
    import users

    class NavidromeError(Exception): pass

    WHY = "Karu Music isn't installed"
    protected, public = APIRouter(), APIRouter()
    L, MAX_PLAYLIST = threading.Lock(), 500
    S = {"queue": [], "index": -1, "playing": False, "volume": 60, "rev": 0, "seq": 0}
    PROFILE = __import__("contextvars").ContextVar("music_profile", default="")

    def _norm(s): return re.sub(r"^the ", "", re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip())
    def player_online(): return False
    def taste_of(me): return ""

    def state():
        return {"boot": "", "rev": 0, "qid": "", "seq": 0, "index": -1, "count": 0, "playing": False, "volume": 60, "player_online": False,
                "source": "", "source_kind": "", "track": None, "next": [], "upnext": []}

    def __getattr__(name):   # everything else: a function that says so (the callers know NavidromeError)
        if name.startswith("__"): raise AttributeError(name)
        def missing(*a, **k): raise NavidromeError(WHY)
        return missing

    @protected.get("/music/state")
    def _state(me: dict = Depends(users.member)): return state()
