"""Shared lists (shopping, todo, ...) for the household: by voice/chat (brain.py tools), from the Telegram group
(telegram.py) and on the dashboard's "Today" widget.

Stored in ~/karu/data/lists.sqlite3. A list exists once created (create()) or as soon as something is added
to it, and stays (empty) until deleted; names are normalized ("Shopping list", "the shopping" -> "shopping").
The last change can be undone once (undo()). Items are matched loosely on remove/check
("milk" removes "Milk (2L)") so a slightly different spoken phrasing still finds them.

Items can be ticked off by hand (the app, the dashboard: "done"); a ticked item stays, struck through, until
"Clear ticked", and voice/Telegram see only the ones not ticked (adding a ticked item again unticks it).

    GET    /lists                    {"lists": {"shopping": [{"id", "text", "by", "created", "done"}, ...], ...}}
    POST   /lists/{name}/items       {"items": ["milk", "eggs"], "by": "Alex"}
    POST   /lists/{name}             create an empty list        DELETE /lists/{name}   delete a list and its items
    PATCH  /lists/{name}             {"name": "new name"}        rename
    DELETE /lists/{name}/items/{id}
    PATCH  /lists/{name}/items/{id}  {"text"?, "done"?, "list"?}   edit, tick/untick, move to another list
    DELETE /lists/{name}/done        remove the ticked items
"""
import os, re, sqlite3, time, difflib
import config
from fastapi import APIRouter, HTTPException

DB = config.data("lists.sqlite3")
DEFAULT = "shopping"
ALIASES = {"groceries": "shopping", "grocery": "shopping", "shop": "shopping", "courses": "shopping",
           "to do": "todo", "to-do": "todo", "todos": "todo", "tasks": "todo", "chores": "todo"}
router = APIRouter()


def _db():
    c = sqlite3.connect(DB, timeout=10); c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, list TEXT, text TEXT, by TEXT, created REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS lists(name TEXT PRIMARY KEY, created REAL)")
    if "done" not in {r[1] for r in c.execute("PRAGMA table_info(items)")}:
        c.execute("ALTER TABLE items ADD COLUMN done INTEGER NOT NULL DEFAULT 0")
    c.execute("INSERT OR IGNORE INTO lists(name,created) SELECT DISTINCT list, min(created) FROM items GROUP BY list")
    return c

_last = {}   # the most recent change, for undo(): {"kind", "list", ...}


def _remember(**kw):
    _last.clear(); _last.update(kw)


