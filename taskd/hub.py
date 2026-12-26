"""The phone app's other screens (Photos, Home, Music, Calendar, Files), all through Karu so the app only needs Karu's token.

Photos: Immich (127.0.0.1:2283), per user: each person's own Immich API key, handed over once from their app (POST
/phone/photos/key, stored in ~/karu/data/immich.json); the dashboard sees the albums shared with Home (photos_router). Names of people Immich knows pick their photos ("Robin", "The owner and the partner"); the rest is
Immich's own smart search (CLIP): "beach at sunset", "The partner at the beach".
    GET  /phone/photos?q=&next=           {"items": [{"id", "type", "taken", "city"}], "next"}   newest first without q
    GET  /phone/photos/img/{id}?size=thumbnail|preview
    GET  /phone/photos?album=             one album's photos
    GET  /phone/photos/albums             {"albums": [{"id", "name", "count", "cover", "owner", "owner_name", "mine", "share"}]}
    POST /phone/photos/albums/{id}/access {"share": "private"|"home"|"all"}  the owner's share button
Home: Home Assistant -- who's home, weather, sun, sensors, and lights/switches/fans/covers/scenes/scripts/media/climate by area.
    GET  /phone/home                      {"people", "weather", "sun", "sensors", "areas": [{"name", "entities": [{"id", "name", "domain", "state", "on", "detail"}]}]}
    POST /phone/home/toggle               {"id"}
Music: the app's own player streams Navidrome (the dashboard's player is music.py's, separate).
    GET  /phone/music/stream/{id}[?json=1] -> a short-lived signed /music/media URL ({"url"}, or a redirect)
    The rest is music.py's: /music/playlists, /music/playlists/{id}, /music/library/songs?q=, /music/library/starred.
Drive mode: the places the owner drives to often, in ~/karu/data/drive_places.json (not in the public APK, nor in git).
    GET  /phone/drive/places              {"places": [{"name", "lat", "lon"} or {"name", "q"}]}   most driven-to first
    POST /phone/drive/went                {"name", "q"?} -> counted; a new name said aloud ("the airport") is learned as {"name", "q"}
    GET  /phone/drive/music               {"say", "choices": [{"label", "q"} or {"label", "path"}]}   "what music?" and its tiles
    GET  /phone/drive/music/play?q=       {"say", "action": {"type": "play", "label", "tracks"} or null}
Calendar: GET /phone/calendar?days=   Karu's and the phone's events together (phone.merged_events).
Files: the drive, Filebrowser (127.0.0.1:8090, ~/server-stack/filebrowser) over plain files in ~/drive. Karu logs in
with ~/karu/data/filebrowser.json. Paths are drive paths like "/Alex/Documents/passport.pdf". Per user (drive.py):
/Alex, /Robin, /Home; each route takes any user's token and shows or changes only what that user may (files_router).
Every listed item also has {"owner", "owner_name", "share", "mine"}: the three-position share button (mine: theirs to move).
    POST /phone/files/access              {"path", "share": "private"|"home"|"all"}  the owner sets who sees it
    GET  /phone/files?path=/              {"path", "items": [{"name", "path", "dir", "size", "modified", "type"}]}   folders first
    GET  /phone/files/search?q=&path=/    {"items": [{"name", "path", "dir"}]}   by name, below path
    GET  /phone/files/raw?path=           the file (streamed)
    POST /phone/files/upload?path=&name=  raw body -> path/name, "name (2).ext" if taken; {"path", "name"}
    POST /phone/files/folder              {"path"} -> a new folder
"""
import json, mimetypes, os, posixpath, random, re, shutil, time
import config
from urllib.parse import quote
import httpx
from fastapi import APIRouter, HTTPException, Request, Depends
import users, drive
from fastapi.responses import RedirectResponse, Response, StreamingResponse

router = APIRouter()
def _owner(me: dict = Depends(users.member)):
    """Alex's own things in this router (his drive-mode places): the partner's and Home's tokens get 403."""
    if me["id"] != "owner": raise HTTPException(403, f"only {config.OWNER}'s Karu can do that")
    return me


files_router = APIRouter()   # the drive: no the owner-only dependency, each route checks its user (users.member, drive.py)
IMMICH = config.service("immich") + "/api"
IMMICH_FILE = config.data("immich.json")
UUID = re.compile(r"[0-9a-fA-F-]{36}")


# ---------------- photos (Immich) ----------------
# Per user (users.py). The owner and the partner each have their own Immich account; Karu uses each one's own API key (handed over
# once from their app: POST /phone/photos/key), so Immich itself keeps their photos apart. data/immich.json:
# {"keys": {"owner": ..., "partner": ...}, "ids": {"owner": <Immich user id>, ...}} (the old {"key"} was the owner's).
# Albums have the three-position share button (data/photo_shares.json {album id: {"owner", "share", "name"}}):
#   private  only its owner (Karu takes the other person off the album in Immich, if they were on it)
#   home     its owner + the dashboard (through Karu: Home has no Immich account and sees only such albums)
#   all      also shared in Immich with the other person, as a viewer (it shows in their Immich app too)
# Immich's partner sharing (a whole library shared with the other person) is Immich's own setting, apart from this.
photos_router = APIRouter()   # any user's token; each route checks it (users.member)
PHOTO_SHARES = config.data("photo_shares.json")


