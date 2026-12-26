"""Share links for the owner's drive: a link to one file that anyone can open until it expires (or the owner revokes it).

Only the links are public: Tailscale Funnel forwards https://<your-server>.ts.net/s/... (and nothing else of Karu)
to the public routes here. The drive itself, Filebrowser's login and the rest of Karu stay on the tailnet.

The links: ~/karu/data/shares.json {token: {"path", "name", "size", "made", "expires", "downloads", "by"}}, tokens
of 128 random bits. An expired link is forgotten the next time the list is read. The file is read from ~/drive at the
moment it is downloaded (a file moved or deleted since -> "no longer there").

Safety on the public side: the Funnel address is also Home Assistant's, so nothing shared may run in that origin --
every response carries a sandbox CSP and nosniff, and files open inline only when they are pictures, video, audio or PDF.

    POST   /phone/files/share          {"path", "hours"} -> {"token", "url", "name", "expires"}   (protected)
    GET    /phone/files/shares         {"shares": [{"token", "url", "name", "path", "size", "made", "expires", "downloads"}]}
    DELETE /phone/files/shares/{token} revoke
    GET    /shares                     the laptop page (public shell; it asks for the token like /karuhealth)
    GET    /s/{token}                  the public page: name, size, until when, Download (and a preview for pictures)
    GET    /s/{token}/file[?view=1]    the file itself
"""
import html, json, mimetypes, os, re, secrets, threading, time
import config
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException, Depends
import users, drive
from fastapi.responses import FileResponse, HTMLResponse

FILE = config.data("shares.json")
DRIVE = os.path.realpath(config.path("drive"))
PUBLIC = config.PUBLIC_URL
TZ = config.TZ
MAX_HOURS = 24 * 30
TOKEN = re.compile(r"^[A-Za-z0-9_-]{20,40}$")
INLINE = ("image/", "video/", "audio/", "application/pdf")
SAFE = {"Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow",
        "Cache-Control": "private, no-store"}
router = APIRouter()      # any user's token (users.member): each sees and revokes only the links they made
public = APIRouter()      # /s/... (through Funnel) and the /shares page shell
_lock = threading.Lock()


def _load():
    try:
        with open(FILE, encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def _save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, FILE)


def _live():
    """The links that haven't expired; expired ones are dropped from the file."""
    with _lock:
        d, now = _load(), time.time()
        live = {k: v for k, v in d.items() if v.get("expires", 0) > now}
        if len(live) != len(d): _save(live)
        return live


def _disk(path):
    """A drive path ("/Documents/a.pdf") -> the real file under ~/drive, or None (never anything outside it)."""
    p = os.path.realpath(os.path.join(DRIVE, str(path or "").lstrip("/")))
    return p if p.startswith(DRIVE + os.sep) and os.path.isfile(p) else None


def when(ts):
    """A Unix time -> "Sat 21 Nov, 18:30" in home time."""
    return datetime.fromtimestamp(ts, TZ).strftime("%a %-d %b, %H:%M")


def size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB": return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def url(token): return f"{PUBLIC}/s/{token}"


def make(path, hours, by="owner", who="owner"):
    """Makes a link to one drive file for `hours` (1 h .. 30 days), for user `who`, who must be allowed to read it
    (drive.py). Raises HTTPException when it can't."""
    try: hours = float(hours)
    except (TypeError, ValueError): raise HTTPException(400, "hours must be a number")
    if not 0 < hours <= MAX_HOURS: raise HTTPException(400, "a link lasts from an hour to 30 days")
    hours = max(hours, 1.0)
    disk = _disk(path)
    if not disk or not drive.can_read(who, "/" + os.path.relpath(disk, DRIVE).replace(os.sep, "/")):
        raise HTTPException(404, "no such file in the drive (folders can't be shared)")
    token, now = secrets.token_urlsafe(16), time.time()
    rel = "/" + os.path.relpath(disk, DRIVE).replace(os.sep, "/")
    s = {"path": rel, "name": os.path.basename(disk), "size": os.path.getsize(disk), "made": int(now),
         "expires": int(now + hours * 3600), "downloads": 0, "by": str(by)[:20], "owner": who}
    with _lock:
        d = _load(); d[token] = s; _save(d)
    return {"token": token, "url": url(token), "name": s["name"], "expires": s["expires"], "until": when(s["expires"])}


def _owner(s): return s.get("owner") or "owner"   # (links from before users were the owner's)


