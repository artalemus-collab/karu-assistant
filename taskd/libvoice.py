"""Voice/chat for the music library and playlists.

Exact openings first ("play the playlist X", "add this song to Y", ...) with names matched by difflib against the
cached playlist/album/artist names; an LLM fallback only for sentences that mention playlists, albums, artists or
the library. For mood/style playlists the LLM may only name the library's real genres and artists (schema enums);
code picks the songs. Nothing is created, deleted or removed without a spoken yes.
"""
import re, json, time, random, difflib, threading
import music, inbox, screen, persona

PENDING_S = 45
MOOD_MAX = 40
KEYWORDS = {"playlist", "playlists", "album", "albums", "artist", "artists", "library", "mix", "compilation"}
L = threading.Lock()
PENDING = {}
YES, NO = screen.YES | {"save it", "yes save it"}, screen.NO

def norm(t): return screen.norm(t)

# ---------------- names (cached by music.py for 10 min) ----------------
def _match(name, items, key="name", cutoff=0.6):
    """difflib + substring match of a spoken name against library items -> item or None."""
    nm = lambda x: re.sub(r"\s+", " ", norm(str(x).replace("_", " ")).replace("_", " ")).strip()
    n = nm(name).removeprefix("my ").removeprefix("the ")
    n = re.sub(r"\s+(playlist|album|mix)$", "", n)
    if not n: return None
    names = {nm(i[key]): i for i in items}
    if n in names: return names[n]
    hit = difflib.get_close_matches(n, list(names), n=1, cutoff=cutoff)
    if hit: return names[hit[0]]
    sub = [k for k in names if re.search(r"\b" + re.escape(n) + r"\b", k) or (len(k) > 3 and k in n)]
    if not sub: return None
    return names[max(sub, key=lambda k: difflib.SequenceMatcher(None, n, k).ratio())]   # several fit: the closest one

def playlists(mine=False):
    ps = [music.playlist_item(p) for p in music.playlists_all()]
    return [p for p in ps if p["editable"]] if mine else ps

def albums(): return [music.album_item(a) for a in music.all_albums()]
def artists(): return [a for g in music.library_artists() for a in g["artists"]]

def top_artists(n=60):
    real = [a for a in artists() if not re.match(r"^\[|^various artists$", a["name"].strip().lower())]
    return [a["name"] for a in sorted(real, key=lambda a: -a["songCount"])[:n]]
def genre_names():
    import intent
    return intent.genres()

# ---------------- confirmation ----------------
def _ask(kind, say, **data):
    with L: PENDING.clear(); PENDING.update(kind=kind, ts=time.time(), **data)
    return "lib-confirm", {"target": "say", "say": say}

def pending(text):
    with L:
        p = dict(PENDING)
        if not p: return None
        if time.time() - p["ts"] > PENDING_S: PENDING.clear(); return None
    t = norm(text)
    m = re.search(r"(?:call it|name it|save it as|call the playlist|name the playlist)\s+(.{1,60}?)[.!?]*$", text.strip(), re.I)
    if p["kind"] == "create" and m:   # "call it Sunday Mix" = yes, with that name (as typed)
        with L: PENDING.clear()
        return "lib-confirmed", {"target": "lib", "op": "create", "name": m.group(1).strip(), "songIds": p["songIds"]}
    if t in YES:
        with L: PENDING.clear()
        return "lib-confirmed", {"target": "lib", "op": p["kind"], **{k: v for k, v in p.items() if k not in ("kind", "ts")}}
    if t in NO:
        with L: PENDING.clear()
        return "lib-cancelled", {"target": "say", "say": "OK, I won't."}
    return None

# ---------------- building the commands ----------------
def _current():
    t = music.state()["track"]
    return t

def _song_ids(source, name="", genres=(), artist_names=()):
    """-> (description, song ids) for a create_playlist source."""
    if source == "current_song":
        t = _current()
        return (f"{t['title']}", [t["id"]]) if t else (None, [])
    if source == "queue":
        q = [x["id"] for x in music.S["queue"]]
        return (f"the {len(q)} songs in the queue", q[:music.MAX_PLAYLIST]) if q else (None, [])
    if source == "album":
        a = _match(name, albums()) if name else None
        if not a and not name and _current():
            a = next((x for x in albums() if x["name"] == _current()["album"]), None)
        if not a: return None, []
        return f"the album {a['name']}", [s["id"] for s in music._album(a["id"])]
    if source == "artist":
        ar = _match(name, artists()) if name else None
        if not ar and not name and _current(): ar = _match(_current()["artist"], artists())
        if not ar: return None, []
        return f"songs by {ar['name']}", [s["id"] for s in music._artist(ar["id"])][:music.MAX_PLAYLIST]
    # genre / mood: songs from the named real genres and artists, code-picked, max 40, no duplicates
    pool = []
    for g in genres:
        pool += music._sub("getSongsByGenre", genre=g, count=200).get("songsByGenre", {}).get("song", [])
    for n in artist_names:
        ar = _match(n, artists(), cutoff=0.85)
        if ar: pool += music._artist(ar["id"])[:80]
    random.shuffle(pool)
    seen, ids = set(), []
    for s in pool:
        key = (norm(s.get("title")), norm(s.get("artist")))
        if s["id"] in seen or key in seen: continue
        seen |= {s["id"], key}; ids.append(s["id"])
        if len(ids) >= MOOD_MAX: break
    what = " and ".join(x for x in (", ".join(genres), ", ".join(artist_names)) if x)
    return (what or None), ids

