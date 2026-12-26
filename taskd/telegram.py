"""Telegram: alerts go to a family group instead of (or as well as) phone notifications, and the group can
manage the shared lists (lists.py). Outbound HTTPS only (long polling getUpdates) -- no port is opened.

Setup (once):
  1. In Telegram, talk to @BotFather: /newbot, then /setprivacy -> Disable (so the bot sees plain "add milk"
     messages in the group, not only /commands).
  2. Put the bot token in ~/karu/data/telegram.json as {"token": "123:ABC..."} (never printed or logged).
  3. Restart taskd-api, add the bot to the family group and send /bind there. That group is now the only
     chat the bot listens to or writes to (saved in data/telegram_settings.json, together with "alerts").

In the group:  add milk, eggs  |  +milk  |  remove milk  |  -milk  |  bought milk  |  list  |  shopping list
               /add /remove /list [name] /clear [name] /help   (a list name in front: "todo: call the bank")
               /bind moves the bot to this chat (only whoever bound it can move it); /unbind there releases it

settings "alerts": "telegram" (default once bound: phone notifications from automations go to the group
instead), "both" (group and phone), or "phone" (Telegram is never used for alerts).
"""
import os, re, json, time, threading, logging
import config
import httpx
from fastapi import APIRouter, HTTPException
import lists, persona, reminders, agenda

TOKEN_FILE = config.data("telegram.json")
SETTINGS_FILE = config.data("telegram_settings.json")
API = "https://api.telegram.org/bot{}/{}"
log = logging.getLogger("telegram")
router = APIRouter()
_status = {"running": False, "last_error": "", "bot": ""}


def _token():
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f: return str(json.load(f).get("token") or "").strip()
    except (OSError, ValueError): return ""


def settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def _save_settings(**kw):
    d = {**settings(), **kw}
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
    os.replace(tmp, SETTINGS_FILE)


def _call(method, http_timeout=15, **params):
    tok = _token()
    if not tok: raise RuntimeError("no Telegram token")
    try:
        r = httpx.post(API.format(tok, method), json=params, timeout=http_timeout)
    except httpx.HTTPError as e:   # never str(e): the URL (with the token in it) can appear in the message
        raise RuntimeError(f"Telegram unreachable ({type(e).__name__})") from None
    d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not d.get("ok"): raise RuntimeError(f"Telegram refused {method}: {d.get('description', r.status_code)}")
    return d["result"]


def ready():
    return bool(_token() and settings().get("chat_id"))


def alerts_mode():
    return (settings().get("alerts") or "telegram") if ready() else "phone"


def send(text, chat_id=None, buttons=None):
    """Send text to the bound group (or chat_id). buttons: inline keyboard rows, [[{"text", "callback_data"}]].
    -> the sent message (a dict, truthy), or raises RuntimeError."""
    cid = chat_id or settings().get("chat_id")
    if not cid: raise RuntimeError("no Telegram group bound yet (send /bind in the group)")
    extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
    return _call("sendMessage", chat_id=cid, text=str(text)[:4000], disable_web_page_preview=True, **extra)


# ---------------- messages from the group -> lists, and a few things at home ----------------
HELP = ("🐻 Karu in Telegram\n\n"
        "Lists (they show on the dashboard)\n"
        "add milk, eggs · +milk · todo: call the bank\n"
        "bought milk · -milk · remove milk from todo\n"
        "list · list todo · lists\n"
        "/newlist party · /dellist party · /rename party to birthday\n"
        "/clear todo · /undo (the last list change)\n\n"
        "Home\n"
        "/who (who's home) · /weather\n"
        "/say dinner is ready (Karu says it out loud at home)\n"
        "/play jazz · /pause · /next · /np (now playing)\n"
        "/status (automations)\n"
        "/kombucha done (I made a batch: reminder in 13 days) · /kombucha (when it's ready) · /kombucha stop\n\n"
        "Calendar (on the dashboard too)\n"
        "/cal (next two weeks) · /cal dentist tuesday 3pm · /cal Anna's birthday 12 march every year\n"
        "/cal del dentist · what's on tomorrow · what's on this week\n"
        f"Jobs ({config.OWNER}'s sites: notes, and hours counted from where his phone is)\n"
        "/jobs · /job new Nora · /job here Nora (I'm there now) · /job Nora: wall is damp · /job Nora (its notes)\n"
        "/hours · /hours last week · /hours Nora this month · /job done Nora\n\n"
        "/debrief (the evening's three questions now) · /debrief Nora\n\n"
        "Meals\n"
        "I ask what we're eating every day, then what goes in it; you tap what's missing and it goes on the shopping list\n"
        "/meal (ask now, or where it stands) · /meal lasagna · /meal at 16:30 · /meal off\n\n"
        "Karu, … or /ask … (anything else, answered by Karu)\n\n"
        "/bind moves me to another chat (only whoever bound me)")