@router.post("/phone/files/share")
def share(body: dict, me: dict = Depends(users.member)):
    return make(body.get("path"), body.get("hours", 24), body.get("by") or me["id"], who=me["id"])


@router.get("/phone/files/shares")
def shares(me: dict = Depends(users.member)):
    out = [{"token": k, "url": url(k), **{f: v.get(f) for f in ("name", "path", "size", "made", "expires", "downloads")},
            "until": when(v["expires"])} for k, v in _live().items() if _owner(v) == me["id"]]
    out.sort(key=lambda x: -x["made"])
    return {"shares": out}


@router.delete("/phone/files/shares/{token}")
def revoke(token: str, me: dict = Depends(users.member)):
    with _lock:
        d = _load()
        if token not in d or _owner(d[token]) != me["id"]: raise HTTPException(404, "no such link")
        d.pop(token)
        _save(d)
    return {"ok": True}


# ---------------- the public side ----------------

def _get(token):
    s = _live().get(token) if TOKEN.match(token or "") else None
    disk = _disk(s["path"]) if s else None
    return s, disk


PAGE = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<meta name=robots content="noindex,nofollow"><title>{title}</title>
<style>:root{{color-scheme:light dark;--bg:#f6f5f2;--card:#fff;--ink:#1d1d1b;--mute:#6b6a66;--acc:#2f6f5e;--line:#e3e1dc}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161615;--card:#1f1f1d;--ink:#ecebe7;--mute:#9d9b95;--acc:#6cc2a8;--line:#33322f}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;display:grid;place-items:center;min-height:100vh}}
main{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:28px 24px;margin:16px;max-width:520px;width:calc(100% - 32px);box-sizing:border-box}}
.k{{font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--mute)}}h1{{font-size:20px;margin:6px 0 4px;overflow-wrap:anywhere}}
p{{color:var(--mute);margin:0 0 20px}}a.b{{display:inline-block;background:var(--acc);color:var(--card);text-decoration:none;padding:11px 20px;border-radius:9px;font-weight:600}}
img,video{{max-width:100%;border-radius:8px;margin:0 0 18px;display:block}}audio{{width:100%;margin:0 0 18px}}</style>
<main><div class=k>Shared from Karu's drive</div>{body}</main></html>"""


def _page(title, body, code=200):
    # the page itself may start a download (a plain sandbox would block the Download button); still no scripts
    h = {**SAFE, "Content-Security-Policy": SAFE["Content-Security-Policy"].replace("sandbox;", "sandbox allow-downloads;")}
    return HTMLResponse(PAGE.format(title=html.escape(title), body=body), status_code=code, headers=h)


@public.get("/s/{token}", response_class=HTMLResponse)
def landing(token: str):
    s, disk = _get(token)
    if not s: return _page("Link expired", "<h1>This link has expired</h1><p>Or it never existed. Ask for a new one.</p>", 404)
    if not disk: return _page("File gone", "<h1>That file is no longer there</h1><p>Ask for a new link.</p>", 410)
    name, kind = s["name"], mimetypes.guess_type(s["name"])[0] or ""
    src = f"/s/{token}/file?view=1"
    preview = (f"<img src='{src}' alt=''>" if kind.startswith("image/") else f"<video src='{src}' controls preload=metadata></video>"
               if kind.startswith("video/") else f"<audio src='{src}' controls preload=metadata></audio>" if kind.startswith("audio/") else "")
    body = (f"<h1>{html.escape(name)}</h1><p>{size(os.path.getsize(disk))} · available until {when(s['expires'])} ({config.TZ_NAME})</p>"
            f"{preview}<a class=b href='/s/{token}/file'>Download</a>")
    return _page(name, body)


@public.get("/s/{token}/file")
def download(token: str, view: int = 0):
    s, disk = _get(token)
    if not s or not disk: raise HTTPException(404, "this link has expired")
    kind = mimetypes.guess_type(s["name"])[0] or "application/octet-stream"
    inline = bool(view) and kind.startswith(INLINE)
    if not view:
        with _lock:
            d = _load()
            if token in d: d[token]["downloads"] = d[token].get("downloads", 0) + 1; _save(d)
    disp = ("inline" if inline else "attachment") + "; filename*=utf-8''" + quote(s["name"])
    return FileResponse(disk, media_type=kind if inline else "application/octet-stream", headers={**SAFE, "Content-Disposition": disp})


@public.get("/shares", response_class=HTMLResponse)
def shares_page():
    with open(config.code("shares.html"), encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers={"Cache-Control": "no-cache"})
