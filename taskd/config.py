"""Everything that is about YOUR home rather than about Karu: names, time zone, place, addresses, folders.

It is read once, at start, from config.json next to the taskd folder (copy config.example.json), or from the file named
in KARU_CONFIG. Anything left out keeps the default below. Restart the services after a change.
Secrets (tokens, API keys) never go in here: they each have their own file in the data folder, see docs/INSTALL.md.
"""
import json, os, re, sys
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the folder that holds taskd/, data/, android/

DEFAULTS = {
    "owner": {"name": "Alex", "home_assistant": "", "also_heard_as": []},
    "partner": {"name": "Robin", "home_assistant": "", "also_heard_as": []},
    "household": "",                      # who lives here, in a few words, for Karu to know: "Alex and Robin, and their dog Biscuit"
    "dog": "",                            # its name, and it walks about on the dashboard's street
    "apps": [],                           # more sites for the dashboard's menu: [{"name", "icon", "url", "words", "outside"}]
    "about_owner": "",                    # one or two sentences the cloud answers may use: "Alex is a carpenter; assume ..."
    "timezone": "Etc/UTC",
    "place": {"name": "", "latitude": 0.0, "longitude": 0.0},   # used until Home Assistant's own home zone answers
    "never_picked": [],                   # music styles never chosen on their own, e.g. ["rap", "dance"]: asking by name still works
    "recipe_sites": ["allrecipes.com"],   # looked at first, in this order ("marmiton.org", "750g.com", "bbcgoodfood.com"...)
    "watch": ["taskd-worker", "taskd-automations", "ollama", "docker"],   # systemd services the server watch keeps an eye on
    "server": {
        "local_url": "http://127.0.0.1:8700",   # how Karu's own parts reach the API (what uvicorn listens on)
        "url": "http://127.0.0.1:8700",         # what your phones and the dashboard open (https for the microphone)
        "public_url": "",                       # only if you put /s/, /lite/ or /tube/ on the internet
        "proxies": ["127.0.0.1", "::1"],        # addresses your reverse proxy connects from
        "home_networks": ["100.64.0.0/10"],     # who counts as home behind the proxy (Tailscale; add your LAN, "192.168.1.0/24", if the proxy serves it)
    },
    "services": {
        "ollama": "http://127.0.0.1:11434",
        "home_assistant": "http://127.0.0.1:8123",
        "navidrome": "http://127.0.0.1:4533/music",
        "immich": "http://127.0.0.1:2283",
        "filebrowser": "http://127.0.0.1:8090",
        "whisper": ["127.0.0.1", 10300],
        "piper": ["127.0.0.1", 10200],
    },
    "paths": {
        "data": "data",                   # (relative ones are inside Karu's folder)
        "karu_music": "", "karu_tube": "",   # where those two are, if not next to Karu's folder
        "drive": "~/drive",
        "music": "~/music",
        "music_uploads": "~/music-uploads",
        "navidrome_db": "~/navidrome/data/navidrome.db",
        "piper_voices": "~/piper-data",
    },
}


def _merge(a, b):
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = _merge(a[k], v) if isinstance(a.get(k), dict) and isinstance(v, dict) else v
    return out


def _load():
    path = os.environ.get("KARU_CONFIG") or os.path.join(ROOT, "config.json")
    try:
        with open(path, encoding="utf-8") as f: return _merge(DEFAULTS, json.load(f))
    except FileNotFoundError: return _merge(DEFAULTS, {})
    except ValueError as e: sys.exit(f"{path} isn't valid JSON: {e}")


C = _load()


def path(name):
    """One of "paths" above, as a full path."""
    p = os.path.expanduser(C["paths"][name])
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def data(*parts): return os.path.join(path("data"), *parts)
def code(*parts): return os.path.join(ROOT, "taskd", *parts)
def root(*parts): return os.path.join(ROOT, *parts)
def service(name): return C["services"][name].rstrip("/") if isinstance(C["services"][name], str) else tuple(C["services"][name])


os.makedirs(path("data"), mode=0o700, exist_ok=True)


def _beside(key, name):
    """Karu Music and Karu-tube are projects of their own. Installed next to Karu (or where "paths" says), they run inside
    it: same address, same key. -> the folder with its code, or None: Karu works without them."""
    for p in ([path(key)] if C["paths"][key] else [os.path.join(os.path.dirname(ROOT), name)]):
        if os.path.exists(os.path.join(p, "server", "app.py")):
            sys.path.append(os.path.join(p, "server"))   # (last: Karu's own config.py, users.py and address.py win)
            return os.path.join(p, "server")


MUSIC_DIR, TUBE_DIR = _beside("karu_music", "karu-music"), _beside("karu_tube", "karu-tube")

OWNER, PARTNER = C["owner"]["name"], C["partner"]["name"]
HOUSEHOLD = C["household"] or f"{OWNER} and {PARTNER}"
ABOUT_OWNER = C["about_owner"].strip()
TZ_NAME = C["timezone"]
TZ = ZoneInfo(TZ_NAME)
PLACE, LAT, LON = C["place"]["name"], float(C["place"]["latitude"]), float(C["place"]["longitude"])
IN_PLACE = f" in {PLACE}" if PLACE else ""
LOCAL_URL, URL = C["server"]["local_url"].rstrip("/"), C["server"]["url"].rstrip("/")
PUBLIC_URL = (C["server"]["public_url"] or C["server"]["url"]).rstrip("/")
PROXIES = set(C["server"]["proxies"])
# Home Assistant's person names -> the names Karu uses, for those that differ
HA_NAMES = {p["home_assistant"]: p["name"] for p in (C["owner"], C["partner"]) if p["home_assistant"]}
# what speech recognition writes for the partner's name (kept away from the wake word)
HEARD = [PARTNER.lower(), *(x.lower() for x in C["partner"]["also_heard_as"])]
# both names, for regular expressions: (?:alex|robin)
NAMES_RE = "|".join(re.escape(n.lower()) for n in dict.fromkeys([OWNER, PARTNER, *C["owner"]["also_heard_as"], *C["partner"]["also_heard_as"], *HA_NAMES]))
OWNER_RE, PARTNER_RE = re.escape(OWNER.lower()), re.escape(PARTNER.lower())


def page():
    """What the dashboard's own pages need to know (window.KARU_HOME)."""
    return {"tz": TZ_NAME, "lat": LAT, "lon": LON, "people": [OWNER, PARTNER], "names": HA_NAMES, "dog": C["dog"], "apps": C["apps"],
            "music": bool(MUSIC_DIR), "tube": bool(TUBE_DIR)}