# shown in Telegram's "/" menu (setMyCommands)
MENU = [("list", "show a list (default: shopping)"), ("lists", "all lists"), ("add", "add items: /add milk, eggs"),
        ("remove", "remove items: /remove milk"), ("newlist", "create a list"), ("dellist", "delete a list"),
        ("rename", "rename a list: /rename a to b"), ("clear", "empty a list"), ("undo", "undo the last list change"),
        ("who", "who's home"), ("weather", "weather now and today"), ("say", "Karu says it out loud at home"),
        ("play", "play music at home"), ("pause", "pause the music"), ("next", "next song"), ("np", "what's playing"),
        ("ask", "ask Karu anything"), ("status", "automations status"), ("kombucha", "kombucha: /kombucha done when you make a batch"), ("cal", "calendar: /cal, /cal dentist tue 3pm, /cal del dentist"), ("jobs", f"{config.OWNER}'s jobs and this week's hours"), ("job", "a job's notes: /job Nora, /job Nora: a note, /job new Nora"), ("hours", "hours on site: /hours, /hours last week"), ("debrief", "the day's questions about a job, now"), ("meal", "today's meal and what to buy for it: /meal, /meal lasagna"), ("help", "everything I understand")]
C = r"(?:@\w+)?"   # a /command can carry the bot's name in groups: /list@Karu_agent_Bot
ADD_RE = re.compile(r"^(?:/add" + C + r"\s+|add\s+|\+\s*)(.+)$", re.I | re.S)
DEL_RE = re.compile(r"^(?:/remove" + C + r"\s+|/del" + C + r"\s+|remove\s+|delete\s+|bought\s+|got\s+|-\s*)(.+)$", re.I | re.S)
LIST_RE = re.compile(r"^(?:/list" + C + r"|list|show(?: the)? list|what'?s on the list)(?:\s+(.+))?$|^(.+?)\s+list\??$", re.I)
LISTS_RE = re.compile(r"^(?:/lists" + C + r"|lists|all lists|show (?:all )?(?:the )?lists)$", re.I)
CLEAR_RE = re.compile(r"^/clear" + C + r"(?:\s+(.+))?$", re.I)
NEW_RE = re.compile(r"^(?:/newlist" + C + r"\s+|(?:new|create|make)\s+(?:a\s+)?(?:new\s+)?list\s+(?:called\s+|named\s+)?)(.+?)(?:\s+list)?$", re.I)
DROP_RE = re.compile(r"^(?:/dellist" + C + r"\s+|(?:delete|remove|drop)\s+(?:the\s+)?(?:list\s+(.+?)|(.+?)\s+list)$)(.+)?$", re.I)
RENAME_RE = re.compile(r"^(?:/rename" + C + r"|rename)\s+(?:the\s+)?(.+?)(?:\s+list)?\s+(?:to|as|->)\s+(.+?)(?:\s+list)?$", re.I)
UNDO_RE = re.compile(r"^(?:/undo" + C + r"|undo|undo that)$", re.I)
YES_RE = re.compile(r"^(?:/yes" + C + r"|yes|yes delete it|yes, delete it)$", re.I)
TO_LIST_RE = re.compile(r"^(.+?)\s+(?:to|from|on)\s+(?:the\s+|my\s+|our\s+)?([\w\- ]{1,30}?)(?:\s+list)?$", re.I)
NAMED_RE = re.compile(r"^([\w\- ]{1,20}):\s*(.+)$", re.S)   # "todo: call the bank"
_pending = {}   # chat id -> {"list", "ts"}: a delete waiting for /yes
CONFIRM_S = 60


def split_items(s):
    parts = re.split(r"\s*(?:,|;|\n|\band\b|&)\s*", s.strip())
    return [p for p in (x.strip() for x in parts) if p]