def norm_list(name):
    """'the Shopping list' -> 'shopping'; empty -> DEFAULT."""
    n = re.sub(r"[^\w\- ]+", " ", str(name or "").lower())
    n = re.sub(r"\b(?:the|my|our|list|lists)\b", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    return ALIASES.get(n, n)[:30] or DEFAULT


def _clean_item(t):
    t = re.sub(r"^\s*(?:some|a|an|the|more)\s+", "", str(t or "").strip(), flags=re.I)
    return t.strip(" .,;!")[:80]


def items(name=DEFAULT):
    """The items not ticked off."""
    with _db() as c:
        return [dict(r) for r in c.execute("select id,text,by,created from items where list=? and not done order by id", (norm_list(name),))]


def all_lists():
    """Every list with all its items, ticked ones too (done: true)."""
    with _db() as c:
        out = {r["name"]: [] for r in c.execute("select name from lists order by created")}
        for r in c.execute("select id,list,text,by,created,done from items order by id"):
            out.setdefault(r["list"], []).append({**{k: r[k] for k in ("id", "text", "by", "created")}, "done": bool(r["done"])})
        return out


def add(name, new_items, by=""):
    """-> the list of item texts actually added (duplicates already on the list are skipped)."""
    name = norm_list(name)
    have = {i["text"].lower() for i in items(name)}
    added = []
    with _db() as c:
        c.execute("insert or ignore into lists(name,created) values(?,?)", (name, time.time()))
        for t in new_items if isinstance(new_items, (list, tuple)) else [new_items]:
            t = _clean_item(t)
            if not t or t.lower() in have: continue
            if c.execute("update items set done=0 where id=(select min(id) from items where list=? and done and lower(text)=?)",
                         (name, t.lower())).rowcount:   # ticked off before: back on the list
                have.add(t.lower()); added.append(t); continue
            c.execute("insert into items(list,text,by,created) values(?,?,?,?)", (name, t, str(by or "")[:30], time.time()))
            have.add(t.lower()); added.append(t)
    if added: _remember(kind="add", list=name, items=added)
    return added


def _find(name, text):
    cur = items(name); t = _clean_item(text).lower()
    if not t: return None
    for i in cur:
        if i["text"].lower() == t: return i
    for i in cur:
        if t in i["text"].lower() or i["text"].lower() in t: return i
    best = difflib.get_close_matches(t, [i["text"].lower() for i in cur], n=1, cutoff=0.7)
    return next((i for i in cur if best and i["text"].lower() == best[0]), None)


def remove(name, texts):
    """-> (removed texts, not-found texts)."""
    name = norm_list(name); done, missing = [], []
    for t in texts if isinstance(texts, (list, tuple)) else [texts]:
        i = _find(name, t)
        if not i: missing.append(_clean_item(t)); continue
        with _db() as c: c.execute("delete from items where id=?", (i["id"],))
        done.append(i["text"])
    if done: _remember(kind="remove", list=name, items=done)
    return done, missing


def clear(name):
    name = norm_list(name); old = [i["text"] for i in items(name)]
    with _db() as c: n = c.execute("delete from items where list=?", (name,)).rowcount
    if old: _remember(kind="clear", list=name, items=old)
    return n


def exists(name):
    with _db() as c: return bool(c.execute("select 1 from lists where name=?", (norm_list(name),)).fetchone())


def create(name):
    """-> True if created, False if it already existed."""
    name = norm_list(name)
    with _db() as c: made = c.execute("insert or ignore into lists(name,created) values(?,?)", (name, time.time())).rowcount == 1
    if made: _remember(kind="create", list=name)
    return made


def delete(name):
    """Delete a list and its items. -> number of items it had, or None if there was no such list."""
    name = norm_list(name)
    if not exists(name): return None
    old = [i["text"] for i in items(name)]
    with _db() as c:
        c.execute("delete from items where list=?", (name,)); c.execute("delete from lists where name=?", (name,))
    _remember(kind="delete", list=name, items=old)
    return len(old)


def edit(name, iid, text=None, done=None, to=None):
    """Change one item by id: its text, ticked or not, or move it to the list `to` (created if needed).
    -> the item as all_lists() shows it, or None if there's no such item on that list."""
    name = norm_list(name)
    with _db() as c:
        r = c.execute("select id,text,done from items where id=? and list=?", (iid, name)).fetchone()
        if not r: return None
        if text is not None:
            t = _clean_item(text)
            if not t: raise ValueError("the item needs some text")
            c.execute("update items set text=? where id=?", (t, iid))
        if done is not None: c.execute("update items set done=? where id=?", (1 if done else 0, iid))
        if to is not None and norm_list(to) != name:
            to = norm_list(to)
            c.execute("insert or ignore into lists(name,created) values(?,?)", (to, time.time()))
            c.execute("update items set list=? where id=?", (to, iid))
        r = c.execute("select id,list,text,by,created,done from items where id=?", (iid,)).fetchone()
    return {**{k: r[k] for k in ("id", "list", "text", "by", "created")}, "done": bool(r["done"])}


def clear_done(name):
    """Remove the ticked items. -> how many."""
    name = norm_list(name)
    with _db() as c:
        old = [r[0] for r in c.execute("select text from items where list=? and done", (name,))]
        c.execute("delete from items where list=? and done", (name,))
    if old: _remember(kind="clear", list=name, items=old)
    return len(old)


def rename(old, new):
    """-> None if ok, else a reason sentence."""
    old, new = norm_list(old), norm_list(new)
    if not exists(old): return f"There's no {old} list."
    if exists(new): return f"There's already a {new} list."
    with _db() as c:
        c.execute("update lists set name=? where name=?", (new, old)); c.execute("update items set list=? where list=?", (new, old))
    _remember(kind="rename", list=new, old=old)
    return None


def undo():
    """Reverse the most recent change, once. -> a sentence saying what was undone."""
    d = dict(_last); _last.clear()
    k, name = d.get("kind"), d.get("list")
    if not k: return "Nothing to undo."
    if k == "add":
        with _db() as c:
            for t in d["items"]: c.execute("delete from items where id=(select max(id) from items where list=? and text=?)", (name, t))
        _last.clear(); return f"Took {join(d['items'])} back off the {name} list."
    if k in ("remove", "clear", "delete"):
        create(name); add(name, d["items"]); _last.clear()
        return f"Brought back the {name} list." if k == "delete" else f"Put {join(d['items'])} back on the {name} list."
    if k == "create":
        with _db() as c: c.execute("delete from lists where name=? and not exists(select 1 from items where list=?)", (name, name))
        return f"Removed the new {name} list."
    if k == "rename":
        rename(name, d["old"]); _last.clear(); return f"Renamed it back to {d['old']}."
    return "Nothing to undo."


def join(words):
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def read_sentence(name=DEFAULT):
    name = norm_list(name); cur = [i["text"] for i in items(name)]
    if not cur: return f"The {name} list is empty."
    return f"The {name} list has {len(cur)} item{'s' if len(cur) != 1 else ''}: {join(cur)}."


# ---------------- HTTP (dashboard widget, app) ----------------
@router.get("/lists")
def lists_get():
    return {"lists": all_lists()}


@router.post("/lists/{name}/items")
def lists_add(name: str, body: dict):
    new = body.get("items")
    if isinstance(new, str): new = [new]
    if not isinstance(new, list) or not all(isinstance(x, str) for x in new): raise HTTPException(400, "items: list of text")
    return {"added": add(name, new, body.get("by") or ""), "list": norm_list(name)}


@router.post("/lists/{name}")
def lists_create(name: str):
    return {"created": create(name), "list": norm_list(name)}


@router.delete("/lists/{name}")
def lists_delete(name: str):
    n = delete(name)
    if n is None: raise HTTPException(404)
    return {"deleted": norm_list(name), "items": n}


@router.patch("/lists/{name}")
def lists_rename(name: str, body: dict):
    if not str(body.get("name") or "").strip(): raise HTTPException(400, "name: the new name")
    why = rename(name, str(body["name"]))
    if why: raise HTTPException(409 if "already" in why else 404, why)
    return {"list": norm_list(body.get("name"))}


@router.delete("/lists/{name}/done")
def lists_clear_done(name: str):
    return {"removed": clear_done(name), "list": norm_list(name)}


@router.patch("/lists/{name}/items/{iid}")
def lists_edit(name: str, iid: int, body: dict):
    try:
        it = edit(name, iid, body.get("text"), body.get("done"), body.get("list"))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    if not it: raise HTTPException(404, "no such item on that list")
    return {"item": it}


@router.delete("/lists/{name}/items/{iid}")
def lists_del(name: str, iid: int):
    with _db() as c:
        if not c.execute("delete from items where id=? and list=?", (iid, norm_list(name))).rowcount: raise HTTPException(404)
    return {"ok": True}