def _imm_conf():
    try:
        with open(IMMICH_FILE) as f: d = json.load(f)
    except (OSError, ValueError): d = {}
    keys = dict(d.get("keys") or {})
    if d.get("key") and "owner" not in keys: keys["owner"] = d["key"]
    return {"keys": keys, "ids": dict(d.get("ids") or {})}


def _write_private(path, obj):
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f: json.dump(obj, f)
    os.replace(path + ".tmp", path)


def _imm_ids():
    """{Karu user: Immich user id} for every stored key, asking Immich (once) for any not known yet (keys from before
    were stored without it)."""
    c = _imm_conf()
    missing = [w for w in c["keys"] if not c["ids"].get(w)]
    for w in missing:
        try:
            r = httpx.get(IMMICH + "/users/me", headers={"x-api-key": c["keys"][w]}, timeout=10)
            if r.status_code == 200: c["ids"][w] = r.json().get("id")
        except httpx.HTTPError: pass
    if missing and any(c["ids"].get(w) for w in missing): _write_private(IMMICH_FILE, c)
    return c["ids"]


def _immich_key(who="owner"):
    return _imm_conf()["keys"].get(who) or ""


def _immich(method, path, who="owner", **kw):
    key = _immich_key(who)
    if not key: raise HTTPException(409, "no Immich key yet")
    try: r = httpx.request(method, IMMICH + path, headers={"x-api-key": key}, timeout=30, **kw)
    except httpx.HTTPError: raise HTTPException(502, "Immich isn't answering")
    if r.status_code == 401: raise HTTPException(409, "Immich refused the key: make a new one")
    if r.status_code >= 400: raise HTTPException(502, f"Immich error {r.status_code}")
    return r