def _target(rest, default=lists.DEFAULT):
    """'milk to the todo list' -> ('todo', 'milk'); 'todo: x' -> ('todo', 'x'); 'milk' -> (default, 'milk')."""
    m = NAMED_RE.match(rest)
    if m: return lists.norm_list(m.group(1)), m.group(2)
    m = TO_LIST_RE.match(rest)
    if m and m.group(2).lower() not in ("it", "them"): return lists.norm_list(m.group(2)), m.group(1)
    return default, rest


def _known(name):
    n = lists.norm_list(name)
    return n in ("shopping", "todo") or lists.exists(n)


def _show(name):
    cur = lists.items(name)
    icon = "🛒" if name == "shopping" else "✅" if name == "todo" else "📝"
    return f"{icon} {name} ({len(cur)})\n" + "\n".join("• " + i["text"] for i in cur) if cur else f"{icon} The {name} list is empty."


def _cmd(t, name):
    """'/play jazz' -> 'jazz', '/play' -> '', not that command -> None."""
    m = re.match(r"^/" + name + C + r"(?:\s+(.*))?$", t, re.I | re.S)
    return None if not m else (m.group(1) or "").strip()


def _ask(q):
    """Anything else, through the same pipeline as voice/chat (intent.py + brain.py): it can answer or act at home."""
    import intent
    say, _, _ = intent.handle(q)
    return say or "Sorry, I couldn't think of an answer just now."


def _home(t):
    """The /commands that act at home or report on it. -> reply, or None."""
    import intent, inbox, autobridge
    if re.match(r"^/who" + C + r"$|^who'?s home\??$|^where is everyone\??$", t, re.I): return intent.family_location_sentence()
    if re.match(r"^/weather" + C + r"$|^weather\??$", t, re.I): return intent.weather_answer()
    if re.match(r"^/status" + C + r"$", t, re.I): return autobridge.summary_sentence()
    v = _cmd(t, "say")
    if v is not None:
        if not v: return "What should I say? /say dinner is ready"
        inbox.push("say", {"text": v[:300]}); return f"🔊 Saying it at home: “{v[:300]}”"
    for name, mc in (("pause", {"cmd": "pause"}), ("next", {"cmd": "next"}), ("np", {"cmd": "now"}), ("resume", {"cmd": "resume"})):
        if _cmd(t, name) is not None: return intent._run(t, mc)[0]
    v = _cmd(t, "play")
    if v is not None:
        return intent._run(t, {"cmd": "play", "query": v, "genre_first": intent._is_genre(v)} if v else {"cmd": "playany"})[0]
    v = _cmd(t, "ask")
    if v is not None: return _ask(v) if v else "Ask me something: /ask is it going to rain tomorrow?"
    names = "|".join(re.escape(n.lower()) for n in persona.all_names())
    m = re.match(r"^(?:hey\s+|ok\s+)?(?:" + names + r")\b[\s,:!-]*(.+)$", t, re.I | re.S)
    if m: return _ask(m.group(1))
    return None


