"""Who may see and change what in the drive (~/drive). The owner, the partner and Home (users.py) each have a folder:

    /Alex   the owner's     private unless he shares it
    /Robin  the partner's    private unless she shares it
    /Home  the house's: everyone sees it and may add to it

Each file or folder in /Alex or /Robin has one share level (users.SHARES), the three-position button next to it in Files:
private (only its owner), home (its owner + the dashboard), all (the owner, the partner and Home). A level set on a folder holds for
everything inside it, unless something inside has its own. Levels are kept in data/drive_shares.json {"/Robin/Recipes":
"all"}; nothing there = private. Anything outside the three folders (made straight in Filebrowser) counts as the house's.

Others only ever read what is shared with them; they write only in their own folder and in /Home. A folder of someone
else's is listed to you only as far as the way to what they shared ("/Robin" shows just "Recipes" if that is all she shared).
An item moved or renamed in Filebrowser loses its level (it is then private again, or its new folder's).
"""
import json, os, posixpath, threading
import config
import users

FOLDERS = {"owner": config.OWNER, "partner": config.PARTNER, "home": "Home"}
OWNER_OF = {v: k for k, v in FOLDERS.items()}
FILE = config.data("drive_shares.json")
_lock = threading.Lock()


def _load():
    try:
        with open(FILE) as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError): return {}


def _save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f, indent=1, sort_keys=True)
    os.chmod(tmp, 0o600); os.replace(tmp, FILE)


def norm(path):
    """"/Alex//a/" -> "/Alex/a" (callers have already refused ".." and control characters)."""
    p = posixpath.normpath("/" + str(path or "").strip("/"))
    return "/" if p in ("/", "//", ".") else p


def home_of(uid):
    """A user's own folder: "/Alex"."""
    return "/" + FOLDERS[uid]


def owner(path):
    """Whose a drive path is: "owner", "partner", "home"; the root and anything outside the three folders is the house's."""
    top = norm(path).strip("/").split("/")[0]
    return OWNER_OF.get(top, "home")


def level(path, shares=None):
    """The share level that holds for a path: its own, else its nearest folder's, else private."""
    shares = _load() if shares is None else shares
    p = norm(path)
    while True:
        if p in shares: return shares[p]
        if p == "/": return "private"
        p = posixpath.dirname(p)


def can_read(viewer, path, shares=None):
    o = owner(path)
    if viewer not in users.USERS: return False
    if o in (viewer, "home") or norm(path) == "/": return True
    return users.can_see(viewer, o, level(path, shares))


def _way_to_shared(viewer, path, shares):
    """Is something below `path` shared with `viewer`? (Then the folder is listed, as the way to it.)"""
    pre = norm(path).rstrip("/") + "/"
    return any(k.startswith(pre) and can_read(viewer, k, shares) for k in shares)


def can_list(viewer, path, shares=None):
    shares = _load() if shares is None else shares
    return can_read(viewer, path, shares) or _way_to_shared(viewer, path, shares)


def can_write(viewer, folder):
    """Add to a folder (upload, new folder): one's own, or the house's."""
    return viewer in users.USERS and owner(folder) in (viewer, "home") and norm(folder) != "/"


def place(viewer, path):
    """Where a write really goes: a path outside the three folders lands in the writer's own ("/Phone/x.jpg" from the owner's
    app's share sheet -> "/Alex/Phone/x.jpg"); the root itself is never written."""
    p = norm(path)
    if p.strip("/").split("/")[0] in OWNER_OF: return p
    return norm(home_of(viewer) + p)


def describe(viewer, path, shares=None):
    """What Files shows next to an item: {"owner", "owner_name", "share", "mine"} (mine: the share button is theirs)."""
    shares = _load() if shares is None else shares
    o = owner(path)
    return {"owner": o, "owner_name": users.USERS[o], "share": "all" if o == "home" else level(path, shares),
            "mine": o == viewer and o != "home"}


def filter_items(viewer, items, key="path"):
    """The listed items `viewer` may see (each as is, plus describe()'s fields)."""
    shares = _load()
    return [dict(x, **describe(viewer, x[key], shares)) for x in items if can_list(viewer, x[key], shares)]


def set_level(viewer, path, share):
    """The owner sets an item's share level -> True; False if it isn't theirs or the level isn't one."""
    p = norm(path)
    if share not in users.SHARES or owner(p) != viewer or viewer == "home": return False
    with _lock:
        d = _load()
        parent = level(posixpath.dirname(p), d) if p != home_of(viewer) else "private"
        if share == parent: d.pop(p, None)   # (the same as its folder's: nothing of its own to keep)
        else: d[p] = share
        _save(d)
    return True

