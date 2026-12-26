"""YouTube browser: search videos and playlists, list a playlist's items, and resolve a pasted YouTube
link -- metadata only, never downloads or saves any media. Also the small per-automation "song choice" store
that morning_greeting.py / welcome_home.py read through ctx.music.play_choice().

Video search reuses nav.py's existing DuckDuckGo-based videos() (no API key, nothing new). Playlists have no
API-key-free equivalent to enumerate, so those (and a pasted playlist link) go through yt-dlp, metadata only
(extract_flat, skip_download) -- never yt-dlp's own downloader. Resolving a single pasted video link uses
YouTube's public oEmbed endpoint instead (no yt-dlp needed, official, no key).

Playback itself happens on the dashboard (youtube-nocookie.com iframe + postMessage), not here; see dashx.js
and youtube.js. ctx.dashboard.play_youtube() reaches it by POSTing a "youtube" event, same as "say" or "camera".

Token-authenticated like the other routers (see api.py)."""
import os, re, json, time, threading, urllib.parse
import config
import httpx
from fastapi import APIRouter, HTTPException
import nav

router = APIRouter()

# ---------------- caching + rate limiting (yt-dlp hits real youtube.com pages) ----------------
CACHE_TTL = 180            # a few minutes
MIN_GAP = 1.5              # seconds between underlying yt-dlp/oEmbed calls, serialised across all requests
MAX_PER_MINUTE = 20        # hard cap regardless of gap, so a burst of distinct queries still can't hammer it

_cache, _cl = {}, threading.Lock()
_calls, _rl = [], threading.Lock()
_last_call = [0.0]

class YTError(Exception):
    """A readable, safe-to-show message; never a raw exception or traceback."""

def _throttle():
    now = time.time()
    with _rl:
        _calls[:] = [t for t in _calls if now - t < 60]
        if len(_calls) >= MAX_PER_MINUTE:
            raise YTError("Too many YouTube lookups in the last minute; try again shortly.")
        _calls.append(now)
    with _cl:
        wait = MIN_GAP - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    with _cl:
        _last_call[0] = time.time()

def _cached(key, fn):
    with _cl:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
    _throttle()
    val = fn()
    with _cl:
        _cache[key] = (time.time(), val)
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:-80]:
            _cache.pop(k)
    return val

# ---------------- yt-dlp (metadata only: skip_download, flat extraction) ----------------
def _ydl(**extra):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
             "socket_timeout": 10, "noplaylist": False}
    opts.update(extra)
    return yt_dlp.YoutubeDL(opts)

def _extract(url, **extra):
    try:
        with _ydl(**extra) as y:
            return y.extract_info(url, download=False)
    except YTError:
        raise
    except Exception as e:
        raise YTError(f"YouTube lookup failed ({type(e).__name__})") from None

PLAYLIST_SEARCH_PARAM = "EgIQAw%3D%3D"   # YouTube's own "Playlist" results-type filter (sp=), publicly used by every YT client
VIDEO_URL_RE = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})")
PLAYLIST_ID_RE = re.compile(r"[A-Za-z0-9_-]{2,64}")

def _thumb_from_video(vid):
    return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else None

def _playlist_item(e):
    return {"id": e.get("id"), "title": e.get("title") or "?", "channel": e.get("channel") or e.get("uploader") or "",
            "duration": _fmt_duration(e.get("duration")), "thumbnail": _thumb_from_video(e.get("id"))}

def _fmt_duration(s):
    if not isinstance(s, (int, float)) or s <= 0:
        return None
    s = int(s)
    h, m, s = s // 3600, (s % 3600) // 60, s % 60
    return (f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}")

def search_videos(query, n=12):
    """Reuses nav.py's existing (DuckDuckGo-based, no API key) YouTube video search."""
    return _cached(("v", query.strip().lower(), n), lambda: nav.videos(query, n))

def search_playlists(query, n=12):
    """yt-dlp over a YouTube search-results page filtered to playlists (metadata only)."""
    q = (query or "").strip()
    if not q:
        return []
    def go():
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q) + "&sp=" + PLAYLIST_SEARCH_PARAM
        info = _extract(url)
        out = []
        for e in (info or {}).get("entries") or []:
            pid = e.get("id")
            if not pid or not PLAYLIST_ID_RE.fullmatch(pid):
                continue
            out.append({"id": pid, "title": e.get("title") or "?", "channel": e.get("channel") or e.get("uploader") or "",
                        "thumbnail": None, "item_count": e.get("playlist_count")})
            if len(out) >= n:
                break
        return out
    return _cached(("p", q.lower(), n), go)

def playlist_items(playlist_id, n=50):
    """A playlist's videos, in order (metadata only). -> (title, [item, ...])."""
    if not PLAYLIST_ID_RE.fullmatch(playlist_id or ""):
        raise YTError("That doesn't look like a YouTube playlist id.")
    def go():
        info = _extract(f"https://www.youtube.com/playlist?list={playlist_id}", playlistend=n)
        entries = [_playlist_item(e) for e in (info or {}).get("entries") or [] if e.get("id")]
        return {"title": (info or {}).get("title") or "Playlist", "items": entries[:n]}
    return _cached(("pi", playlist_id, n), go)