def handle_text(text, by="", chat=None):
    """-> reply text, or None if the message isn't for the bot (ordinary family chat is ignored)."""
    t = (text or "").strip()
    if not t: return None
    if re.match(r"^/(?:help|start)" + C + r"$", t, re.I): return HELP
    p = _pending.pop(chat, None)
    if p and YES_RE.match(t) and time.time() - p["ts"] < CONFIRM_S:
        n = lists.delete(p["list"])
        return f"Deleted the {p['list']} list." + (f" ({n} item{'s' if n != 1 else ''}; /undo brings it back)" if n else "")
    if UNDO_RE.match(t): return lists.undo()
    import jobs
    r = jobs.handle_text(t, by) or reminders.handle_text(t, by) or agenda.handle_text(t, by)   # "made kombucha", "/kombucha done" · "/cal", "cal: dentist tue 3pm"
    if r: return r
    m = NEW_RE.match(t)
    if m:
        name = lists.norm_list(m.group(1))
        return f"Created the {name} list. Add to it with: {name}: first thing, second thing" if lists.create(name) else f"There's already a {name} list."
    m = DROP_RE.match(t)
    if m:
        name = lists.norm_list(m.group(1) or m.group(2) or m.group(3))
        if not lists.exists(name): return f"There's no {name} list. Send lists to see them all."
        n = len(lists.items(name))
        if n:
            _pending[chat] = {"list": name, "ts": time.time()}
            return f"The {name} list still has {n} item{'s' if n != 1 else ''}. Send /yes within a minute to delete it."
        lists.delete(name); return f"Deleted the {name} list."
    m = RENAME_RE.match(t)
    if m:
        old, new = lists.norm_list(m.group(1)), lists.norm_list(m.group(2))
        return lists.rename(old, new) or f"Renamed {old} to {new}."
    m = CLEAR_RE.match(t)
    if m:
        name = lists.norm_list(m.group(1)); n = lists.clear(name)
        return f"Cleared the {name} list ({n} item{'s' if n != 1 else ''})." + (" /undo brings them back." if n else "")
    if LISTS_RE.match(t):
        al = lists.all_lists()
        return "\n".join(f"{'🛒' if k == 'shopping' else '✅' if k == 'todo' else '📝'} {k}: {sum(not i['done'] for i in v)}" for k, v in al.items()) or "No lists yet. /newlist party"
    reply = _home(t)
    if reply is not None: return reply
    m = ADD_RE.match(t)
    if m:
        name, rest = _target(m.group(1))
        added = lists.add(name, split_items(rest), by)
        return f"Added {lists.join(added)} to {name}." if added else f"Already on the {name} list."
    m = DEL_RE.match(t)
    if m:
        name, rest = _target(m.group(1))
        done, missing = lists.remove(name, split_items(rest))
        out = f"Removed {lists.join(done)} from {name}." if done else ""
        if missing: out += (" " if out else "") + f"Not on the {name} list: {lists.join(missing)}."
        return out
    m = LIST_RE.match(t)
    if m:
        name = m.group(1) or m.group(2)
        if m.group(2) and not _known(name): return None   # "what a list" etc.
        return _show(lists.norm_list(name))
    m = NAMED_RE.match(t)
    if m and _known(m.group(1)):
        name = lists.norm_list(m.group(1)); added = lists.add(name, split_items(m.group(2)), by)
        return f"Added {lists.join(added)} to {name}." if added else f"Already on the {name} list."
    return None


def _on_button(cq):
    """A tap on an inline button (selfimprove.py's Approve / Reject), only from the bound chat; anyone in it may tap."""
    msg = cq.get("message") or {}
    cid = (msg.get("chat") or {}).get("id")
    if cid is None or cid != settings().get("chat_id"): return
    data, by = cq.get("data") or "", (cq.get("from") or {}).get("first_name", "")
    reply = None
    if data.startswith("db:"):   # the evening debrief (debrief.py): Skip / Nothing
        import debrief
        try: debrief.on_button(data, by, msg.get("message_id"))
        except Exception as e: log.warning("debrief button failed: %s", type(e).__name__)
    if data.startswith("ml:"):   # the day's meal (meals.py): its buttons change in place
        import meals
        try: meals.on_button(data, by, msg.get("message_id"))
        except Exception as e: log.warning("meal button failed: %s", type(e).__name__)
    if data.startswith("si:"):
        import selfimprove
        try: reply = selfimprove.on_button(data, by)
        except Exception as e: reply = f"Sorry, that didn't work ({type(e).__name__})."
    try: _call("answerCallbackQuery", callback_query_id=cq["id"])
    except RuntimeError: pass
    if reply:
        try: _call("editMessageReplyMarkup", chat_id=cid, message_id=msg["message_id"], reply_markup={"inline_keyboard": []})
        except RuntimeError: pass
        send(reply)