@photos_router.post("/phone/photos/key")
def photos_key(body: dict, me: dict = Depends(users.member)):
    """Your own Immich API key (made in Immich: Account settings > API keys)."""
    if me["id"] not in ("owner", "partner"): raise HTTPException(403, "the dashboard has no Immich account: it shows the albums shared with Home")
    key = str(body.get("key") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", key): raise HTTPException(400, "that doesn't look like an Immich API key")
    try: r = httpx.get(IMMICH + "/users/me", headers={"x-api-key": key}, timeout=10)
    except httpx.HTTPError: raise HTTPException(502, "Immich isn't answering")
    if r.status_code != 200: raise HTTPException(400, "Immich didn't accept that key")
    u = r.json()
    other = [w for w, i in _imm_ids().items() if i == u.get("id") and w != me["id"]]
    c = _imm_conf()
    if other: raise HTTPException(400, f"that key is {users.USERS[other[0]]}'s Immich account: make one in your own")
    c["keys"][me["id"]] = key; c["ids"][me["id"]] = u.get("id")
    _write_private(IMMICH_FILE, c)
    _people.pop(me["id"], None)
    return {"ok": True, "user": u.get("name") or u.get("email")}


def _item(a):
    ex = a.get("exifInfo") or {}
    return {"id": a["id"], "type": a.get("type", "IMAGE"), "taken": a.get("localDateTime") or a.get("fileCreatedAt"),
            "city": ex.get("city"), "name": a.get("originalFileName")}


PHOTO_NAMES = config.data("photo_names.json")   # optional: {"rex": "black labrador dog"}
_people = {}   # who -> {"t", "map"}: each Immich account names its own faces


def _name(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]+", " ", s or "")).strip().lower()   # "Dadu 🐕" -> "dadu"


def _immich_people(who="owner"):
    """Immich's named faces in `who`'s account, {"partner": id}, refreshed every 10 minutes. A name given to several face
    groups ("Robin" five times) takes the group with the most photos: Immich's person filter wants every listed id in one photo."""
    c = _people.setdefault(who, {"t": 0.0, "map": {}})
    if time.time() - c["t"] > 600:
        r = _immich("GET", "/people", who, params={"withHidden": "false", "size": 1000}).json()
        ppl = r.get("people", []) if isinstance(r, dict) else r
        best = {}
        for p in ppl:
            n = _name(p.get("name"))
            if not n: continue
            try: count = _immich("GET", f"/people/{p['id']}/statistics", who).json().get("assets", 0)
            except HTTPException: count = 0
            if count > best.get(n, ("", -1))[1]: best[n] = (p["id"], count)
        c.update(t=time.time(), map={n: pid for n, (pid, _) in best.items()})
    return c["map"]


def _resolve(q, who="owner"):
    """'the partner at the beach' -> (Robin's person ids, "at the beach"); names Immich doesn't know can be given words in
    photo_names.json (a dog's name -> "labrador dog"): Immich's smart search knows things, not names."""
    try:
        with open(PHOTO_NAMES) as f: aliases = {_name(k): v for k, v in json.load(f).items()}
    except (OSError, ValueError): aliases = {}
    s = " " + _name(q) + " "
    for k, v in aliases.items(): s = s.replace(f" {k} ", f" {v} ")
    ids = []
    for n, pid in sorted(_immich_people(who).items(), key=lambda kv: -len(kv[0])):
        if f" {n} " in s:
            ids.append(pid)
            s = s.replace(f" {n} ", " ")
    left = re.sub(r"\s+", " ", s).strip()   # "at the beach": what's left after the names, for the smart search
    filler = re.sub(r"\b(?:and|with|me|of|the|together|photos?|pictures?|images?|pics?|some|my)\b", " ", left).strip()
    return ids, left if filler else ""


# ---- album share levels
def _shares():
    try:
        with open(PHOTO_SHARES) as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def _home_albums():
    """[(album id, owner)] the dashboard may see: shared at home or all."""
    return [(a, s["owner"]) for a, s in _shares().items() if s.get("share") in ("home", "all") and _immich_key(s.get("owner"))]


def _album_of(viewer, aid):
    """-> the key's owner to read album `aid` with, for `viewer`; 404 if they may not."""
    if not UUID.fullmatch(aid): raise HTTPException(400, "bad album")
    if viewer == "home":
        for a, o in _home_albums():
            if a == aid: return o
        raise HTTPException(404, "no such album")
    if not _immich_key(viewer): raise HTTPException(409, "no Immich key yet")
    return viewer   # (Immich answers for itself what this account may see)


_home_assets = {"t": 0.0, "ids": {}}


def _home_owner(asset_id):
    """Whose key reads a photo the dashboard may see (it's in an album shared with Home), or None. Remembered for a
    minute; asked again when it isn't known."""
    if asset_id in _home_assets["ids"] and time.time() - _home_assets["t"] < 60: return _home_assets["ids"][asset_id]
    ids = {}
    for a, o in _home_albums():
        try: ids.update({x["id"]: o for x in _album_assets(a, o, size=1000)["items"]})
        except HTTPException: pass
    _home_assets.update(t=time.time(), ids=ids)
    return ids.get(asset_id)


def _album_assets(aid, who, size=60, page=None):
    body = {"size": size, "withExif": True, "albumIds": [aid], "order": "desc"}
    if page: body["page"] = page
    a = _immich("POST", "/search/metadata", who, json=body).json().get("assets") or {}
    return {"items": a.get("items", []), "next": a.get("nextPage")}


@photos_router.get("/phone/photos")
def photos(q: str = "", next: str = "", album: str = "", me: dict = Depends(users.member)):
    """Your photos (newest first, or a search), or one album's (?album=). The dashboard: the albums shared with Home."""
    v = me["id"]
    if album or v == "home":
        if not album:   # Home's timeline: every album shared with it, newest first
            items = {}
            for a, o in _home_albums():
                try: items.update({x["id"]: x for x in _album_assets(a, o, size=200)["items"]})
                except HTTPException: pass
            out = sorted(items.values(), key=lambda x: x.get("localDateTime") or x.get("fileCreatedAt") or "", reverse=True)[:200]
            return {"items": [_item(x) for x in out], "next": None, "ready": True}
        who = _album_of(v, album)
        r = _album_assets(album, who, page=int(next[2:]) if next.startswith("p:") and next[2:].isdigit() else None)
        return {"items": [_item(x) for x in r["items"]], "next": ("p:" + str(r["next"])) if r["next"] else None, "ready": True}
    body = {"size": 60, "withExif": True}
    if next.startswith("c:"): body["cursor"] = next[2:]
    elif next.startswith("p:") and next[2:].isdigit(): body["page"] = int(next[2:])
    q = q.strip()[:200]
    ids, rest = _resolve(q, v) if q else ([], "")
    if ids: body["personIds"] = ids
    if q and rest: r = _immich("POST", "/search/smart", v, json={**body, "query": rest})
    else: r = _immich("POST", "/search/metadata", v, json={**body, "order": "desc", "visibility": "timeline"})
    a = r.json().get("assets") or {}
    nxt = ("c:" + a["nextCursor"]) if a.get("nextCursor") else ("p:" + str(a["nextPage"])) if a.get("nextPage") else None
    return {"items": [_item(x) for x in a.get("items", [])], "next": nxt, "ready": True}


@photos_router.get("/phone/photos/state")
def photos_state(me: dict = Depends(users.member)):
    return {"ready": me["id"] == "home" or bool(_immich_key(me["id"])), "user": me["id"]}


@photos_router.get("/phone/photos/img/{aid}")
def photo_img(aid: str, size: str = "thumbnail", me: dict = Depends(users.member)):
    if not UUID.fullmatch(aid) or size not in ("thumbnail", "preview"): raise HTTPException(400, "bad photo")
    who = me["id"] if me["id"] != "home" else _home_owner(aid)
    if not who: raise HTTPException(404, "no such photo")
    r = _immich("GET", f"/assets/{aid}/thumbnail", who, params={"size": size})
    return Response(r.content, media_type=r.headers.get("content-type", "image/jpeg"),
                    headers={"Cache-Control": "private, max-age=86400"})


def _album_row(a, viewer, owner, sh):
    s = sh.get(a["id"], {})
    return {"id": a["id"], "name": a.get("albumName"), "count": a.get("assetCount", 0), "cover": a.get("albumThumbnailAssetId"),
            "owner": owner, "owner_name": users.USERS.get(owner, owner), "mine": owner == viewer,
            "share": s.get("share", "private") if owner in users.USERS else "all"}


@photos_router.get("/phone/photos/albums")
def photo_albums(me: dict = Depends(users.member)):
    """Your albums (each with its share button), then the ones shared with you."""
    v, sh = me["id"], _shares()
    if v == "home":
        out = []
        for aid, o in _home_albums():
            try: out.append(_album_row(_immich("GET", f"/albums/{aid}", o).json(), v, o, sh))
            except HTTPException: pass
        return {"albums": out}
    if not _immich_key(v): raise HTTPException(409, "no Immich key yet")
    owner_of = {i: w for w, i in _imm_ids().items()}
    own = _immich("GET", "/albums", v, params={"isOwned": "true"}).json()
    other = [a for a in _immich("GET", "/albums", v, params={"isShared": "true"}).json() if a["id"] not in {x["id"] for x in own}]
    def owner(a):
        for u in a.get("albumUsers") or []:
            if u.get("role") == "owner": return owner_of.get((u.get("user") or {}).get("id"), "someone")
        return owner_of.get((a.get("owner") or {}).get("id") or a.get("ownerId"), "someone")
    return {"albums": [_album_row(a, v, v, sh) for a in own] + [_album_row(a, v, owner(a), sh) for a in other]}


@photos_router.post("/phone/photos/albums/{aid}/access")
def photo_album_access(aid: str, body: dict, me: dict = Depends(users.member)):
    """The share button on one of your albums: private / home / all (all also shares it in Immich with the other person)."""
    v, lv = me["id"], str((body or {}).get("share") or "")
    if lv not in users.SHARES: raise HTTPException(400, "share is private, home or all")
    if v not in ("owner", "partner") or not UUID.fullmatch(aid): raise HTTPException(403, "only its owner can share it")
    own = {a["id"]: a for a in _immich("GET", "/albums", v, params={"isOwned": "true"}).json()}
    if aid not in own: raise HTTPException(403, "only its owner can share it")
    other = "partner" if v == "owner" else "owner"
    oid = _imm_ids().get(other) or next((u["id"] for u in _immich("GET", "/users", v).json() if _name(u.get("name")) == other), None)
    on = any((u.get("user") or {}).get("id") == oid for u in own[aid].get("albumUsers") or [])
    if oid and lv == "all" and not on:
        _immich("PUT", f"/albums/{aid}/users", v, json={"albumUsers": [{"userId": oid, "role": "viewer"}]})
    elif oid and lv != "all" and on:
        _immich("DELETE", f"/albums/{aid}/user/{oid}", v)
    d = _shares(); d[aid] = {"owner": v, "share": lv, "name": own[aid].get("albumName")}
    _write_private(PHOTO_SHARES, d)
    _home_assets["t"] = 0.0
    return {"id": aid, "share": lv, "mine": True}


# ---------------- home (Home Assistant) ----------------

DOMAINS = ("light", "switch", "fan", "cover", "scene", "script", "media_player", "climate", "input_boolean")
TOGGLE = {"light", "switch", "fan", "cover", "input_boolean"}
_AREAS = ("{% for s in states %}{% if s.domain in " + json.dumps(list(DOMAINS)) + " %}"
          "{{ s.entity_id }}\t{{ area_name(s.entity_id) or '' }}\n{% endif %}{% endfor %}")


def _ha(method, path, **kw):
    import autobridge
    try:
        r = httpx.request(method, autobridge.HA + path, headers={"Authorization": "Bearer " + autobridge._ha_token()}, timeout=10, **kw)
    except (httpx.HTTPError, OSError): raise HTTPException(502, "Home Assistant isn't answering")
    if r.status_code >= 400: raise HTTPException(502, f"Home Assistant error {r.status_code}")
    return r


def _detail(s):
    a, d = s.get("attributes", {}), s["entity_id"].split(".")[0]
    if d == "light" and s["state"] == "on" and a.get("brightness"): return f"{round(a['brightness'] * 100 / 255)}%"
    if d == "climate": return " → ".join(f"{a[k]}°" for k in ("current_temperature", "temperature") if a.get(k) is not None)
    if d == "media_player" and a.get("media_title"): return a["media_title"][:60]
    if d == "cover" and a.get("current_position") is not None: return f"{a['current_position']}% open"
    return ""


def _local(ts):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try: return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(config.TZ).strftime("%H:%M")
    except (ValueError, AttributeError): return ts


@router.get("/phone/home")
def home():
    """Who's home, the weather and sun, sensor readings, and the devices that can be switched, by area."""
    states = _ha("GET", "/api/states").json()
    try: area = dict(l.split("\t", 1) for l in _ha("POST", "/api/template", json={"template": _AREAS}).text.splitlines() if "\t" in l)
    except HTTPException: area = {}
    groups, people, sensors, weather, sun = {}, [], [], None, {}
    for s in states:
        eid = s["entity_id"]; d = eid.split(".")[0]; a = s.get("attributes", {}); name = a.get("friendly_name") or eid
        if d == "person":
            people.append({"name": name, "state": s["state"].replace("_", " "), "home": s["state"] == "home"})
        elif d == "weather":
            weather = {"state": s["state"].replace("partlycloudy", "partly cloudy").replace("-", " "),
                       "temp": a.get("temperature"), "unit": a.get("temperature_unit", "°C"), "humidity": a.get("humidity")}
        elif eid in ("sensor.sun_next_rising", "sensor.sun_next_setting"):
            sun["rise" if eid.endswith("rising") else "set"] = _local(s["state"])
        elif d == "sensor" and s["state"] not in ("unknown", "unavailable", "") and not eid.startswith("sensor.sun_"):
            v = _local(s["state"]) if a.get("device_class") == "timestamp" else f"{s['state']} {a.get('unit_of_measurement') or ''}".strip()
            sensors.append({"id": eid, "name": name, "value": v.replace("_", " ")})
        elif d in DOMAINS and (s["state"] not in ("unavailable", "unknown") or d in ("scene", "script")) and not a.get("hidden"):
            groups.setdefault(area.get(eid) or "Other", []).append({
                "id": eid, "name": name, "domain": d, "state": s["state"],
                "on": s["state"] in ("on", "open", "playing", "heat", "cool", "heat_cool", "auto"), "detail": _detail(s)})
    order = {d: i for i, d in enumerate(DOMAINS)}
    areas = [{"name": n, "entities": sorted(es, key=lambda e: (order[e["domain"]], e["name"].lower()))}
             for n, es in sorted(groups.items(), key=lambda kv: (kv[0] == "Other", kv[0].lower()))]
    return {"people": sorted(people, key=lambda p: p["name"]), "weather": weather, "sun": sun,
            "sensors": sorted(sensors, key=lambda x: x["name"].lower()), "areas": areas}


@router.post("/phone/home/toggle")
def home_toggle(body: dict):
    eid = str(body.get("id") or "")
    if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", eid): raise HTTPException(400, "bad entity")
    d = eid.split(".")[0]
    if d in TOGGLE: svc = (d, "toggle")
    elif d in ("scene", "script"): svc = (d, "turn_on")
    elif d == "media_player": svc = (d, "media_play_pause")
    else: raise HTTPException(400, "that can only be changed in Home Assistant")
    _ha("POST", f"/api/services/{svc[0]}/{svc[1]}", json={"entity_id": eid})
    return {"ok": True}


# ---------------- drive mode: where to ----------------

PLACES = config.data("drive_places.json")


def _places():
    try:
        with open(PLACES) as f: return json.load(f).get("places", [])
    except (OSError, ValueError): return []


@router.get("/phone/drive/places", dependencies=[Depends(_owner)])
def drive_places():
    """Alex's own places first (they have coordinates), then the rest by how often he's driven there."""
    ps = _places()
    return {"places": sorted(ps, key=lambda p: (-(p.get("count", 0) + (5 if "lat" in p else 0)), ps.index(p)))[:6]}


@router.post("/phone/drive/went", dependencies=[Depends(_owner)])
def drive_went(body: dict):
    name = re.sub(r"\s+", " ", str(body.get("name") or "")).strip()[:80]
    if not name: raise HTTPException(400, "no place")
    ps = _places()
    p = next((x for x in ps if x.get("name", "").lower() == name.lower()), None)
    if p is None:
        p = {"name": name, "q": str(body.get("q") or name)[:200]}
        ps.append(p)
    p["count"] = p.get("count", 0) + 1
    os.makedirs(os.path.dirname(PLACES), exist_ok=True)
    tmp = PLACES + ".tmp"
    with open(tmp, "w") as f: json.dump({"places": ps}, f, indent=1)
    os.replace(tmp, PLACES)
    return {"ok": True}


@router.get("/phone/drive/music", dependencies=[Depends(_owner)])
def drive_music():
    """Drive mode's "what music?": clarify.music's question (one calm mix, one lively) without leaving a question open
    (the answer comes back here, not to the brain), then a few other mixes, Favourites and Shuffle, as big tiles."""
    import clarify
    calm, lively = clarify._mixes()
    (cn, cm), (ln, lm) = random.choice(calm), random.choice(lively)
    choices = [{"label": cn.capitalize(), "q": f"the {cm}"}, {"label": ln.capitalize(), "q": f"the {lm}"}]
    try:
        import libvoice
        others = [p["name"] for p in libvoice.playlists() if p["name"].lower().endswith(" mix") and p["name"] not in (cm, lm)
                  and p.get("songCount", 1)]
    except Exception: others = []
    for n in random.sample(others, min(4, len(others))):
        choices.append({"label": re.sub(r"(?i)\s+mix$", "", n).replace(" & ", " and "), "q": f"the {n}"})
    choices += [{"label": "♥ Favourites", "path": "/music/library/starred"}, {"label": "🔀 Shuffle", "q": ""}]
    return {"say": random.choice(clarify.MUSIC_Q).format(c=cn, l=ln), "choices": choices}


@router.get("/phone/drive/music/play", dependencies=[Depends(_owner)])
def drive_music_play(q: str = ""):
    """A tile, or what was said ("some jazz", "the calm one" is the phone's to match): the songs, as /phone/talk's play action."""
    say, action = play_on_phone(q, ask=False)
    return {"say": say, "action": action}


# ---------------- music and calendar ----------------

@router.get("/phone/music/stream/{sid}")
def music_stream(sid: str, json: int = 0):
    """The song's signed stream URL (valid 2 h): as {"url"} with json=1 (what the app's player uses), else a redirect."""
    import music
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", sid): raise HTTPException(400, "bad song")
    url = music.sign("stream", sid)
    return {"url": url} if json else RedirectResponse(url, status_code=302)


GENERIC_MUSIC = re.compile(r"^(?:some |my |the |a |any )?(?:music|songs?|tunes|something|anything|a song)$", re.I)


SOFT_MUSIC = set("""light slight soft softly quiet calm calming relaxing relaxed gentle soothing chill mellow background ambient easy
 slow peaceful music songs something some a bit of little in the""".split())


# a style with one of musicmix.py's mixes plays the mix: they're made from each artist's profile, while the library's
# genre tags are patchy ("reggae" found one song titled "Reggae Akoustik", "jazz" four songs)
STYLE_MIX = [(r"reggae|dub|ska", "Reggae & Dub Mix"), (r"rock|classic rock|blues rock", "Rock Classics Mix"),
             (r"indie|alternative|alt", "Indie & Alternative Mix"), (r"pop|vari[eé]t[eé]", "Pop & Vari\u00e9t\u00e9 Mix"),
             (r"chanson|folk|celtic|french songs?", "Chanson, Folk & Celtic Mix"), (r"electronic|electro|ambient", "Calm Electronic Mix"),
             (r"metal|heavy|heavy metal|hard rock", "Heavy Mix")]


# styles without a mix, from the artists' profiles when the genre tags find few songs (jazz: 4 tagged, 70 profiled)
STYLE_PROFILE = [(r"jazz|blues|swing", "blues_jazz"), (r"classical|orchestra|piano", "classical"),
                 (r"soundtracks?|film music|movie music", "soundtrack"), (r"kids|children'?s?", "kids")]


def _profiled(word):
    st = next((st for rx, st in STYLE_PROFILE if re.search(r"\b(?:" + rx + r")\b", word)), None)
    if not st: return None
    import music
    if not config.MUSIC_DIR: return None
    import musicmix
    songs = musicmix._songs_for({st}, musicmix.load(), music.all_songs())
    return random.sample(songs, min(len(songs), 80)) if songs else None


def play_on_phone(query="", ask=True):
    """'play X on my phone' -> (say, action) with the songs for the app's player, like the dashboard's find();
    no X (or just "music"): which kind, calm or lively (clarify.music), or with ask=False a shuffle of the library,
    by the same taste rules as the house's. One of musicmix's mixes ("the Rock Classics Mix") plays that playlist."""
    import music
    if not config.MUSIC_DIR: return "I can't play music: Karu Music isn't installed on this server.", None
    q = re.sub(r"^(?:some|a bit of|a little|a little bit of)\s+", "", (query or "").strip(), flags=re.I)
    try:
        if ask and (not q or GENERIC_MUSIC.match(query.strip() or "music")):
            import clarify
            return clarify.music("phone")[0], None
        mix = re.match(r"^(?:the |my )?(.+ mix)$", q, re.I)
        if mix:
            import libvoice
            p = libvoice._match(mix.group(1), libvoice.playlists(), cutoff=0.75)
            if p:
                label, songs = music._songs_of("playlist", p["id"])
                songs = random.sample(songs, len(songs))[:100]
                if songs: return f"Playing {label} on your phone.", {"type": "play", "label": label, "tracks": [music.song_item(s) for s in songs]}
        bare = re.sub(r"\s+(?:music|songs?|please)$", "", q.lower().strip(" .!"))
        mix_for = next((m for rx, m in STYLE_MIX if re.fullmatch(rx, bare)), None)
        if mix_for and not re.match(r"^(?:the |my )?.+ mix$", q, re.I): return play_on_phone("the " + mix_for, ask=False)
        calm = set(re.sub(r"[^a-z ]", " ", q.lower()).split())
        if calm and calm <= SOFT_MUSIC:   # "some light music", "something soft in the background": the calm mix
            return play_on_phone("the Calm Electronic Mix", ask=False)
        if not q or GENERIC_MUSIC.match(query.strip() or "music"):
            songs = music._random_ok(120)
            songs = (music._mixed(songs, 60) or songs)[:60]
            if not songs: return "I couldn't get any songs from the music server.", None
            return "Shuffling your music on your phone.", {"type": "play", "label": "Shuffle", "tracks": [music.song_item(s) for s in songs]}
        import intent
        label, songs = music.find(q, genre_first=q != query.strip() or intent._is_genre(q))   # "some jazz", "jazz": the genre
    except music.NavidromeError as e: return f"The music server isn't working right now ({e}).", None
    if len(songs or []) < 15 and (more := _profiled(q.lower())):   # (patchy tags: the artists' profiles)
        label, songs = label or q, more
    if not songs:   # "mellow instrumental jazz": a genre in it, then
        import intent
        g = next((w for w in reversed(re.findall(r"[a-z&'-]+", q.lower())) if len(w) > 2 and intent._is_genre(w)), None)
        if g:
            try: label, songs = music.find(g, genre_first=True)
            except music.NavidromeError: songs = []
    if not songs: return f"I couldn't find any music matching \u201c{query}\u201d.", None
    tracks = [music.song_item(s) for s in songs[:100]]
    return f"Playing {label or query} on your phone.", {"type": "play", "label": label or query, "tracks": tracks}


def house_to_phone():
    """'turn it on on my phone': what the house is playing (from the current song on) moves to the phone."""
    import music
    with music.L: rest = list(music.S["queue"][music.S["index"]:][:100]) if music.S["queue"] else []
    if not rest: return play_on_phone("")
    tracks = [{"id": t["id"], "name": t["title"], "artist": t["artist"], "album": t["album"], "duration": t["duration"],
               "coverUrl": music._cover(t.get("cover"))} for t in rest]
    try: music.command("pause")   # the phone takes over
    except Exception: pass
    return f"{music._desc(rest[0])}, on your phone now.", {"type": "play", "label": "From the house", "tracks": tracks}


@router.get("/phone/calendar")
def calendar(days: int = 60, start: str = "", me: dict = Depends(users.member)):
    import phone
    users.SPEAKER.set(me["id"]); phone.OWNER.set(me["id"])   # (whose phone calendar goes with Karu's: phone.merged_events)
    """start (YYYY-MM-DD, default today): the month view asks from its grid's first Monday."""
    import agenda, phone
    from datetime import date
    try: s = date.fromisoformat(start) if start else agenda.today()
    except ValueError: raise HTTPException(400, "start is YYYY-MM-DD")
    return {"today": agenda.today().isoformat(), "start": s.isoformat(),
            "events": phone.merged_events(s, max(1, min(days, 120)))}


# ---------------- files (Filebrowser drive) ----------------

FB_FILE = config.data("filebrowser.json")
DRIVE = config.path("drive")
_fb_auth = {"jwt": "", "at": 0.0}


def _fb_conf():
    try:
        with open(FB_FILE) as f: c = json.load(f)
        return c["url"].rstrip("/"), c["user"], c["password"]
    except (OSError, ValueError, KeyError): raise HTTPException(409, "the drive isn't set up on the server")


async def _fb_login(cl, base, fresh=False):
    """Filebrowser's JWT (valid 2 h), kept for an hour."""
    if fresh or not _fb_auth["jwt"] or time.time() - _fb_auth["at"] > 3600:
        _, user, pw = _fb_conf()
        r = await cl.post(base + "/api/login", json={"username": user, "password": pw})
        if r.status_code != 200: raise HTTPException(502, "the drive refused Karu's login")
        _fb_auth.update(jwt=r.text.strip(), at=time.time())
    return _fb_auth["jwt"]


async def _fb(cl, method, path, stream=False, headers=None, **kw):
    """One request to Filebrowser, logged in again once if the token has expired. stream: the caller closes it."""
    base = _fb_conf()[0]
    for fresh in (False, True):
        try:
            h = {**(headers or {}), "X-Auth": await _fb_login(cl, base, fresh)}
            req = cl.build_request(method, base + path, headers=h, **kw)
            r = await cl.send(req, stream=stream)
        except httpx.HTTPError: raise HTTPException(502, "the drive isn't answering")
        if r.status_code != 401 or fresh: break
        await r.aclose()
    if r.status_code >= 400:
        await r.aclose()
        if r.status_code == 404: raise HTTPException(404, "not found in the drive")
        raise HTTPException(409 if r.status_code == 409 else 502, f"drive error {r.status_code}")
    return r


def _clean(path):
    """A drive path ("/Documents/a.pdf"), refusing anything that climbs out of it."""
    path = str(path or "/").replace("\\", "/")
    if any(p == ".." for p in path.split("/")) or re.search(r"[\x00-\x1f]", path): raise HTTPException(400, "bad path")
    return posixpath.normpath("/" + path.strip("/")).replace("//", "/")


def _api(path): return quote(path, safe="/")


def _when(ts):
    """Filebrowser's UTC timestamp (nanoseconds) -> "2026-11-02 20:36" in home time."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        ts = re.sub(r"(\.\d{6})\d+", r"\1", ts).replace("Z", "+00:00")
        return datetime.fromisoformat(ts).astimezone(config.TZ).strftime("%Y-%m-%d %H:%M")
    except (ValueError, AttributeError, TypeError): return ""


def _entry(x):
    return {"name": x["name"], "path": x["path"], "dir": bool(x.get("isDir")), "size": x.get("size", 0),
            "modified": _when(x.get("modified")), "type": x.get("type") or ""}


def _no(): return HTTPException(404, "not found in the drive")   # (someone else's private things: as if not there)


@files_router.get("/phone/files")
async def files(path: str = "/", me: dict = Depends(users.member)):
    path = _clean(path)
    if not drive.can_list(me["id"], path): raise _no()
    async with httpx.AsyncClient(timeout=30) as cl:
        d = (await _fb(cl, "GET", "/api/resources" + _api(path))).json()
    if not d.get("isDir"): raise HTTPException(400, "that's a file, not a folder")
    items = drive.filter_items(me["id"], [_entry(x) for x in d.get("items") or []])
    if path == "/": items.sort(key=lambda e: (e["owner"] != me["id"], e["owner"] != "home", e["name"].lower()))   # yours, the house's, shared
    else: items.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return {"path": path, "items": items, "here": drive.describe(me["id"], path), "can_add": drive.can_write(me["id"], path)}


@files_router.get("/phone/files/search")
async def files_search(q: str, path: str = "/", me: dict = Depends(users.member)):
    path, q = _clean(path), q.strip()[:100]
    if not q or not drive.can_list(me["id"], path): return {"items": []}
    out = []
    async with httpx.AsyncClient(timeout=60) as cl:
        r = await _fb(cl, "GET", "/api/search" + _api(path), stream=True, params={"query": q})
        try:
            async for line in r.aiter_lines():   # one JSON object per line: {"dir", "path"} relative to path
                try: x = json.loads(line)
                except ValueError: continue
                p = posixpath.join(path, x.get("path", ""))
                if not drive.can_read(me["id"], p): continue
                out.append({"name": posixpath.basename(p), "path": p, "dir": bool(x.get("dir"))})
                if len(out) >= 200: break
        finally: await r.aclose()
    out = drive.filter_items(me["id"], out)
    out.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return {"items": out}


@files_router.get("/phone/files/raw")
async def files_raw(path: str, me: dict = Depends(users.member)):
    path = _clean(path)
    if path == "/": raise HTTPException(400, "that's a folder")
    if not drive.can_read(me["id"], path): raise _no()
    cl = httpx.AsyncClient(timeout=httpx.Timeout(30, read=120))
    try: r = await _fb(cl, "GET", "/api/raw" + _api(path), stream=True)
    except BaseException:
        await cl.aclose(); raise

    async def body():
        try:
            async for chunk in r.aiter_bytes(65536): yield chunk
        finally:
            await r.aclose(); await cl.aclose()

    name = posixpath.basename(path)
    headers = {"Content-Disposition": "attachment; filename*=utf-8''" + quote(name), "Cache-Control": "private"}
    if r.headers.get("content-length"): headers["Content-Length"] = r.headers["content-length"]
    return StreamingResponse(body(), media_type=mimetypes.guess_type(name)[0] or "application/octet-stream", headers=headers)


async def _exists(cl, path):
    try: await _fb(cl, "GET", "/api/resources" + _api(path)); return True
    except HTTPException as e:
        if e.status_code == 404: return False
        raise


async def _make_folders(cl, folder):
    """The folders on the way to `folder` (a write to "/Phone" from the owner's app lands in "/Alex/Phone", made if need be)."""
    p = "/"
    for part in folder.strip("/").split("/"):
        p = posixpath.join(p, part)
        if not await _exists(cl, p): await _fb(cl, "POST", "/api/resources" + _api(p) + "/", params={"override": "false"})


@files_router.post("/phone/files/upload")
async def files_upload(request: Request, name: str, path: str = "/", me: dict = Depends(users.member)):
    """The request body is streamed into the drive as path/name; an existing file is never overwritten. Only into one's
    own folder or /Home (a path outside the three folders lands in one's own: drive.place)."""
    folder = drive.place(me["id"], _clean(path))
    if not drive.can_write(me["id"], folder): raise HTTPException(403, "you can only add to your own folder or Home")
    name = re.sub(r"[\x00-\x1f/\\]+", "_", os.path.basename(name.replace("\\", "/"))).strip()[:150]
    if name in ("", ".", ".."): raise HTTPException(400, "bad file name")
    size = int(request.headers.get("content-length") or 0)
    if shutil.disk_usage(DRIVE).free < size + 5 * 1024**3: raise HTTPException(507, "the server's disk is too full")
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, write=600, read=600)) as cl:
        await _make_folders(cl, folder)
        stem, ext = os.path.splitext(name)
        for n in range(1, 100):
            cand = name if n == 1 else f"{stem} ({n}){ext}"
            target = posixpath.join(folder, cand)
            if not await _exists(cl, target): break
        else: raise HTTPException(409, "too many files with that name")
        headers = {"Content-Length": str(size)} if size else {}
        await _fb(cl, "POST", "/api/resources" + _api(target), params={"override": "false"},
                  content=request.stream(), headers=headers)
    return {"path": target, "name": cand}