def _unique_name(name):
    mine = {p["name"].lower() for p in playlists(mine=True)}
    base, n, k = name.strip()[:60] or "New playlist", name.strip()[:60] or "New playlist", 2
    while n.lower() in mine: n = f"{base[:55]} {k}"; k += 1
    return n

def create(name, source, item="", genres=(), artist_names=()):
    what, ids = _song_ids(source, item, genres, artist_names)
    if not ids: return "lib-none", {"target": "say", "say": "I couldn't find songs for that playlist."}
    name = _unique_name(name or (f"{what[:40]} mix" if source in ("genre", "mood") else (what or "New playlist")[:60]))
    pick = f"I picked {len(ids)} song{'s' if len(ids) != 1 else ''}" + (f" from {what}" if what else "")
    return _ask("create", f"{pick}. Save it as {name}? Say yes, or call it something else.", name=name, songIds=ids)

def play(kind, name, shuffle=False):
    items = {"playlist": playlists, "album": albums, "artist": artists}[kind]()
    x = _match(name, items)
    if not x: return "lib-none", {"target": "say", "say": f"I couldn't find a{'n' if kind[0] in 'aeiou' else ''} {kind} called {name}."}
    return "lib", {"target": "lib", "op": "play", "cmd": f"play_{kind}", "id": x["id"], "shuffle": shuffle}

def add_to(playlist, song=""):
    p = _match(playlist, playlists(mine=True))
    if not p: return "lib-none", {"target": "say", "say": f"I couldn't find your playlist {playlist}."}
    if song:
        hits = music._sub("search3", query=song, songCount=1, artistCount=0, albumCount=0).get("searchResult3", {}).get("song", [])
        if not hits: return "lib-none", {"target": "say", "say": f"I couldn't find the song {song}."}
        sid, title = hits[0]["id"], hits[0].get("title", song)
    else:
        t = _current()
        if not t: return "lib-none", {"target": "say", "say": "Nothing is playing, so I don't know which song to add."}
        sid, title = t["id"], t["title"]
    return "lib", {"target": "lib", "op": "add", "playlist": p["id"], "playlistName": p["name"], "songId": sid, "title": title}

def remove_from(playlist, song=""):
    p = _match(playlist, playlists(mine=True))
    if not p: return "lib-none", {"target": "say", "say": f"I couldn't find your playlist {playlist}."}
    tracks = music.playlist_detail(p["id"])["tracks"]
    if song: idx = [i for i, t in enumerate(tracks) if norm(song) in norm(t["name"])]
    else:
        t = _current(); idx = [i for i, x in enumerate(tracks) if t and x["id"] == t["id"]]
    if not idx: return "lib-none", {"target": "say", "say": f"That song isn't in {p['name']}."}
    return _ask("remove", f"Remove {tracks[idx[0]]['name']} from {p['name']}? Say yes to confirm.", playlist=p["id"], index=idx[0], playlistName=p["name"])

def delete(name):
    p = _match(name, playlists(mine=True))
    if not p: return "lib-none", {"target": "say", "say": f"I couldn't find your playlist {name}."}
    return _ask("delete", f"Delete the playlist {p['name']} with {p['songCount']} songs? This can't be undone. Say yes to confirm.", playlist=p["id"], playlistName=p["name"])

SHOW = {"show_library": ("library.show", "Here's your music library."), "show_artists": ("library.artists", "Here are the artists."),
        "show_albums": ("library.albums", "Here are the albums."), "show_playlists": ("library.playlists", "Here are your playlists.")}
def show(action):
    if not screen.fresh(): return "lib-offline", {"target": "say", "say": "The dashboard isn't connected right now."}
    ui, say = SHOW[action]
    return "lib", {"target": "ui", "action": ui, "args": {}, "say": say}

