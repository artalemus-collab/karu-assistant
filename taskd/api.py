import os, json, secrets, queue, collections, urllib.parse
import config
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
import taskd, users

TOKEN = open(config.data("token")).read().strip()
app = FastAPI()

def row(r):
    d = dict(r); d["payload"] = json.loads(d["payload"])
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return d

@app.post("/tasks")
def create(body: dict, x_token: str = Header(""), authorization: str = Header("")):
    if not secrets.compare_digest(x_token or authorization.removeprefix("Bearer "), TOKEN): raise HTTPException(401, "bad token")
    kind = body.get("kind", "research")
    if kind not in taskd.HANDLERS: raise HTTPException(400, "unknown kind")
    return {"id": taskd.submit(kind, body.get("payload", {}))}

@app.get("/tasks")
def lst():
    return [row(r) for r in taskd.conn().execute("SELECT * FROM tasks WHERE kind!='health' ORDER BY created DESC LIMIT 20")]

@app.get("/tasks/{tid}")
def one(tid: str):
    r = taskd.conn().execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not r or r["kind"] == "health": raise HTTPException(404)
    return row(r)

PAGE = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>Tasks</title><style>body{font:15px system-ui;margin:12px;max-width:640px}
textarea,button{width:100%;font:inherit;padding:8px;margin:4px 0}.t{border:1px solid #8884;border-radius:8px;padding:8px;margin:8px 0}
.s{font-size:12px;opacity:.7}pre{white-space:pre-wrap}</style>
<h3>Ask the assistant</h3><textarea id=q rows=3 placeholder="Research question..."></textarea>
<button onclick=go()>Run in background</button><div id=list></div>
<script>
async function go(){let t=localStorage.tok||prompt("Token");localStorage.tok=t;
 let r=await fetch("/tasks",{method:"POST",headers:{"Content-Type":"application/json","X-Token":t},
 body:JSON.stringify({kind:"research",payload:{question:q.value}})});
 if(r.status==401){delete localStorage.tok;alert("Bad token")}else{q.value="";load()}}
function esc(s){return (s||"").replace(/[&<>]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]))}
async function load(){let d=await (await fetch("/tasks")).json();
 list.innerHTML=d.map(t=>`<div class=t><b>${esc(t.payload.question||t.kind)}</b>
 <div class=s>${t.id} · ${t.status} ${esc(t.progress)}</div>
 ${t.result&&t.result.answer?`<pre>${esc(t.result.answer)}</pre>`+(t.result.sources||[]).map(u=>`<div class=s><a href="${esc(u)}">${esc(u)}</a></div>`).join(""):""}
 ${t.error?`<pre>${esc(t.error)}</pre>`:""}</div>`).join("")}
load();setInterval(load,4000)
</script>"""

@app.get("/", include_in_schema=False)
def index():   # the dashboard is the one page now; the old page's tabs open in it as apps (/app?only=..., shell.py)
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/dash", status_code=302)

from pydantic import BaseModel, Field

class ResearchRequest(BaseModel):
    question: str = Field(description="The research question to investigate on the web")
    model: str = Field("", description="Optional. Leave empty. Use qwen2.5:7b-instruct only for hard questions")

@app.post("/research", operation_id="start_research_task",
          summary="Start a background web research task",
          description="Use this whenever the user asks to research something on the web. It runs in the background and returns a task id. The cited answer appears later on the task page.")
def start_research(req: ResearchRequest, authorization: str = Header(""), x_token: str = Header("")):
    if not secrets.compare_digest(x_token or authorization.removeprefix("Bearer "), TOKEN):
        raise HTTPException(401, "bad token")
    payload = {"question": req.question}
    if req.model: payload["model"] = req.model
    return {"id": taskd.submit("research", payload), "note": "Started. Progress and the answer appear at " + config.LOCAL_URL}

AGENTS = [
 {"id": "research", "name": "Research", "icon": "🔎", "kind": "research",
  "hint": "Searches the web, reads pages and cites its sources.",
  "placeholder": "What do you want to find out?",
  "examples": ["What is the latest stable Debian release?", "Compare Ollama and llama.cpp on CPU", "Tallest completed building in Europe"],
  "models": [{"id": "", "label": "Fast"}, {"id": "qwen2.5:7b-instruct", "label": "Accurate (slower)"}]},
]

@app.get("/agents")
def agents(): return AGENTS

@app.get("/api/tasks")
def tasks_filtered(kind: str = "", limit: int = 30, x_token: str = Header("")):
    if kind == "health" and not secrets.compare_digest(x_token, TOKEN): raise HTTPException(401, "token required")
    q = "SELECT * FROM tasks WHERE " + ("kind=? " if kind else "kind!='health' ") + "ORDER BY created DESC LIMIT ?"
    args = ((kind,) if kind else ()) + (min(limit, 100),)
    return [row(r) for r in taskd.conn().execute(q, args)]

# ---------------- chat ----------------
import sqlite3, threading, time, uuid, httpx
import music, intent, clarify, converse, heard, did
intent.brain.SERVES_LIVE = True   # (this process answers the owner: its turns don't wait for themselves, live.py)
from fastapi import Depends, Response
from fastapi.responses import StreamingResponse, FileResponse

CHATDB = config.data("chat.sqlite3")
OLL = config.service("ollama")

def chat_sys():
    """The persona system prompt, built from persona.py (~/karu/data/persona.json) so the assistant's name
    is edited in one place, not hard-coded here. Called per-request (not cached) so a rename takes effect
    immediately, same as the rest of persona.py."""
    import persona
    nm = persona.name()
    aliases = persona.persona().get("aliases") or []
    also = f" (it also still answers to {', '.join(aliases)}, an older name)" if aliases else ""
    return ("You are " + nm + ", a friendly, concise assistant running locally on the user's home server" + also + ". "
            "Answer directly and honestly; say when you are unsure. Reply in the language the user writes in. "
            "Most messages are just conversation or questions -- answer those normally, like any assistant would.\n"
            "You DO have real actions, carried out by a separate command router before you ever see the message (not by you writing code or "
            "fetching anything yourself) -- never say you can't browse the internet, can't open pages, can't play music or can't search YouTube; "
            f"all of these are things you ({nm}) can actually do: open a recipe; search the web; search and play a video or playlist on YouTube "
            "(\"play X on YouTube\"); play music from the home library; set what plays for the welcome-home and morning greetings (\"set this as "
            "my welcome home song\"); control the dashboard screen (camera mode, volume, lyrics, the map, fullscreen, muting your own voice); "
            "report the real current weather and forecast; report where someone in the household actually is right now (home, away, or which "
            "named place), from real presence tracking, never guessed; run a research, code or health task.\n"
            "A short note near the end of this system message, if present, states an action that was just carried out (or attempted) for real, "
            "a moment before this conversation turn -- not something you are doing now and not something to repeat word for word. Trust it "
            "completely (never contradict or second-guess it, e.g. never say \"I didn't actually open a recipe\" right after it says you did), "
            "and when the user reacts to it (\"you did it!\", \"play another one\", \"why didn't that work\"), respond to that reaction in your "
            "own plain words -- a short, natural reaction, not a restatement of the note.\n"
            "Only when the user's own message clearly reads as a request for one of the actions above, and nothing happened for it (no such "
            "note, and no action already answered this turn), say so plainly (\"I didn't catch that as a command\") and suggest 2-3 concrete "
            "phrasings that would work, picked to fit what they seem to want, for example: \"play <artist> on YouTube\", \"open a recipe for "
            "<dish>\", \"search the web for <topic>\". Never say this for an ordinary question or comment that was never a request in the "
            "first place -- just answer it. Never claim you tried and failed; you were simply not asked to do anything this message understood "
            "as a command.\n"
            "You never write recipes from memory, not even a short one, and you never invent facts, links, names, video titles or search "
            "results -- if the user wants one of those, that goes through the real search/recipe/YouTube action above, not through you.")

def cdb():
    c = sqlite3.connect(CHATDB, timeout=30); c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""CREATE TABLE IF NOT EXISTS convs(id TEXT PRIMARY KEY,title TEXT,model TEXT,created REAL,updated REAL);
    CREATE TABLE IF NOT EXISTS msgs(id INTEGER PRIMARY KEY AUTOINCREMENT,conv TEXT,role TEXT,content TEXT,created REAL);""")
    if "owner" not in {r[1] for r in c.execute("pragma table_info(convs)")}:   # each person's own chats; those from before were the owner's
        c.execute("alter table convs add column owner TEXT NOT NULL DEFAULT 'owner'"); c.commit()
    intent.brain.memdb().close()   # the memories' table (owner, share): brain.memdb
    return c