@files_router.post("/phone/files/folder")
async def files_folder(body: dict, me: dict = Depends(users.member)):
    path = _clean(body.get("path"))
    if path == "/": raise HTTPException(400, "bad folder name")
    path = drive.place(me["id"], path)
    if not drive.can_write(me["id"], posixpath.dirname(path)) or path == drive.home_of(me["id"]):
        raise HTTPException(403, "you can only add to your own folder or Home")
    async with httpx.AsyncClient(timeout=30) as cl:
        if await _exists(cl, path): raise HTTPException(409, "that already exists")
        await _make_folders(cl, posixpath.dirname(path))
        await _fb(cl, "POST", "/api/resources" + _api(path) + "/", params={"override": "false"})
    return {"path": path}


@files_router.post("/phone/files/access")
def files_access(body: dict, me: dict = Depends(users.member)):
    """The share button: its owner sets who sees a file or folder (private / home / all)."""
    path = _clean(body.get("path"))
    if not drive.set_level(me["id"], path, str(body.get("share") or "")): raise HTTPException(403, "only its owner can share it")
    return {"path": path, **drive.describe(me["id"], path)}


@router.post("/phone/music/feedback")
def music_feedback(body: dict, me: dict = Depends(users.member)):
    """Like / less-of-this / never-again for a song the PHONE is playing by itself (iOS app): the house player's own
    /music/cmd love|down|dislike act on the house queue's current song, which isn't the phone's. Same effect on the
    taste profile (music._note) and, for love, the Navidrome star."""
    import music
    music.PROFILE.set(music.taste_of(me))   # (whose taste: the one who pressed it)
    cmd = str(body.get("cmd") or "")
    if cmd not in ("love", "down", "dislike"): raise HTTPException(400, "unknown command")
    try:
        _, songs = music._songs_of("song", music._id(body.get("id")))
    except music.NavidromeError:
        raise HTTPException(502, "music server unreachable")
    if not songs: raise HTTPException(404, "song not found")
    t = music._track(songs[0])
    if cmd == "love":
        music._sub("star", id=t["id"]); music._note(t, "love")
        return {"say": f"Saved {t['title']} to your favourites."}
    music._note(t, cmd)
    return {"say": ("Okay, less of " if cmd == "down" else "Okay, I won't pick ") + t["title"] + ("." if cmd == "down" else " again.")}