# ---------------- exact openings (no LLM) ----------------
OPENINGS = [  # (normalized prefix, handler(rest))
 ("play the playlist ", lambda r: play("playlist", r)), ("play playlist ", lambda r: play("playlist", r)),
 ("shuffle the playlist ", lambda r: play("playlist", r, True)), ("shuffle playlist ", lambda r: play("playlist", r, True)),
 ("play the album ", lambda r: play("album", r)), ("play album ", lambda r: play("album", r)),
 ("shuffle the album ", lambda r: play("album", r, True)),
 ("play the artist ", lambda r: play("artist", r)), ("shuffle the artist ", lambda r: play("artist", r, True)),
 ("add this song to ", lambda r: add_to(r)), ("add this to ", lambda r: add_to(r)), ("add the current song to ", lambda r: add_to(r)),
 ("remove this song from ", lambda r: remove_from(r)), ("remove this from ", lambda r: remove_from(r)),
 ("delete the playlist ", lambda r: delete(r)), ("delete playlist ", lambda r: delete(r)), ("delete my playlist ", lambda r: delete(r)),
 ("create a playlist called ", lambda r: create(r, "current_song")), ("make a playlist called ", lambda r: create(r, "current_song")),
 ("save the queue as ", lambda r: create(r, "queue")), ("save this queue as ", lambda r: create(r, "queue")),
]
PLAY_MY = re.compile(r"^(play|shuffle) my (.+?) playlist$")
PLAY_MIX = re.compile(r"^(play|shuffle|put on) (?:the |my |me the )?(.+? mix)$")   # musicmix.py's playlists

FILLER = {"hey", "ok", "okay", "please", "can", "could", "would", "will", "you"} | {n.lower() for n in persona.all_names()}
def _rest(text, n):
    """The original words after the opening phrase (keeps the user's capitals for names)."""
    w = text.strip().rstrip(".!?").split()
    while w and norm(w[0]) in FILLER: w = w[1:]
    return " ".join(w[n:]).strip(" ,.") or ""

def exact(text):
    t = norm(text)
    m = PLAY_MY.match(t)
    if m: return play("playlist", m.group(2), m.group(1) == "shuffle")
    m = PLAY_MIX.match(t)
    if m:   # only when such a playlist exists; otherwise "play some dance mix" stays an ordinary music request
        try: p = _match(m.group(2), playlists(), cutoff=0.75)
        except music.NavidromeError: p = None
        if p: return "lib", {"target": "lib", "op": "play", "cmd": "play_playlist", "id": p["id"], "shuffle": m.group(1) == "shuffle"}
    for pre, fn in OPENINGS:
        if t.startswith(pre) and len(t) > len(pre):
            rest = _rest(text, len(pre.split()))
            try: return fn(rest)
            except music.NavidromeError as e: return "lib-none", {"target": "say", "say": f"The music server isn't working right now ({e})."}
    return None

def keyword_hit(text):
    return bool(set(norm(text).split()) & KEYWORDS)

# ---------------- LLM fallback ----------------
ACTIONS = ["show_library", "show_artists", "show_albums", "show_playlists", "play_playlist", "play_album", "play_artist", "create_playlist",
           "add_to_playlist", "remove_from_playlist", "delete_playlist", "none"]
SOURCES = ["current_song", "queue", "artist", "album", "genre", "mood"]
SYSTEM = """You turn one message into a command for a home music library. Reply with JSON only.
Actions: show_library, show_artists, show_albums, show_playlists, play_playlist, play_album, play_artist, create_playlist, add_to_playlist, remove_from_playlist, delete_playlist, none.
Rules:
- Act only when the message asks you to do this now. Talking about music, playlists or albums, opinions, questions, or things in the past: "none". If unsure: "none".
- "name": the playlist, album or artist name exactly as the user said it (for create_playlist: the new playlist's name, or "" if none was given).
- "playlist": for add_to_playlist and remove_from_playlist, the playlist's name. "song": a song title only if the user names one ("" means the current song).
- create_playlist "source": current_song, queue, artist, album, genre or mood. For genre or mood, pick "genres" and "artists" ONLY from these lists that fit the request:
  Genres: {genres}
  Artists: {artists}"""