def auth(request: Request, authorization: str = Header(""), x_token: str = Header("")):
    """The owner only (his phone, settings, admin). The partner's or Home's token gets 403, not 401: their apps keep their token."""
    if not secrets.compare_digest(x_token or authorization.removeprefix("Bearer "), TOKEN):
        if (u := users.who(x_token, authorization)): users.seen(u, request); raise HTTPException(403, f"only {config.OWNER}'s Karu can do that")
        raise HTTPException(401, "bad token")
    users.seen("owner", request)

OPT = dict(dependencies=[Depends(auth)], include_in_schema=False)          # The owner only
HOUSE = dict(dependencies=[Depends(users.member)], include_in_schema=False)  # The owner, the partner and Home (the household's things)


PHONE_ELSEWHERE = "That's something for a phone: ask me in the Karu app on your own phone."


def phone_cid(who):
    """Each person's "Phone" chat (their app's voice conversation): the owner's is "phone" (as before), the partner's "phone-partner"."""
    return "phone" if who in ("owner", "", None) else "phone-" + who


def _conv(db, cid, who):
    """A chat of `who`'s, or 404 (someone else's chats are as if not there)."""
    c = db.execute("select * from convs where id=? and owner=?", (cid, who)).fetchone()
    if not c: raise HTTPException(404)
    return c

@app.get("/chat/models", **HOUSE)
def chat_models():
    try: ms = httpx.get(OLL + "/api/tags", timeout=10).json()["models"]
    except Exception: ms = []
    return sorted([{"name": m["name"], "gb": round(m["size"] / 1e9, 1)} for m in ms], key=lambda x: x["name"])

@app.get("/chat/convs", **HOUSE)
def chat_convs(me: dict = Depends(users.member)):
    return [dict(r) for r in cdb().execute("select * from convs where owner=? order by updated desc limit 60", (me["id"],))]

@app.post("/chat/convs", **HOUSE)
def chat_new(body: dict, me: dict = Depends(users.member)):
    db = cdb(); cid = uuid.uuid4().hex[:8]; now = time.time()
    db.execute("insert into convs(id,title,model,created,updated,owner) values(?,?,?,?,?,?)", (cid, "New chat", body.get("model", ""), now, now, me["id"])); db.commit()
    return {"id": cid}

@app.get("/chat/convs/{cid}", **HOUSE)
def chat_get(cid: str, me: dict = Depends(users.member)):
    db = cdb(); c = _conv(db, cid, me["id"])
    # role='system' rows are action-memory notes for the chat model only (see intent._action_note); never shown or spoken.
    return {"conv": dict(c), "msgs": [dict(r) for r in db.execute("select role,content from msgs where conv=? and role!='system' order by id", (cid,))]}

@app.delete("/chat/convs/{cid}", **HOUSE)
def chat_del(cid: str, me: dict = Depends(users.member)):
    db = cdb(); _conv(db, cid, me["id"]); db.execute("delete from msgs where conv=?", (cid,)); db.execute("delete from convs where id=?", (cid,)); db.commit()
    return {"ok": True}

# Memories are per user (brain.memdb): each shows its owner and share level; only the owner moves the share button
# (private / home / all), and Home's are everyone's (anyone may forget them).
@app.get("/chat/memory", include_in_schema=False)
def mem_list(me: dict = Depends(users.member)):
    return [{k: r[k] for k in ("id", "text", "source", "owner", "share", "mine", "can_forget")} | {"owner_name": users.USERS.get(r["owner"], r["owner"])}
            for r in intent.brain.mem_rows(me["id"], limit=500)]

@app.post("/chat/memory", include_in_schema=False)
def mem_add(body: dict, me: dict = Depends(users.member)):
    t = (body.get("text") or "").strip()[:200]
    if t and intent.brain.mem_add(t, me["id"], body.get("share") or "private", source="added"): intent.brain.rewarm_soon(me["id"])
    return {"ok": True}

@app.patch("/chat/memory/{mid}", include_in_schema=False)
def mem_share(mid: int, body: dict, me: dict = Depends(users.member)):
    if not intent.brain.mem_set_share(mid, str(body.get("share") or ""), me["id"]): raise HTTPException(403, "only its owner can share it")
    intent.brain.rewarm_soon(me["id"])
    return {"ok": True}

@app.delete("/chat/memory/{mid}", include_in_schema=False)
def mem_del(mid: int, me: dict = Depends(users.member)):
    if not intent.brain.mem_forget(mid, me["id"]): raise HTTPException(403, "that one isn't yours to forget")
    intent.brain.rewarm_soon(me["id"])
    return {"ok": True}

# Learning waits for a quiet spell: it runs on the brain's model, and Ollama does one thing at a time with one cache, so
# the brain must then re-read its own ~900-token prompt and tools (measured 2026-11-07: the turn after a learning call
# took 23.5 s instead of ~1.3 s; it ran after every third message, right when the owner was likely to speak again).
LEARN_QUIET = 90   # seconds with no message in any chat
_learn = {"cids": set(), "timer": None, "lock": threading.Lock(), "upto": {}}

def learn_later(cid=None):
    """Learn from chat cid once no message has come for LEARN_QUIET s; every message (any chat) pushes it back."""
    with _learn["lock"]:
        if cid: _learn["cids"].add(cid)
        if _learn["timer"]: _learn["timer"].cancel()
        _learn["timer"] = None
        if not _learn["cids"]: return
        t = _learn["timer"] = threading.Timer(LEARN_QUIET, _learn_now); t.daemon = True; t.start()

def _learn_now():
    with _learn["lock"]:
        cids, _learn["cids"], _learn["timer"] = _learn["cids"], set(), None
    for cid in cids: learn(cid)   # (brain.other puts the brain's prompt, new memories and all, back in the cache after)

intent.brain.rewarm_soon()   # after a restart too, before the first turn

