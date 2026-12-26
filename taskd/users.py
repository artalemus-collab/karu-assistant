"""Karu's users: the owner, the partner and Home (the dashboard). Who is calling comes from the token alone, never from a header the
client chooses.

- the owner's token is Karu's own (data/token, unchanged). The partner's and Home's are made here (POST /users/{id}/token, the owner
  only) and kept only as sha256 hashes in data/users.json (0600); the token itself is shown once.
- the owner and the partner are equals: neither sees the other's private things. The owner only manages the tokens.
- Everything a user owns (a file, a memory, an album, the health reports) has one of three share levels:
      private  only the owner
      home     the owner + Home (the dashboard)
      all      the owner, the partner and Home
  Things Home owns are seen by everyone. can_see() is the one place that rule lives; features call it.

Routes keep `api.auth` (Alex's token only) until the step that makes them user-aware switches them to `member`, so a
new token reaches nothing it shouldn't.

    GET  /users/me                    (any user's token) {"id", "name"}
    GET  /users                       (the owner) the three users and whether each has a token
    POST /users/{id}/token            (the owner) a new token for partner or home -> {"token"} (shown once; the old one stops)
    DELETE /users/{id}/token          (the owner) switch that user's token off
    POST /users/{id}/pair             (the owner) a 6-digit pairing code for partner or home, valid 10 minutes, once -> {"code", "until"}
    POST /users/pair  {"code"}        (no token: the dashboard or the iPhone) -> {"id", "name", "token"}: a new token for
                                      that user (their old one stops). 5 wrong codes in 10 minutes and pairing waits.
    GET  /users/page                  the owner's page for it (asks for his token, like /karuhealth)
"""
import os, json, hashlib, secrets, threading, time, contextvars
import config
from fastapi import APIRouter, Header, HTTPException, Depends, Request
from fastapi.responses import HTMLResponse

USERS = {"owner": config.OWNER, "partner": config.PARTNER, "home": "Home"}
OWNER = "owner"
SHARES = ("private", "home", "all")
FILE = config.data("users.json")
TOKEN_FILE = config.data("token")
_lock = threading.Lock()


def _hash(tok): return hashlib.sha256(tok.encode()).hexdigest()


def _owner_token():
    with open(TOKEN_FILE) as f: return f.read().strip()


def _load():
    try:
        with open(FILE) as f: return json.load(f)
    except (FileNotFoundError, ValueError): return {}


def _save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f, indent=1)
    os.chmod(tmp, 0o600); os.replace(tmp, FILE)


def from_token(tok):
    """The user id behind a token ("owner", "partner", "home"), or None."""
    tok = (tok or "").strip()
    if not tok: return None
    if secrets.compare_digest(tok, _owner_token()): return OWNER
    h = _hash(tok)
    for uid, u in _load().items():
        if uid in USERS and uid != OWNER and u.get("hash") and secrets.compare_digest(h, u["hash"]): return uid
    return None


def who(x_token="", authorization=""):
    """from_token() for a route's X-Token / Authorization values (a route called directly gets "" for both)."""
    x = x_token if isinstance(x_token, str) else ""
    a = authorization if isinstance(authorization, str) else ""
    return from_token(x or a.removeprefix("Bearer "))


# Who this turn is for, along the whole voice/chat pipeline (intent, brain, converse): set where a turn starts (api.chat_send),
# carried into the threads it starts (thread()). Nothing said yet / no identity (Telegram, automations) = Home.
SPEAKER = contextvars.ContextVar("karu_speaker", default="home")
def speaker(): return SPEAKER.get()


def thread(target, *args, name=None):
    """A daemon thread that keeps the current turn's speaker (a plain Thread starts with none)."""
    ctx = contextvars.copy_context()
    t = threading.Thread(target=ctx.run, args=(target, *args), daemon=True, name=name); t.start(); return t


def can_see(viewer, owner, share="private"):
    """May `viewer` see a thing `owner` owns at share level `share`? Unknown levels count as private."""
    if viewer not in USERS: return False
    if viewer == owner or owner == "home" or share == "all": return True
    return share == "home" and viewer == "home"


def visible(viewer, items, owner_key="owner", share_key="share"):
    """The dicts of `items` that `viewer` may see."""
    return [i for i in items if can_see(viewer, i.get(owner_key), i.get(share_key) or "private")]


# ---------------- who is connected: each user's last request (in memory, since the server started) ----------------
ONLINE_S = 120   # a request in the last 2 minutes = connected now (the apps and the dashboard poll more often than that)
_seen = {}       # user id -> {"at", "device", "ip"}


def _device(ua):
    ua = ua or ""
    if "Dalvik" in ua or "okhttp" in ua: return "Android app"
    if "CFNetwork" in ua or "Darwin" in ua: return "iPhone app"
    if "iPhone" in ua or "iPad" in ua: return "iPhone browser"
    if "Android" in ua: return "Android browser"
    if "Mozilla" in ua: return "browser"
    return "other"