def resolve_url(url):
    """A pasted YouTube link (video or playlist) -> {"kind": "video"|"playlist", id, title, thumbnail}."""
    u = (url or "").strip()
    if not u:
        raise YTError("Paste a YouTube link first.")
    try:
        parts = urllib.parse.urlsplit(u if "//" in u else "https://" + u)
    except ValueError:
        raise YTError("That doesn't look like a URL.")
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.")
    if host not in ("youtube.com", "youtube-nocookie.com", "youtu.be"):
        raise YTError("That isn't a YouTube link.")
    qs = urllib.parse.parse_qs(parts.query)
    is_playlist_page = parts.path.rstrip("/") == "/playlist" and "list" in qs
    vm = VIDEO_URL_RE.search(u)
    if not is_playlist_page and vm:
        return _cached(("rv", vm.group(1)), lambda: _resolve_video(vm.group(1)))
    pid = (qs.get("list") or [None])[0]
    if pid and PLAYLIST_ID_RE.fullmatch(pid):
        return _cached(("rp", pid), lambda: _resolve_playlist(pid))
    raise YTError("Couldn't find a video or playlist in that link.")

def _resolve_video(vid):
    def go():
        try:
            r = httpx.get("https://www.youtube.com/oembed", params={"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"}, timeout=10)
            if r.status_code == 404:
                raise YTError("That video doesn't exist or is private.")
            r.raise_for_status()
            d = r.json()
        except YTError:
            raise
        except httpx.HTTPError:
            raise YTError("Couldn't reach YouTube to resolve that link.") from None
        return {"kind": "video", "id": vid, "title": d.get("title") or "Video", "channel": d.get("author_name") or "",
                "thumbnail": d.get("thumbnail_url") or _thumb_from_video(vid)}
    _throttle()
    return go()

def _resolve_playlist(pid):
    info = playlist_items(pid, n=1)
    first = (info["items"] or [{}])[0]
    return {"kind": "playlist", "id": pid, "title": info["title"], "thumbnail": first.get("thumbnail")}

# ---------------- per-automation media choice (data/automation_media.json) ----------------
MEDIA_FILE = config.data("automation_media.json")
_ml = threading.Lock()
KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,40}")   # same shape as an automation id (README: lowercase, digits, _)

def _read_media():
    with _ml:
        try:
            with open(MEDIA_FILE) as f:
                d = json.load(f)
        except FileNotFoundError:
            return {}
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

def _write_media(d):
    with _ml:
        tmp = MEDIA_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, MEDIA_FILE)

def get_choice(key):
    """-> the saved choice for `key` (a dict) or None. Never raises."""
    return _read_media().get(key) if KEY_RE.fullmatch(key or "") else None

def set_choice(key, video_id=None, playlist_id=None, title=""):
    """Validate and save a YouTube choice for `key`. Raises YTError on anything invalid."""
    if not KEY_RE.fullmatch(key or ""):
        raise YTError("Bad automation name.")
    vid = (video_id or "").strip() or None
    pid = (playlist_id or "").strip() or None
    if vid and not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        raise YTError("That doesn't look like a YouTube video id.")
    if pid and not PLAYLIST_ID_RE.fullmatch(pid):
        raise YTError("That doesn't look like a YouTube playlist id.")
    if not vid and not pid:
        raise YTError("Need a video or a playlist to save.")
    entry = {"source": "youtube", "video_id": vid, "playlist_id": pid, "title": str(title or "")[:200],
              "set_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    d = _read_media(); d[key] = entry; _write_media(d)
    return entry

def clear_choice(key):
    if not KEY_RE.fullmatch(key or ""):
        raise YTError("Bad automation name.")
    d = _read_media()
    d.pop(key, None)
    _write_media(d)

# ---------------- routes ----------------
@router.get("/youtube/search")
def yt_search(q: str, kind: str = "video", n: int = 12):
    q = (q or "").strip()[:200]
    if not q:
        raise HTTPException(400, "q is required")
    n = max(1, min(25, n))
    try:
        if kind == "playlist":
            return {"kind": "playlist", "results": search_playlists(q, n)}
        return {"kind": "video", "results": search_videos(q, n)}
    except YTError as e:
        raise HTTPException(502, str(e))

@router.get("/youtube/playlist/{playlist_id}")
def yt_playlist(playlist_id: str, n: int = 50):
    try:
        return playlist_items(playlist_id, max(1, min(100, n)))
    except YTError as e:
        raise HTTPException(400 if "doesn't look like" in str(e) else 502, str(e))

@router.get("/youtube/resolve")
def yt_resolve(url: str):
    try:
        return resolve_url(url)
    except YTError as e:
        raise HTTPException(400, str(e))

@router.get("/youtube/media")
def yt_media():
    return _read_media()

@router.get("/youtube/media/{key}")
def yt_media_get(key: str):
    """What ctx.music.play_choice() reads: the saved choice for `key`, or {"choice": null}."""
    return {"choice": get_choice(key)}

@router.post("/youtube/media/{key}")
def yt_media_set(key: str, body: dict):
    try:
        return set_choice(key, body.get("video_id"), body.get("playlist_id"), body.get("title", ""))
    except YTError as e:
        raise HTTPException(400, str(e))

@router.delete("/youtube/media/{key}")
def yt_media_clear(key: str):
    try:
        clear_choice(key)
    except YTError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}

@router.post("/youtube/media/{key}/preview")
def yt_media_preview(key: str):
    """Plays the saved choice right now, for real -- the "Preview" button."""
    c = get_choice(key)
    if not c or c.get("source") != "youtube":
        raise HTTPException(404, "No saved choice for " + key)
    import inbox
    inbox.push("youtube", {"cmd": "play", "video_id": c.get("video_id"), "playlist_id": c.get("playlist_id")})
    return {"ok": True, "choice": c}