def conv_history(cid):
    """A chat so far, as the talker sees it (converse.py): trimmed converse.STEP messages at a time, so its start, and
    Ollama's cache of it, stay put between turns."""
    db = cdb()
    n = db.execute("select count(*) from msgs where conv=? and role!='system'", (cid,)).fetchone()[0]
    return [{"role": r["role"], "content": r["content"]} for r in db.execute(
        "select role,content from msgs where conv=? and role!='system' order by id limit -1 offset ?",
        (cid, max(0, (n - 12) // converse.STEP * converse.STEP)))]

def heard_fix(cid, text):
    """A spoken turn set right by what Karu just said in chat cid (heard.py: "that treasure?" after "the pressure is 969")."""
    db = cdb()
    last = db.execute("select id,content from msgs where conv=? and role='assistant' order by id desc limit 1", (cid,)).fetchone()
    if not last: return text
    prev = db.execute("select content from msgs where conv=? and role='user' and id<? order by id desc limit 1", (cid, last["id"])).fetchone()
    return heard.fix(text, last["content"], prev["content"] if prev else "")

def _warm_talker():
    import time as _t
    _t.sleep(30)   # (after the router's warm-up: one at a time is quicker)
    try: converse.warm(conv_history("phone"))
    except Exception: pass
threading.Thread(target=_warm_talker, daemon=True).start()

AUTO_LEARN = False   # off since 2026-11-11: the small model kept what was said as "facts" ("Perfect", "maybe", "I'm hungry", Karu's
                     # own lines), 37 of them, none true or lasting, and they were read into every prompt. He now remembers
                     # only what he's asked to (brain.memory_command: "remember that ..."). The old ones: ~/archive/mems-auto-2026-11-11.json

def learn(cid):
    if not AUTO_LEARN: return
    try:
        db = cdb()
        last = db.execute("select max(id) from msgs where conv=? and role='user'", (cid,)).fetchone()[0]
        if not last or _learn["upto"].get(cid) == last: return   # nothing said since the last time
        _learn["upto"][cid] = last
        rows = db.execute("select role,content from msgs where conv=? and role!='system' order by id desc limit 6", (cid,)).fetchall()[::-1]
        convo = "\n".join(f"{r['role']}: {r['content'][:500]}" for r in rows)
        prompt = ("From this conversation, list durable facts the USER stated about themselves (name, work, projects, "
                  "preferences, setup). One per line, no numbering. Only what the user actually said, never guesses or "
                  "what the assistant said. Skip health, money and other sensitive things. If nothing, output NONE.\n\n" + convo)
        r = intent.brain.other({"stream": False, "think": False, "options": {"num_predict": 150},
                                "messages": [{"role": "user", "content": prompt}]}, 300, background=True)
        for line in r["message"]["content"].splitlines():
            line = line.strip(" -•*\t")
            if 3 < len(line) < 200 and line.upper() != "NONE":
                db.execute("insert or ignore into mems(text,source,created) values(?,?,?)", (line, "auto", time.time()))
        db.commit()
    except Exception:
        pass

@app.post("/chat/convs/{cid}/send", **HOUSE)
def chat_send(cid: str, body: dict, x_token: str = Header(""), authorization: str = Header("")):
    who = users.who(x_token, authorization) or "home"   # whose turn (memories...); internal callers pass the token they checked
    users.SPEAKER.set(who)   # (for phone.remote below; decide() sets it again in its own thread)
    import phone; phone.OWNER.set(who)   # (whose phone data: contacts, calendar)
    text = (body.get("text") or "").strip(); model = body.get("model") or intent.brain.MODEL
    if body.get("voice"): text = heard_fix(cid, text)   # (said, not typed: what Whisper heard, set right by the conversation)
    if model == "llama3.2:3b": model = intent.brain.MODEL   # the old default, still saved in some browsers
    if not text: raise HTTPException(400, "empty")
    learn_later()   # someone's talking: learning waits
    db = cdb(); c = _conv(db, cid, who)   # (only one's own chats)
    # the conversation so far (never the silent action-memory notes), taken before this message is inserted: the talker
    # reads all of it, the router only the last exchange ("play it", "the second one", "no, the other one")
    prior = conv_history(cid)
    note_row = db.execute("select id,content from msgs where conv=? and role='system' order by id desc limit 1", (cid,)).fetchone()
    just_did = note_row["content"] if note_row and not db.execute(   # the latest action, while nothing's been said since
        "select 1 from msgs where conv=? and role='assistant' and id>?", (cid, note_row["id"])).fetchone() else None
    now = time.time()
    db.execute("insert into msgs(conv,role,content,created) values(?,?,?,?)", (cid, "user", text, now))
    title = text[:42] if c["title"] == "New chat" else c["title"]
    db.execute("update convs set title=?, model=?, updated=? where id=?", (title, model, now, cid))
    db.commit()   # ("remember that ...": intent.decide -> brain.memory_run, which answers "Okay, I'll remember that")
    mems = intent.brain.mems(who)   # (the same list brain.warm() keeps in Ollama's cache)
    # asked at home (dashboard, this web app) for something on the owner's phone: alarms, texts, calls, its music...
    # (the phone app's own turns come with from=phone and were already looked at by phone.answer)
    import phone
    # only the owner's own Karu reaches his phone; anyone else asking for phone things here (texts, calls, alarms) is told to
    # use their own phone: the dashboard is Home's and has none
    mine = None if body.get("from") == "phone" else phone.remote(text) if who == "owner" else \
        (PHONE_ELSEWHERE, None) if phone.answer(text, home=True) else None
    # the brain's own chat replies come out a sentence at a time while it writes them, so they can be spoken at once
    live = not mine and model == intent.brain.MODEL
    pieces, DONE, FILLER = queue.Queue(), object(), object()

    def late(say, buttons, note):
        """An action that finished after the turn (intent._split): kept in the chat, then said where the owner is."""
        d3 = cdb()
        d3.execute("insert into msgs(conv,role,content,created) values(?,?,?,?)", (cid, "assistant", say, time.time()))
        if note: d3.execute("insert into msgs(conv,role,content,created) values(?,?,?,?)", (cid, "system", note, time.time()))
        d3.commit()
        if body.get("_late"): body["_late"](say, buttons)   # a call: at its next pause (call.py)
        elif body.get("from") == "phone": phone.notify(persona.name(), say, tag="karu-late")
        else: inbox.push("say", {"text": say})

    def decide():
        """-> (say, buttons, note, chat_reply, streamed, action): what code or the brain answered, before any chat model;
        action: what the phone app does (music asked on the phone plays there)."""
        users.SPEAKER.set(who); phone.OWNER.set(who)   # (this runs in a thread or the response's iterator: neither has the route's context)
        if mine:
            did.log(text, mine[0], where="phone")
            return mine[0], clarify.buttons(mine[0]), None, False, False, None
        try: say, buttons, note = intent.handle(text, history=prior, mems=mems, on_text=pieces.put if live else None,   # commands (and, with the brain, plain chat) answer here
                                                on_wait=(lambda w: pieces.put((FILLER, w))) if live else None, chat_note=just_did,
                                                stop=body.get("_stop"), on_late=late,   # (_stop, _late: call.py's, never from JSON)
                                                where="phone" if body.get("from") == "phone" else None,
                                                media=str(body.get("media") or "")[:80])
        except music.NavidromeError as e: say, buttons, note = f"Sorry, the music server isn't working right now ({e}).", [], None
        except HTTPException as e: say, buttons, note = f"Sorry, music isn't available: {e.detail}.", [], None
        return say, buttons, note, intent.last_route() == "brain-chat", intent.last_streamed(), intent.last_action()

    def answered():
        """The reply as NDJSON lines: the brain's sentences as they come, then its buttons; or a chat model's (chat())."""
        if live:
            def run():
                try: pieces.put((DONE, decide()))
                except Exception as e: pieces.put((DONE, ("Sorry, something went wrong: " + str(e)[:120], [], None, False, False, None)))
            users.thread(run)
            while True:
                it = pieces.get()
                if isinstance(it, tuple) and it[0] is DONE: res = it[1]; break
                if isinstance(it, tuple) and it[0] is FILLER: yield json.dumps({"filler": it[1]}) + "\n"; continue   # said, not shown
                yield json.dumps({"t": it + " "}) + "\n"
        else: res = decide()
        say, buttons, note, chat_reply, streamed, action = res
        if chat_reply and model != intent.brain.MODEL: say = None   # a model picked in the app's menu answers chat itself
        if not say:
            yield from chat(); return
        d2 = cdb()
        d2.execute("insert into msgs(conv,role,content,created) values(?,?,?,?)", (cid, "assistant", say, time.time()))
        if chat_reply: learn_later(cid)
        if note:   # a silent action-memory note: context for the chat model's future turns, never shown or spoken
            d2.execute("insert into msgs(conv,role,content,created) values(?,?,?,?)", (cid, "system", note, time.time()))
        d2.execute("update convs set updated=? where id=?", (time.time(), cid)); d2.commit()
        if not streamed: yield json.dumps({"t": say}) + "\n"
        if buttons: yield json.dumps({"buttons": buttons}) + "\n"
        if action: yield json.dumps({"action": action}) + "\n"   # (the phone app: /phone/talk, call.py)
        yield json.dumps({"done": True, "music": True}) + "\n"

    def chat():
        # action-memory notes are folded into the system prompt as plain facts, never as a turn in the conversation
        # itself -- a small local model shown "played X" as if it were a chat turn tends to just continue in the
        # same style back (or invent a second one), instead of responding to it naturally. Only the very latest one
        # is kept, and only while it's genuinely "just now": once a real chat reply has happened after it, it's
        # already been reacted to (or the conversation moved on), so it isn't resurfaced as if it just happened.
        db = cdb()   # (this runs while the reply streams, maybe on another thread than the request's connection)
        last_action = None
        note_row = db.execute("select id,content from msgs where conv=? and role='system' order by id desc limit 1", (cid,)).fetchone()
        if note_row and db.execute("select count(*) from msgs where conv=? and role='assistant' and id>?", (cid, note_row["id"])).fetchone()[0] == 0:
            last_action = (note_row["content"],)
        hist = [{"role": r["role"], "content": r["content"]} for r in
                db.execute("select role,content from msgs where conv=? and role!='system' order by id desc limit 20", (cid,))][::-1]
        sysmsg = (chat_sys()
                  + (("\nThings the user told you earlier (use only when relevant; never mention this list):\n- " + "\n- ".join(mems)) if mems else "")
                  + (f"\nThe most recent action, just now: {last_action[0]}" if last_action else ""))
        msgs = [{"role": "system", "content": sysmsg}] + hist

        mine = model == intent.brain.MODEL   # the brain's model with another prompt: its settings, its cache back after (brain.other)
        opts = {"keep_alive": intent.brain.KEEP_ALIVE, "options": {"num_ctx": intent.brain.NUM_CTX}} if mine else {"keep_alive": "15m"}

        def gen():
            out, err = [], None
            try:
                with httpx.stream("POST", OLL + "/api/chat", timeout=httpx.Timeout(900, connect=10),
                                  json={"model": model, "messages": msgs, "stream": True, "think": False, **opts}) as r:
                    for line in r.iter_lines():
                        if not line: continue
                        d = json.loads(line)
                        if d.get("error"): err = str(d["error"])[:200]; break
                        t = d.get("message", {}).get("content", "")
                        if t: out.append(t); yield json.dumps({"t": t}) + "\n"
                        if d.get("done"): break
            except Exception as e:
                err = str(e)[:200]
            finally:
                if mine: intent.brain.rewarm_soon()
                reply = "".join(out).strip()
                if reply:
                    d2 = cdb()
                    d2.execute("insert into msgs(conv,role,content,created) values(?,?,?,?)", (cid, "assistant", reply, time.time()))
                    d2.execute("update convs set updated=? where id=?", (time.time(), cid)); d2.commit()
                    learn_later(cid)
            if err: yield json.dumps({"err": err}) + "\n"
            yield json.dumps({"done": True}) + "\n"
        yield from gen()

    return StreamingResponse(answered(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})

@app.get("/chat.js", include_in_schema=False)
def chat_js():
    return Response(open(config.code("chat.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

# ---------------- agents, models, health ----------------
import re
from fastapi import Request

AGENTS[0]["defaultModel"] = "qwen3.5:4b"
AGENTS += [
 {"id": "code", "name": "Code", "icon": "🛠", "kind": "code", "defaultModel": "qwen2.5-coder:7b",
  "hint": "Writes and tests code in an isolated container (no internet). Files are kept in ~/karu/workspaces/<project>.",
  "placeholder": "What should it build or fix?",
  "examples": ["Write a Python script that prints the first 10 squares, then run it", "Build a small command-line todo app with a test"]},
 {"id": "health", "name": "Health", "icon": "🩺", "kind": "health", "defaultModel": "qwen2.5:7b-instruct",
  "hint": "Explains health information and lab results in plain language. Not a doctor. Private: viewing needs your token.",
  "placeholder": "Ask about your results or notes (attach files below)",
  "examples": ["Explain what these lab values mean and what to ask my doctor", "Summarise the trends in this CSV"]},
]

@app.get("/models/status", include_in_schema=False)
def models_status():
    try:
        inst = [{"name": m["name"], "gb": round(m["size"] / 1e9, 1)} for m in httpx.get(OLL + "/api/tags", timeout=5).json()["models"]]
        ps = [{"name": m["name"], "gb": round(m.get("size", 0) / 1e9, 1), "until": m.get("expires_at", "")}
              for m in httpx.get(OLL + "/api/ps", timeout=5).json().get("models", [])]
    except Exception:
        inst, ps = [], []
    avail = 0.0
    try:
        for l in open("/proc/meminfo"):
            if l.startswith("MemAvailable"): avail = round(int(l.split()[1]) / 1048576, 1)
    except Exception: pass
    return {"installed": sorted(inst, key=lambda x: x["name"]), "loaded": ps, "avail_gb": avail}

@app.post("/models/unload", **OPT)
def models_unload(body: dict):
    httpx.post(OLL + "/api/generate", json={"model": body.get("name", ""), "keep_alive": 0}, timeout=30)
    return {"ok": True}

@app.post("/api/run", **OPT)
def api_run(body: dict):
    kind = body.get("kind")
    if kind not in ("research", "code", "health"): raise HTTPException(400, "unknown kind")
    q = (body.get("question") or "").strip()
    if not q: raise HTTPException(400, "empty question")
    p = {"question": q}
    for k in ("model", "project", "files"):
        if body.get(k): p[k] = body[k]
    return {"id": taskd.submit(kind, p)}

@app.post("/health/upload", **OPT)
async def health_upload(request: Request, name: str):
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(name))[:80] or "file"
    data = await request.body()
    if len(data) > 20 * 1024 * 1024: raise HTTPException(413, "file too large (20 MB max)")
    d = config.root("health/uploads"); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, base), "wb").write(data)
    return {"name": base}

@app.get("/agents.js", include_in_schema=False)
def agents_js():
    return Response(open(config.code("agents.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

# ---------------- voice (local Whisper + Piper over Wyoming) ----------------
import asyncio, io, wave, logging
import speech, persona, voice_filter

# A dedicated, always-flushing logger (same reason as faces.py's: taskd-api's service has no PYTHONUNBUFFERED, and
# a bare logging.getLogger() without its own handler relies on root-logger propagation that doesn't reach the
# journal here) -- never logs audio, just which alias/hallucination/silence check fired and the numbers behind it.
voice_log = logging.getLogger("voice")
if not voice_log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("voice: %(message)s"))
    voice_log.addHandler(_h)
    voice_log.setLevel(logging.INFO)
    voice_log.propagate = False

# The dashboard and the automations engine poll these every few seconds: ~130k journal lines a day of "200 OK".
# Their failures still show; everything else is logged as before.
QUIET_POLLS = {"/dash/events", "/dash/state", "/automations/report", "/automations/people"}
class _QuietPolls(logging.Filter):
    def filter(self, r):
        a = r.args if isinstance(r.args, tuple) and len(r.args) == 5 else None   # uvicorn: (client, method, path, http, status)
        return not (a and str(a[2]).split("?", 1)[0] in QUIET_POLLS and isinstance(a[4], int) and a[4] < 400)
logging.getLogger("uvicorn.access").addFilter(_QuietPolls())

@app.post("/voice/wake-hit", **HOUSE)
async def voice_wake_hit(body: dict):
    """wake.js calls this after a wake-word match, so alias/edit-distance tuning can happen from the journal
    instead of guessing -- only the matched alias word and distance, never the rest of the sentence or audio."""
    alias = str(body.get("alias") or "")[:40]
    distance = body.get("distance")
    voice_log.info(f"wake word matched: alias={alias!r} distance={distance!r}")
    return {"ok": True}

@app.post("/voice/transcribe", **HOUSE)
async def voice_transcribe(request: Request, language: str = ""):
    language = language.strip().lower()
    if language and not re.fullmatch(r"auto|[a-z]{2,3}", language): raise HTTPException(400, "bad language")
    pcm = await request.body()
    if len(pcm) > 6 * 1024 * 1024: raise HTTPException(413, "recording too long")
    return {"text": await whisper(pcm, language)}

async def whisper(pcm, language=""):
    """16 kHz mono 16-bit PCM -> text, "" when it was too quiet or a known hallucination (/voice/transcribe, /phone/talk)."""
    from wyoming.client import AsyncTcpClient
    from wyoming.asr import Transcribe, Transcript
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    filt = persona.filters()
    reject, duration_ms, rms = voice_filter.is_too_quiet(pcm, filt)
    if reject:
        voice_log.info(f"voice/transcribe: rejected before Whisper (too short/quiet): "
                        f"duration_ms={duration_ms:.0f} rms={rms:.4f}")
        return ""

    # explicit default: English, not auto-detect (the container's own --language en already defaults this way,
    # but being explicit here doesn't depend on that staying true). "auto" falls back to the container's own
    # default language rather than triggering real per-utterance detection -- the Wyoming server only lets a
    # request SELECT a language or fall back to its configured default, it can't force auto-detect against a
    # server configured with a fixed default language. A genuinely non-English clip needs an explicit code.
    whisper_language = None if language == "auto" else (language or "en")
    async def go():
        async with AsyncTcpClient(*config.service("whisper")) as c:
            await c.write_event(Transcribe(language=whisper_language).event())
            await c.write_event(AudioStart(rate=16000, width=2, channels=1).event())
            for i in range(0, len(pcm), 4096):
                await c.write_event(AudioChunk(rate=16000, width=2, channels=1, audio=pcm[i:i + 4096]).event())
            await c.write_event(AudioStop().event())
            while True:
                ev = await c.read_event()
                if ev is None: return ""
                if Transcript.is_type(ev.type): return Transcript.from_event(ev).text
    try: text = await asyncio.wait_for(go(), 90)
    except Exception as e: raise HTTPException(502, "speech recognition failed: " + str(e)[:120])
    text = (text or "").strip()
    if text and voice_filter.is_hallucination(text, filt):
        voice_log.info(f"voice/transcribe: dropped a known hallucination pattern (duration_ms={duration_ms:.0f} rms={rms:.4f})")
        return ""
    return text

def _pronounce(text):
    """Respell names for the voice only (data/pronunciations.json); what is shown on screen stays as it is."""
    import re
    try:
        with open(config.data("pronunciations.json")) as f:
            m = json.load(f)
    except Exception:
        return text
    for word, say in m.items():
        text = re.sub(r"\b" + re.escape(word) + r"\b", say, text, flags=re.I)
    return text

def _pronounce(text):
    """Respell names for the voice only (data/pronunciations.json); what is shown on screen stays as it is."""
    import re
    try:
        with open(config.data("pronunciations.json")) as f:
            m = json.load(f)
    except Exception:
        return text
    for word, say in m.items():
        text = re.sub(r"\b" + re.escape(word) + r"\b", say, text, flags=re.I)
    return text

# short clips said again and again (intent.FILLERS, "Yes?", "Paused.") straight from memory: Piper takes ~0.3-1 s each
_clips = collections.OrderedDict()
CLIP_MAX, CLIP_CHARS = 120, 80

@app.post("/voice/speak", **HOUSE)
async def voice_speak(body: dict):
    """Text -> WAV. The language is guessed (speech.detect) and a Piper voice picked from ~/karu/data/voice.json;
    without a voice for that language the default voice reads it and X-Voice-Note says so."""
    from wyoming.client import AsyncTcpClient
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    from wyoming.tts import Synthesize, SynthesizeVoice
    text = (body.get("text") or "").strip()[:600]
    if not text: raise HTTPException(400, "empty")
    lang = str(body.get("lang") or "").lower()[:2] or speech.detect(text)
    text = _pronounce(text)
    key = (text, lang)
    if key in _clips:
        _clips.move_to_end(key)
        wav, hdrs = _clips[key]
        return Response(wav, media_type="audio/wav", headers=hdrs)
    async def go(voice):
        rate, width, ch, frames = 22050, 2, 1, []
        async with AsyncTcpClient(*config.service("piper")) as c:
            await c.write_event(Synthesize(text=text, voice=SynthesizeVoice(name=voice) if voice else None).event())
            while True:
                ev = await c.read_event()
                if ev is None or ev.type == "error": break
                if AudioStart.is_type(ev.type):
                    a = AudioStart.from_event(ev); rate, width, ch = a.rate, a.width, a.channels
                elif AudioChunk.is_type(ev.type): frames.append(AudioChunk.from_event(ev).audio)
                elif AudioStop.is_type(ev.type): break
        audio = b"".join(frames)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(ch); w.setsampwidth(width); w.setframerate(rate); w.writeframes(audio)
        return buf.getvalue(), len(audio)
    voice, note = await speech.pick(lang), ""
    try:
        wav, n = await asyncio.wait_for(go(voice), 60)
        if voice and not n:   # that voice isn't available in the container
            wav, n = await asyncio.wait_for(go(None), 60); voice = None
        if lang != "en" and not voice:
            note = f"No {speech.LANG_NAMES.get(lang, lang)} voice is installed, so I read this with the default voice."
    except Exception as e: raise HTTPException(502, "speech synthesis failed: " + str(e)[:120])
    hdrs = {"X-Voice-Lang": lang, "X-Voice": voice or "default", "X-Voice-Note": note,
            "Access-Control-Expose-Headers": "X-Voice-Lang, X-Voice, X-Voice-Note"}
    if len(text) <= CLIP_CHARS and n:
        _clips[key] = (wav, hdrs)
        while len(_clips) > CLIP_MAX: _clips.popitem(last=False)
    return Response(wav, media_type="audio/wav", headers=hdrs)

async def piper_stream(text, lang=""):
    """Text -> (rate, 16-bit mono PCM chunk)s as Piper makes them, for call mode (call.py): the voice and names as
    /voice/speak, the default voice if that language's isn't there. Short clips come from /voice/speak's memory."""
    from wyoming.client import AsyncTcpClient
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    from wyoming.tts import Synthesize, SynthesizeVoice
    text = text.strip()[:600]
    if not text: return
    lang = (lang or "")[:2] if (lang or "")[:2] in speech.LANG_NAMES and lang != "en" else speech.detect(text)
    said = _pronounce(text)
    hit = _clips.get((said, lang))
    if hit:
        with wave.open(io.BytesIO(hit[0])) as w: yield w.getframerate(), w.readframes(w.getnframes())
        return
    for voice in dict.fromkeys([await speech.pick(lang), None]):
        n = 0
        try:
            async with AsyncTcpClient(*config.service("piper")) as c:
                await c.write_event(Synthesize(text=said, voice=SynthesizeVoice(name=voice) if voice else None).event())
                rate = 22050
                while True:
                    ev = await asyncio.wait_for(c.read_event(), 30)
                    if ev is None or ev.type == "error": break
                    if AudioStart.is_type(ev.type): rate = AudioStart.from_event(ev).rate
                    elif AudioChunk.is_type(ev.type):
                        a = AudioChunk.from_event(ev).audio; n += len(a); yield rate, a
                    elif AudioStop.is_type(ev.type): break
        except Exception:
            pass
        if n: return


CUT = " \u2026 [cut off]"


def mark_cut(cid, since, said):
    """Karu was cut off (call.py): his reply in chat cid, from after `since`, becomes what was heard of it, marked so
    the talker knows it didn't finish (converse.py). Only the reply that starts with what he said (another call or
    turn on the same chat may have written since). False until the chat has that reply."""
    db = cdb()
    head = re.sub(r"\s+", " ", (said or "").strip())[:60]
    row = next((r for r in db.execute("select id,content from msgs where conv=? and role='assistant' and created>=? order by id desc limit 6",
                                      (cid, since - 1)) if head and re.sub(r"\s+", " ", r["content"]).startswith(head)), None)
    if not row: return False
    if not row["content"].endswith(CUT):
        db.execute("update msgs set content=? where id=?", ((said or "").strip() + CUT, row["id"])); db.commit()
    return True


def phone_conv(who="owner"):
    """`who`'s "Phone" chat, made if it isn't there yet -> its id."""
    cid = phone_cid(who); db = cdb()
    if not db.execute("select 1 from convs where id=?", (cid,)).fetchone():
        db.execute("insert into convs(id,title,model,created,updated,owner) values(?,'Phone',?,?,?,?)", (cid, intent.brain.MODEL, time.time(), time.time(), who))
        db.commit()
    return cid


def keep_turn(cid, text, say):
    """A turn answered without chat_send (a call's goodbye), kept in its chat."""
    if cid == "phone" or cid.startswith("phone-"): return keep_phone_turn(text, say, cid)
    db = cdb(); now = time.time()
    if not db.execute("select 1 from convs where id=?", (cid,)).fetchone(): return
    db.executemany("insert into msgs(conv,role,content,created) values(?,?,?,?)", [(cid, "user", text, now), (cid, "assistant", say, now)])
    db.execute("update convs set updated=? where id=?", (now, cid)); db.commit()


def keep_phone_turn(text, say, cid=None):
    """A phone command and its answer (phone.answer), in that person's "Phone" chat (default: this turn's speaker's)."""
    cid = cid or phone_conv(users.speaker())
    db = cdb(); now = time.time()
    db.executemany("insert into msgs(conv,role,content,created) values(?,?,?,?)", [(cid, "user", text, now), (cid, "assistant", say, now)])
    db.execute("update convs set updated=? where id=?", (now, cid)); db.commit()


@app.on_event("startup")
async def _warm_fillers():
    """The fillers ready before anyone waits for one (in the background: Piper may still be starting)."""
    async def go():
        for f in intent.ALL_FILLERS:
            try: await voice_speak({"text": f, "lang": "en"})
            except Exception: pass
    asyncio.create_task(go())

@app.get("/voice.js", include_in_schema=False)
def voice_js():
    return Response(open(config.code("voice.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/call.js", include_in_schema=False)
def call_js():
    return Response(open(config.code("call.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/wake.js", include_in_schema=False)
def wake_js():
    return Response(open(config.code("wake.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/karu.js", include_in_schema=False)
def karu_js():
    return Response(open(config.code("karu.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/autoview.js", include_in_schema=False)
def autoview_js():
    return Response(open(config.code("autoview.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/library.js", include_in_schema=False)
def library_js():
    return Response(open(config.code("library.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/music.js", include_in_schema=False)
def music_js():
    return Response(open(config.code("music.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/camctl.js", include_in_schema=False)
def camctl_js():
    return Response(open(config.code("camctl.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/dashx.js", include_in_schema=False)
def dashx_js():
    return Response(open(config.code("dashx.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/youtube.js", include_in_schema=False)
def youtube_js():
    return Response(open(config.code("youtube.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/faces.js", include_in_schema=False)
def faces_js():
    return Response(open(config.code("faces.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/sky.js", include_in_schema=False)
def sky_js():
    return Response(open(config.code("sky.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/scene.js", include_in_schema=False)
def scene_js():   # weather/time-of-day backgrounds (Background: Weather); no data in it
    return Response(open(config.code("scene.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/karustage.js", include_in_schema=False)
def karustage_js():   # Karu's mound and night lantern (dashboard)
    return Response(open(config.code("karustage.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/village.js", include_in_schema=False)
def village_js():   # The owner and the partner's avatars walking between Home, Work and Friends on Karu's stage (dashboard)
    return Response(open(config.code("village.js")).read(), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@app.get("/scene-preview", response_class=HTMLResponse, include_in_schema=False)
def scene_preview():   # every scene side by side (static drawing code only, nothing private)
    return HTMLResponse(open(config.code("scene_preview.html"), encoding="utf-8").read(), headers={"Cache-Control": "no-cache"})

# ---------------- dashboard ----------------
from fastapi.staticfiles import StaticFiles
FOX_DIR = config.code("fox")
for _s in ("sleep", "wait", "speak", "impatient", "excited"): os.makedirs(os.path.join(FOX_DIR, _s), exist_ok=True)
app.mount("/fox", StaticFiles(directory=FOX_DIR), name="fox")
import dashdata
HA_TOKEN_FILE = dashdata.HA_TOKEN_FILE   # kept as a name here too: other code in this file may reference it

@app.get("/dash", response_class=HTMLResponse, include_in_schema=False)
def dash_page():
    import persona
    html = open(config.code("dash.html"), encoding="utf-8").read()
    html = html.replace("__PAGE_VERSION__", inbox.page_version())   # the page sends it back; an old tab is told to reload
    persona_json = json.dumps(persona.persona()).replace("<", "\\u003c")   # never break out of the <script> tag
    html = html.replace("__HOME_JSON__", json.dumps(config.page()).replace("<", "\\u003c"))   # names, time zone, place (config.py)
    return html.replace("__PERSONA_JSON__", persona_json)   # the assistant's name, see persona.py

@app.get("/fox-index", include_in_schema=False)
def fox_index():
    out = {}
    for s in os.listdir(FOX_DIR):
        d = os.path.join(FOX_DIR, s)
        if os.path.isdir(d):
            fs = sorted(f for f in os.listdir(d) if f.lower().endswith((".png", ".svg", ".webp", ".gif")))
            if len(fs) >= 2: out[s] = [f"/fox/{s}/{f}" for f in fs]
    return out

@app.get("/dash/people", **HOUSE)
def dash_people():
    return dashdata.people()

BG_DIR = config.code("backgrounds")
BG_NAME = re.compile(r"(dawn|day|dusk|night)\.(jpg|webp)")
@app.get("/dash/backgrounds", include_in_schema=False)
def dash_backgrounds():
    """Optional photos for the dashboard backdrop: backgrounds/{dawn,day,dusk,night}.{jpg,webp}, with a version query."""
    files = {}
    try: names = sorted(os.listdir(BG_DIR))
    except OSError: names = []
    for n in names:
        m = BG_NAME.fullmatch(n)
        if m and m[1] not in files:
            files[m[1]] = f"/dash/bg/{n}?v={int(os.stat(os.path.join(BG_DIR, n)).st_mtime)}"
    return {"files": files}

@app.get("/dash/bg/{name}", include_in_schema=False)
def dash_bg(name: str):
    if not BG_NAME.fullmatch(name) or not os.path.isfile(os.path.join(BG_DIR, name)): raise HTTPException(404)
    return FileResponse(os.path.join(BG_DIR, name), media_type="image/webp" if name.endswith(".webp") else "image/jpeg",
                        headers={"Cache-Control": "public, max-age=604800"})   # the ?v= query changes when the file does

@app.get("/dash/station", **HOUSE)
def dash_station():
    """The house's own weather station (dashdata.station): the button by the little house on the dashboard."""
    return dashdata.station()

@app.get("/dash/did", **HOUSE)
def dash_did():
    """What Karu did today, newest first (did.py): the dashboard's "Karu today" panel and the phone's widget."""
    return {"items": did.today()}

@app.get("/dash/weather", include_in_schema=False)
def dash_weather():
    """See dashdata.weather() -- shared with the chat/voice "what's the weather" answer (intent.py)."""
    try: return dashdata.weather()
    except Exception: raise HTTPException(502, "weather unavailable")

# ---------------- music (Navidrome; see music.py) ----------------
app.include_router(music.protected, dependencies=[Depends(users.member)], include_in_schema=False)   # any user: the house's music, each their own taste
app.include_router(music.public, include_in_schema=False)
if config.MUSIC_DIR:   # Karu Music, a project of its own, running in here (config.py found it)
    import musiclite
    musiclite.configure(TOKEN)
    app.include_router(musiclite.protected, dependencies=[Depends(auth)], include_in_schema=False)
    app.include_router(musiclite.public, include_in_schema=False)
app.include_router(intent.router, dependencies=[Depends(users.member)], include_in_schema=False)

# ---------------- navigator (web/recipe/YouTube; see nav.py) ----------------
import nav
app.include_router(nav.router, dependencies=[Depends(users.member)], include_in_schema=False)

# ---------------- YouTube browser: search, playlists, resolve, automation song choices; see ytbrowse.py ----------------
import ytbrowse
app.include_router(ytbrowse.router, dependencies=[Depends(users.member)], include_in_schema=False)
if config.TUBE_DIR:   # Karu-tube, a project of its own, running in here
    import tube
    app.include_router(tube.router, include_in_schema=False)   # each route checks: any user's token, or a phone's Karu-tube key
    app.include_router(tube.public, include_in_schema=False)   # the page (/tube/): it asks for a key
    tube.start()

# ---------------- dashboard inbox (voice UI commands, automations; see inbox.py) ----------------
import inbox
app.include_router(inbox.router, dependencies=[Depends(users.member)], include_in_schema=False)
import screen   # dashboard screen control (see screen.py)
app.include_router(screen.router, dependencies=[Depends(users.member)], include_in_schema=False)

# ---------------- automations: the engine is its own process (automations/engine.py); see autobridge.py ----------------
import autobridge
app.include_router(autobridge.router, dependencies=[Depends(users.member)], include_in_schema=False)
import reminders   # kombucha & co: the dates; automations/reminders.py does the reminding
app.include_router(reminders.router, dependencies=[Depends(users.member)], include_in_schema=False)
import agenda      # the household calendar (dashboard, voice, Telegram)
app.include_router(agenda.router, dependencies=[Depends(users.member)], include_in_schema=False)

# ---------------- local face recognition (OpenCV YuNet + SFace); see faces.py ----------------
import faces
app.include_router(faces.router, dependencies=[Depends(users.member)], include_in_schema=False)

# ---------------- shared lists (shopping, todo); see lists.py ----------------
import lists
app.include_router(lists.router, dependencies=[Depends(users.member)], include_in_schema=False)

# ---------------- the Karu phone app (~/karu/android): data it syncs, push-to-talk; see phone.py ----------------
import phone
app.include_router(phone.router, dependencies=[Depends(auth)], include_in_schema=False)
app.include_router(phone.house, include_in_schema=False)   # each person's own phone sync and photos (phone.OWNER)
app.include_router(phone.public, include_in_schema=False)
import hub         # the app's Photos (Immich), Home (HA), Music, Calendar and Files screens
app.include_router(hub.router, dependencies=[Depends(users.member)], include_in_schema=False)
app.include_router(hub.files_router, include_in_schema=False)   # the drive: any user's token, each sees their own (drive.py)
app.include_router(hub.photos_router, include_in_schema=False)   # photos: each person's own Immich key; Home sees albums shared with it
import glance      # the app's main screen: greeting, weather, next event, people, server; and Karu himself
app.include_router(glance.router, dependencies=[Depends(users.member)], include_in_schema=False)
app.include_router(glance.public, include_in_schema=False)
import phonemodels # the speech model the app downloads for itself; see phonemodels.py
app.include_router(phonemodels.router, dependencies=[Depends(auth)], include_in_schema=False)
import control     # voice control of the phone (the app's ControlService); see control.py
app.include_router(control.router, dependencies=[Depends(auth)], include_in_schema=False)
import call        # call mode: one open line to Karu, voice both ways (WebSocket /call; its own token check)
app.include_router(call.public, include_in_schema=False)
import monitor     # server watch: alerts to the phone app; see monitor.py
monitor.start()

@app.post("/phone/said", **OPT)
def phone_said(body: dict):
    """Commands the phone did by itself (LocalCommands), told afterwards, maybe much later: they belong in the "Phone" chat too."""
    db = cdb()
    if not db.execute("select 1 from convs where id='phone'").fetchone():
        db.execute("insert into convs(id,title,model,created,updated) values('phone','Phone',?,?,?)", (intent.brain.MODEL, time.time(), time.time()))
    now = time.time(); n = 0
    for it in (body.get("items") or [])[:50]:
        text, reply = str(it.get("text") or "").strip()[:2000], str(it.get("reply") or "").strip()[:2000]
        try: at = min(float(it.get("at") or now), now)
        except (TypeError, ValueError): at = now
        if text and reply:
            db.executemany("insert into msgs(conv,role,content,created) values(?,?,?,?)", [("phone", "user", text, at), ("phone", "assistant", reply, at)])
            n += 1
    db.execute("update convs set updated=? where id='phone'", (now,)); db.commit()
    voice_log.info(f"phone said: {n} done on the phone")
    return {"ok": True, "n": n}


@app.post("/phone/wake-check", **HOUSE)
async def phone_wake_check(request: Request, language: str = ""):
    """The phone's engine thinks it heard "hey Karu" (WakeService): 16 kHz mono PCM -> does Whisper? The audio and the words
    aren't kept or logged, as with wake.js; a match logs only the alias that matched."""
    import wakeword
    language = language.strip().lower()
    if language and not re.fullmatch(r"auto|[a-z]{2,3}", language): raise HTTPException(400, "bad language")
    pcm = await request.body()
    if len(pcm) > 1024 * 1024: raise HTTPException(413, "too long")
    m = wakeword.match(await whisper(pcm, language), language or "en", any_accent=True)
    if m: voice_log.info(f"phone wake word matched: alias={m['alias']!r} distance={m['distance']!r}")
    return {"wake": bool(m), "rest": m["rest"] if m else ""}


@app.post("/phone/hear", **HOUSE)
async def phone_hear(request: Request, language: str = ""):
    """What's been said so far, while it's being said (the app's LiveText): 16 kHz mono PCM -> text. Not kept, and no turn."""
    language = language.strip().lower()
    if language and not re.fullmatch(r"auto|[a-z]{2,3}", language): raise HTTPException(400, "bad language")
    pcm = await request.body()
    if len(pcm) > 2 * 1024 * 1024: raise HTTPException(413, "too long")
    return {"text": (await whisper(pcm, language)).strip()}


@app.post("/phone/talk", **HOUSE)
async def phone_talk(request: Request, language: str = ""):
    """One push-to-talk turn from the phone: 16 kHz mono PCM (or JSON {"text"} for a tapped button) -> what was heard,
    Karu's reply and, for "text X ..." / "call X", an action the app carries out. Kept in the "Phone" chat, so the
    web app shows the same conversation."""
    who = users.who(request.headers.get("x-token", ""), request.headers.get("authorization", "")) or "home"
    users.SPEAKER.set(who); phone.OWNER.set(who)   # (phone.answer: whose drive, contacts, calendar)
    cid = phone_cid(who)     # (their own "Phone" chat)
    language = language.strip().lower()
    if language and not re.fullmatch(r"auto|[a-z]{2,3}", language): raise HTTPException(400, "bad language")
    mine = None
    # the start of this sentence, held by the app because it wasn't over ("..., and..."): the two go together
    before = urllib.parse.unquote(request.headers.get("x-phone-before", ""))[:1000].strip()
    more_ok = request.headers.get("x-phone-more-ok") == "1"   # the app (4.6+) can listen on for the rest
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await request.json()
        text = (before + " " + str(body.get("text") or "").strip()[:2000]).strip()
        if body.get("local") and text and more_ok and phone.unfinished(text):   # not over yet: the app listens on
            return {"heard": text, "reply": "", "action": None, "buttons": [], "more": True}
        if body.get("local") and text:   # the phone's own Whisper: enough for a command, or send the audio after all
            if request.headers.get("x-phone-cut") == "1" and phone.stop_only(text):
                return {"heard": text, "reply": "", "action": None, "buttons": []}
            t0 = time.time()
            mine = await asyncio.to_thread(phone.from_phone_ears, text, request.headers.get("x-phone-media", "")[:80])
            voice_log.info(f"phone turn: {re.sub(r'[^a-z0-9=. ]', '', request.headers.get('x-phone-turn', ''))[:70]} route={'command' if mine else 'need_audio'} server={time.time() - t0:.1f}s")
            if not mine: return {"need_audio": True, "heard": text, "reply": "", "action": None, "buttons": []}
    else:
        pcm = await request.body()
        if len(pcm) > 6 * 1024 * 1024: raise HTTPException(413, "recording too long")
        t0 = time.time()
        text = (before + " " + (await whisper(pcm, language)).strip()).strip()
        # how the phone's recording ended, and Whisper's share of the wait: no words
        voice_log.info(f"phone turn: {re.sub(r'[^a-z0-9=. ]', '', request.headers.get('x-phone-turn', ''))[:70]} whisper={time.time() - t0:.1f}s")
    if not text: return {"heard": "", "reply": "", "action": None, "buttons": []}
    text = heard_fix(cid, text)   # (what Whisper heard, set right by what Karu just said)
    if more_ok and phone.unfinished(text):   # not over yet: the app listens on
        return {"heard": text, "reply": "", "action": None, "buttons": [], "more": True}
    if request.headers.get("x-phone-cut") == "1" and phone.stop_only(text):   # "stop" to cut Karu off: he has, nothing more
        return {"heard": text, "reply": "", "action": None, "buttons": []}
    phone_conv(who)
    mine = mine or await asyncio.to_thread(phone.answer, text, request.headers.get("x-phone-media", "")[:80])
    if mine:
        say, action = mine
        keep_phone_turn(text, say, cid)
        did.log(text, say, where="phone")
        return {"heard": text, "reply": say, "action": action, "buttons": clarify.buttons(say)}
    resp = await asyncio.to_thread(chat_send, cid, {"text": text, "from": "phone", "media": request.headers.get("x-phone-media", "")[:80]},
                                   request.headers.get("x-token", ""), request.headers.get("authorization", ""))

    async def lines():
        """The reply as chat_send writes it: {"t"} pieces (a sentence at a time from the brain), then the whole answer."""
        reply, buttons, err, action = [], [], None, None
        async for line in resp.body_iterator:
            for ln in (line.decode() if isinstance(line, bytes) else line).splitlines():
                if not ln.strip(): continue
                d = json.loads(ln)
                if d.get("filler"): yield {"filler": d["filler"]}
                if d.get("t"): reply.append(d["t"]); yield {"t": d["t"]}
                if d.get("buttons"): buttons = d["buttons"]
                if d.get("action"): action = d["action"]
                if d.get("err"): err = d["err"]
        yield {"heard": text, "reply": "".join(reply).strip() or ("Sorry, something went wrong: " + err if err else ""),
               "action": action, "buttons": buttons, "done": True}
    if request.headers.get("x-phone-stream") == "1":   # the app (4.1+) says each sentence as it comes, one JSON per line
        async def ndjson():
            yield json.dumps({"heard": text}) + "\n"
            async for d in lines(): yield json.dumps(d) + "\n"
        return StreamingResponse(ndjson(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})
    async for d in lines(): pass
    d.pop("done"); return d

# ---------------- Telegram: alerts to the family group, lists from the group; see telegram.py ----------------
import telegram
app.include_router(telegram.router, dependencies=[Depends(auth)], include_in_schema=False)
telegram.start()   # background long-poll thread; idles until data/telegram.json has a token
import features
app.include_router(features.router, dependencies=[Depends(auth)], include_in_schema=False)
import cloud
app.include_router(cloud.router, dependencies=[Depends(auth)], include_in_schema=False)
import guide
app.include_router(guide.router, dependencies=[Depends(users.member)], include_in_schema=False)
import shell   # the dashboard as a shell: apps in windows (shell.js), the old page one app at a time (/app)
app.include_router(shell.public, include_in_schema=False)
app.include_router(shell.router, dependencies=[Depends(users.member)], include_in_schema=False)
import share       # share links to drive files: /s/... is public through Funnel, the rest needs the token (share.py)
app.include_router(share.router, include_in_schema=False)   # (any user's token: each route checks it, users.member)
app.include_router(share.public, include_in_schema=False)

@app.get("/guide", response_class=HTMLResponse, include_in_schema=False)
def guide_page():
    """Karu by buttons, and what he can do with its switches (guide.html): the dashboard's menu and the app's Guide tab."""
    return HTMLResponse(open(config.code("guide.html"), encoding="utf-8").read(), headers={"Cache-Control": "no-cache"})
import jobs
app.include_router(jobs.router, dependencies=[Depends(auth)], include_in_schema=False)
jobs.start()       # The owner's hours on his job sites, from where his phone is (jobs.py)
import debrief
debrief.start()    # the evening's questions about the day's sites, and Sunday's hours (debrief.py)
import meals
meals.start()      # "What are we eating today?" in the group, every day (meals.py)
app.include_router(users.router, include_in_schema=False)   # The owner, the partner, Home: each route checks its own token (users.py)