def seen(uid, request=None):
    """Note that `uid` just made a request (from api.auth and member)."""
    if uid not in USERS: return
    d = _device(request.headers.get("user-agent") if request is not None else "")
    _seen[uid] = {"at": time.time(), "device": d, "ip": (request.client.host if request is not None and request.client else "")}


def presence(uid):
    s = _seen.get(uid)
    if not s: return {"online": False, "last_seen": None, "device": None}
    return {"online": time.time() - s["at"] < ONLINE_S, "last_seen": int(s["at"]), "device": s["device"], "ip": s["ip"]}


# ---------------- FastAPI dependencies ----------------
def member(request: Request, authorization: str = Header(""), x_token: str = Header("")):
    """Any of the three users' tokens -> {"id", "name"}; 401 otherwise. Declare it on a route that needs to know who."""
    uid = from_token(x_token or authorization.removeprefix("Bearer "))
    if not uid: raise HTTPException(401, "bad token")
    seen(uid, request)
    return {"id": uid, "name": USERS[uid]}


def owner_only(me: dict = Depends(member)):
    if me["id"] != OWNER: raise HTTPException(403, f"only {config.OWNER} can do that")
    return me


# ---------------- pairing: a device gets its own token without anyone copying it ----------------
PAIR_S = 600
_pairs = {}                    # code -> (user id, expires)
_wrong = []                    # times of wrong codes (all of them: a code is only 6 digits)


def pair_code(uid):
    if uid not in USERS or uid == OWNER: raise HTTPException(400, f"pairing is for {config.PARTNER}'s and Home's devices")
    now = time.time()
    with _lock:
        for c in [c for c, (u, exp) in _pairs.items() if exp < now or u == uid]: _pairs.pop(c, None)   # (one live code per user)
        code = f"{secrets.randbelow(10**6):06d}"
        while code in _pairs: code = f"{secrets.randbelow(10**6):06d}"
        _pairs[code] = (uid, now + PAIR_S)
    return {"id": uid, "code": code, "until": int(now + PAIR_S)}


def pair(code):
    now = time.time()
    code = str(code or "").strip().replace(" ", "")
    with _lock:
        _wrong[:] = [t for t in _wrong if t > now - PAIR_S]
        if len(_wrong) >= 5: raise HTTPException(429, "too many wrong codes: wait a few minutes and make a new one")
        uid, exp = _pairs.pop(code, (None, 0))
        if not uid or exp < now:
            _wrong.append(now); raise HTTPException(400, "that code isn't right or has expired")
    tok = secrets.token_urlsafe(24)
    with _lock:
        d = _load(); d[uid] = {"hash": _hash(tok), "created": int(now), "paired": int(now)}; _save(d)
    return {"id": uid, "name": USERS[uid], "token": tok}


# ---------------- routes ----------------
router = APIRouter()


@router.post("/users/pair")
def users_pair(body: dict):
    return pair((body or {}).get("code"))


@router.post("/users/{uid}/pair")
def users_pair_code(uid: str, me: dict = Depends(owner_only)):
    return pair_code(uid)


@router.get("/users/page", response_class=HTMLResponse)
def users_page():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.html"), encoding="utf-8") as f:
        return HTMLResponse(f.read().replace("__HOME_JSON__", json.dumps(config.page()).replace("<", "\\u003c")), headers={"Cache-Control": "no-cache"})


@router.get("/users/me")
def users_me(me: dict = Depends(member)):
    return me


@router.get("/users")
def users_list(me: dict = Depends(owner_only)):
    d = _load()
    return [{"id": i, "name": n, "has_token": i == OWNER or bool(d.get(i, {}).get("hash")),
             "created": d.get(i, {}).get("created"), "paired": d.get(i, {}).get("paired"), **presence(i)} for i, n in USERS.items()]


@router.post("/users/{uid}/token")
def users_new_token(uid: str, me: dict = Depends(owner_only)):
    if uid not in USERS: raise HTTPException(404, "no such user")
    if uid == OWNER: raise HTTPException(400, f"{config.OWNER}'s token is Karu's own (data/token)")
    tok = secrets.token_urlsafe(24)
    with _lock:
        d = _load(); d[uid] = {"hash": _hash(tok), "created": int(time.time())}; _save(d)
    return {"id": uid, "token": tok}


@router.delete("/users/{uid}/token")
def users_drop_token(uid: str, me: dict = Depends(owner_only)):
    if uid not in USERS or uid == OWNER: raise HTTPException(400, "can't switch that one off")
    with _lock:
        d = _load(); d.pop(uid, None); _save(d)
    return {"ok": True}