def _on_update(u):
    if u.get("callback_query"): return _on_button(u["callback_query"])
    msg = u.get("message") or u.get("edited_message")
    if msg and "voice" in msg and "text" not in msg:   # a voice message: heard only as the answer to an open debrief question
        import debrief
        if msg["chat"]["id"] != settings().get("chat_id") or not debrief.waiting(): return
        heard = _heard(msg["voice"])
        if not heard:
            send("I couldn't make that voice message out. Could you say it again, or type it?"); return
        send(f"🎙 “{heard}”")
        debrief.on_text(heard, (msg.get("from") or {}).get("first_name", ""), replied=True)
        return
    if not msg or "text" not in msg: return
    chat, text = msg["chat"], msg["text"].strip()
    by = (msg.get("from") or {}).get("first_name", "")
    uid = (msg.get("from") or {}).get("id")
    st = settings(); bound = st.get("chat_id")
    # only whoever bound it may move it (a private chat's id IS its user's id, for bindings made before bound_by existed)
    owner = uid is not None and (uid == st.get("bound_by") or uid == bound)
    if re.match(r"^/bind(?:@\w+)?$", text, re.I):
        if bound and bound != chat["id"] and not owner:
            return   # bound to another chat by someone else: ignore silently (never reveal anything to a stranger)
        if bound and bound != chat["id"]:
            try: send(f"Moved to {chat.get('title') or 'another chat'}: alerts and lists live there now.", bound)
            except RuntimeError: pass
        _save_settings(chat_id=chat["id"], chat_title=chat.get("title") or by, bound_by=uid, alerts=st.get("alerts") or "telegram")
        where = "This group" if chat.get("type") in ("group", "supergroup") else "This chat"
        send(f"Hi! {where} now gets Karu's alerts and shares the lists. Send /help to see what I understand.", chat["id"])
        return
    if re.match(r"^/unbind(?:@\w+)?$", text, re.I):
        if chat["id"] == bound and owner:
            _save_settings(chat_id=None, chat_title="")
            send("Unbound. Alerts go to phones again until someone sends /bind in a chat.", chat["id"])
        return
    if chat["id"] != bound: return
    import meals, debrief
    try:
        reply = debrief.on_command(text, by)   # /debrief ...
        if reply is None: reply = meals.on_command(text, by)   # /meal ...
        if reply is None and debrief.is_mine((msg.get("reply_to_message") or {}).get("message_id")) and debrief.on_text(text, by, replied=True): return
        if reply is None:
            answers = meals.is_mine((msg.get("reply_to_message") or {}).get("message_id"))   # a reply to "What are we eating today?"
            if answers and meals.on_text(text, by, replied=True): return
            reply = handle_text(text, by, chat["id"])
            if reply is None and debrief.on_text(text, by): return   # nothing else took it: the answer to the debrief's open question,
            if reply is None and meals.on_text(text, by): return     # or today's dish, or its ingredients
    except Exception as e: reply = f"Sorry, that didn't work ({type(e).__name__})."
    if reply: send(reply)


VOICE_MAX_S = 180


def _heard(voice):
    """A Telegram voice message -> what was said (the server's own Whisper), or "". Never kept."""
    import asyncio, subprocess
    if (voice.get("duration") or 0) > VOICE_MAX_S: return ""
    try:
        path = _call("getFile", file_id=voice["file_id"])["file_path"]
        r = httpx.get(f"https://api.telegram.org/file/bot{_token()}/{path}", timeout=30)
        if r.status_code != 200: return ""
        pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"],
                             input=r.content, capture_output=True, timeout=60).stdout
        if not pcm: return ""
        import api
        return (asyncio.run(api.whisper(pcm)) or "").strip()
    except Exception as e:   # (never str(e): the file URL has the token in it)
        log.warning("telegram voice message failed: %s", type(e).__name__); return ""


def _poll():
    off = None
    _status["running"] = True
    while True:
        if not _token():
            time.sleep(30); continue
        try:
            if not _status["bot"]:
                _status["bot"] = "@" + _call("getMe").get("username", "")
                try: _call("setMyCommands", commands=[{"command": c, "description": d} for c, d in MENU])   # Telegram's "/" menu
                except RuntimeError: pass
            for u in _get_updates(off):
                off = u["update_id"] + 1
                try: _on_update(u)
                except Exception as e: log.warning("telegram update failed: %s", type(e).__name__)
            _status["last_error"] = ""
        except Exception as e:
            _status["last_error"] = str(e)[:200]
            time.sleep(15)


def _get_updates(off):
    """Long poll: Telegram holds the request open up to 50 s until a message arrives."""
    return _call("getUpdates", http_timeout=65, offset=off, timeout=50, allowed_updates=["message", "edited_message", "callback_query"])


def start():
    if not _status["running"]:
        threading.Thread(target=_poll, daemon=True, name="telegram-poll").start()


# ---------------- HTTP ----------------
@router.get("/telegram/status")
def status():
    s = settings()
    return {"token": bool(_token()), "bound": bool(s.get("chat_id")), "group": s.get("chat_title", ""), "alerts": alerts_mode(),
            "bot": _status["bot"], "polling": _status["running"], "last_error": _status["last_error"]}


@router.post("/telegram/settings")
def set_settings(body: dict):
    a = body.get("alerts")
    if a not in ("telegram", "both", "phone"): raise HTTPException(400, "alerts: telegram | both | phone")
    _save_settings(alerts=a); return status()


@router.post("/telegram/test")
def test(body: dict = None):
    try: send((body or {}).get("text") or "Test message from Karu 👋")
    except RuntimeError as e: raise HTTPException(502, str(e))
    return {"ok": True}