def _shots(genres):
    calm = next((g for g in ("Ambient", "Chillout", "Chill", "Lounge", "Jazz", "Classical", "Trip-Hop", "Folk", "Acoustic", "Blues") if g in genres), genres[0] if genres else "")
    ex = [("put on my road trip playlist", {"action": "play_playlist", "name": "road trip"}),
          ("I'd like to hear the album Kind of Blue", {"action": "play_album", "name": "Kind of Blue"}),
          ("make a playlist with everything by this artist", {"action": "create_playlist", "name": "", "source": "artist"}),
          ("save what's queued as a playlist called Sunday", {"action": "create_playlist", "name": "Sunday", "source": "queue"}),
          ("make me a calm playlist for reading", {"action": "create_playlist", "name": "Reading", "source": "mood", "genres": [calm] if calm else [], "artists": []}),
          ("stick this track on my favourites playlist", {"action": "add_to_playlist", "playlist": "favourites", "song": ""}),
          ("take this one off the gym playlist", {"action": "remove_from_playlist", "playlist": "gym", "song": ""}),
          ("get rid of the old party playlist", {"action": "delete_playlist", "name": "old party"}),
          ("bring up my playlists", {"action": "show_playlists"}),
          ("my album collection is huge", {"action": "none"}), ("who made that playlist?", {"action": "none"}),
          ("I made a playlist for my mum yesterday", {"action": "none"})]
    out = []
    for u, a in ex: out += [{"role": "user", "content": u}, {"role": "assistant", "content": json.dumps(a)}]
    return out

def llm(text):
    genres, arts = genre_names(), top_artists()
    schema = {"type": "object", "required": ["action"], "properties": {
        "action": {"type": "string", "enum": ACTIONS}, "name": {"type": "string"}, "playlist": {"type": "string"}, "song": {"type": "string"},
        "source": {"type": "string", "enum": SOURCES},
        "genres": {"type": "array", "maxItems": 4, "items": {"type": "string", "enum": genres or ["none"]}},
        "artists": {"type": "array", "maxItems": 6, "items": {"type": "string", "enum": arts or ["none"]}}}}
    msgs = [{"role": "system", "content": SYSTEM.format(genres=", ".join(genres), artists=", ".join(arts))}] + _shots(genres) + [{"role": "user", "content": text}]
    try:
        import brain   # (lazy: brain imports screen, which libvoice does too)
        r = brain.other({"messages": msgs, "stream": False, "format": schema, "options": {"temperature": 0, "num_predict": 120}}, 15)
        d = json.loads(r["message"]["content"])
    except Exception:
        return None
    a = d.get("action") if d.get("action") in ACTIONS else "none"
    words = set(norm(text).split())
    if a == "none" or not words & (KEYWORDS | {"queue", "song", "track", "this"}): return None   # its own words must be there
    name, pl, song = str(d.get("name") or "").strip()[:60], str(d.get("playlist") or "").strip()[:60], str(d.get("song") or "").strip()[:80]
    try:
        if a in SHOW: return show(a)
        if a in ("play_playlist", "play_album", "play_artist"): return play(a[5:], name) if name else None
        if a == "add_to_playlist": return add_to(pl or name, song) if (pl or name) else None
        if a == "remove_from_playlist": return remove_from(pl or name, song) if (pl or name) else None
        if a == "delete_playlist": return delete(name or pl) if (name or pl) else None
        if a == "create_playlist":
            src = d.get("source") if d.get("source") in SOURCES else None
            gs = [g for g in d.get("genres") or [] if g in genres]; ars = [x for x in d.get("artists") or [] if x in arts]
            if src in ("genre", "mood") and not (gs or ars): return "lib-none", {"target": "say", "say": "I don't have music that fits that in the library."}
            if not src: return None
            return create(name, src, genres=gs, artist_names=ars)
    except music.NavidromeError as e:
        return "lib-none", {"target": "say", "say": f"The music server isn't working right now ({e})."}
    return None

# ---------------- executing (only after decide; creates/deletes come here only from a confirmed pending) ----------------
def execute(mc):
    op = mc["op"]
    if op == "play":
        return music.library_command({"cmd": mc["cmd"], "id": mc["id"], "shuffle": mc.get("shuffle")})
    if op == "add":
        music._post("updatePlaylist", {"playlistId": mc["playlist"], "songIdToAdd": [mc["songId"]]})
        return f"Added {mc['title']} to {mc['playlistName']}."
    if op == "create":
        name = music._name(mc["name"])
        music._post("createPlaylist", {"name": name, "songId": mc["songIds"][:music.MAX_PLAYLIST]})
        return f"Saved {name} with {len(mc['songIds'])} songs."
    if op == "remove":
        music._own(mc["playlist"]); music._post("updatePlaylist", {"playlistId": mc["playlist"], "songIndexToRemove": [mc["index"]]})
        return f"Removed it from {mc['playlistName']}."
    if op == "delete":
        music._own(mc["playlist"]); music._sub("deletePlaylist", id=mc["playlist"])
        return f"Deleted {mc['playlistName']}."
    return "Done."
