"""The evening debrief and the week's hours, in the Telegram group: the owner keeps no agenda, so Karu asks.

When he's home after a day on a site (jobs.py counted at least DEBRIEF_MIN_S there), or at ASK_BY if he isn't home yet,
three short questions per job, each answered by a text or a voice message, each with a button to skip it:

    Karu  🧰 Nora's house: 3 hours 33 today. What did you do there?            [Skip]
    Alex   took the old tiles off, the wall behind is damp                       -> a note on the job
    Karu  Noted. What's next at Nora's house, and when?                         [Nothing planned]
    Alex   tile the bathroom on Monday at 9                                      -> a "Next:" note, and on the calendar
    Karu  On the calendar Monday at 9am. Anything to buy for it?               [Nothing]
    Alex   adhesive, grout, spacers                                              -> the shopping list, and a "To buy:" note
    Karu  🧰 Nora's house, done for today: noted · Monday at 9am: Tile the bathroom · 🛒 adhesive, grout and spacers.

An answer is a reply to the question, or any message nothing else took in the ANSWER_WINDOW_S after it. Dates are read
by code (agenda.parse_when), nothing is guessed: with no day in "what's next", it's a note only.
/debrief asks now (today's sites), /debrief Nora asks about that job whatever the hours.

On Sunday at WEEK_AT: the week's hours per job, with the days, if there were any.

Kept in jobs.sqlite3 (debriefs, kv).
"""
import re, time, threading, logging
from datetime import datetime, timedelta
import jobs, lists

EARLIEST = "15:00"          # no debrief before this (home for lunch isn't the end of the day)
ASK_BY = "20:00"            # not home by then: asked anyway
LATEST = "22:30"
DEBRIEF_MIN_S = 1800        # a site counts for the debrief from this much time there today
ANSWER_WINDOW_S = 1800      # a message that isn't a reply is an answer only this long after the question
WEEK_AT = "18:00"           # Sundays
log = logging.getLogger("debrief")
_lock = threading.RLock()
STAGES = ("did", "next", "buy")


def _tg():
    import telegram
    return telegram


def _db():
    c = jobs._db()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS debriefs(id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, job INTEGER, stage TEXT, msg INTEGER, asked REAL,
                                            did TEXT, next TEXT, buy TEXT);
        CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);""")
    return c


def today():
    return jobs.now().date().isoformat()


def _job(jid):
    return next((j for j in jobs.all_jobs(False) if j["id"] == jid), None)


def current():
    """The debrief with a question open today, or None."""
    with _db() as c:
        r = c.execute("SELECT * FROM debriefs WHERE day=? AND stage IN ('did','next','buy') ORDER BY id DESC LIMIT 1", (today(),)).fetchone()
        return dict(r) if r else None


def _set(d, **ch):
    d.update(ch)
    with _db() as c:
        c.execute("UPDATE debriefs SET stage=?, msg=?, asked=?, did=?, next=?, buy=? WHERE id=?",
                  (d["stage"], d["msg"], d["asked"], d["did"], d["next"], d["buy"], d["id"]))


def _ask(d, text, skip):
    m = _tg().send(text, buttons=[[{"text": skip, "callback_data": f"db:{d['id']}:{d['stage']}"}]])
    _set(d, msg=m.get("message_id"), asked=time.time())


def begin(job):
    """The first question about `job` -> True if it went out."""
    with _lock:
        a = jobs.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        s = jobs.seconds(job, a, time.time())
        with _db() as c:
            cur = c.execute("INSERT INTO debriefs(day,job,stage) VALUES(?,?,'did')", (today(), job["id"]))
            d = dict(c.execute("SELECT * FROM debriefs WHERE id=?", (cur.lastrowid,)).fetchone())
        head = f"🧰 {job['name']}: {jobs.spoken(s)} today." if s >= 60 else f"🧰 {job['name']}."
        try: _ask(d, f"{head} What did you do there?\n(Answer here, by text or a voice message.)", "Skip")
        except RuntimeError:
            with _db() as c: c.execute("DELETE FROM debriefs WHERE id=?", (d["id"],))
            return False
    return True


NOTHING_RE = re.compile(r"^(?:nothing|none|no|nope|nothing (?:planned|yet|to buy|needed)|not yet|i don'?t know|skip|no idea|we have everything|all good)\W*$", re.I)


def _advance(d, job, answer, by=""):
    """Takes the answer to the open question (None: skipped), asks the next one or closes."""
    tg, stage, said = _tg(), d["stage"], ""
    if answer is not None and NOTHING_RE.match(answer.strip()): answer = None
    if stage == "did":
        if answer: d["did"] = jobs.add_note(job, answer, by); said = "Noted. "
        _set(d, stage="next")
        _ask(d, f"{said}What's next at {job['name']}, and when?\n(Like “tile the bathroom on Monday at 9”: with a day, it goes on the calendar.)", "Nothing planned")
        return
    if stage == "next":
        if answer:
            import agenda
            w = agenda.parse_when(answer)
            what = re.sub(r"^(?:(?:next|then|i(?:'ll| will| need to| have to| want to)|we(?:'ll| will| need to| have to)|to|is|it'?s)\s+)+", "", w["rest"], flags=re.I).strip() or answer
            jobs.add_note(job, "Next: " + answer.strip(), by)
            if w["day"]:
                e = agenda.add(f"{job['name']}: {what}"[:80], w["day"], w["time"], "", by)
                dn = agenda.day_name(e["day"])
                when = ("" if dn in ("today", "tomorrow") else "on ") + dn + agenda._at(e["time"])
                d["next"] = f"{when[3:] if when.startswith('on ') else when}: {what[:1].upper() + what[1:]}"
                said = f"On the calendar {when}. "
            else:
                d["next"] = "next: " + what; said = "Noted (no day in it, so it's not on the calendar). "
        _set(d, stage="buy")
        _ask(d, f"{said}Anything to buy for it?\n(With commas: it goes on the shopping list.)", "Nothing")
        return
    if stage == "buy":
        if answer:
            items = [x for x in tg.split_items(re.sub(r"^(?:yes|yeah|we need|i need|need|buy|get)[,:]?\s+", "", answer.strip(), flags=re.I)) if x][:20]
            if items:
                lists.add(lists.DEFAULT, items, by)
                jobs.add_note(job, "To buy: " + ", ".join(items), by)
                d["buy"] = lists.join(items)
        _set(d, stage="done")
        parts = (["noted"] if d["did"] else []) + ([d["next"]] if d["next"] else []) + (["🛒 " + d["buy"]] if d["buy"] else [])
        tg.send(f"🧰 {job['name']}, done for today: " + " · ".join(parts) + "." if parts else f"🧰 {job['name']}: nothing to keep today. See you tomorrow.")
        try: _next_job()
        except RuntimeError: pass


def _strip_buttons(message_id):
    tg = _tg()
    try: tg._call("editMessageReplyMarkup", chat_id=tg.settings().get("chat_id"), message_id=message_id, reply_markup={"inline_keyboard": []})
    except RuntimeError: pass


def is_mine(message_id):
    d = current()
    return bool(d and message_id and d["msg"] == message_id)


def waiting():
    """Is a question open and fresh (a message, or a voice message, now may be its answer)?"""
    d = current()
    return bool(d and time.time() - (d["asked"] or 0) <= ANSWER_WINDOW_S)


def on_text(text, by="", replied=False):
    """A message nothing else took, or a reply to the open question -> True if it was the answer."""
    t = (text or "").strip()
    if not t or t.startswith("/"): return False
    with _lock:
        d = current()
        if not d or (not replied and time.time() - (d["asked"] or 0) > ANSWER_WINDOW_S): return False
        job = _job(d["job"])
        if not job: _set(d, stage="done"); return False
        _strip_buttons(d["msg"])
        _advance(d, job, t, by)
    return True


def on_button(data, by="", message_id=None):
    """Skip / Nothing planned / Nothing ("db:<id>:<stage>")."""
    parts = data.split(":")
    with _lock:
        d = current()
        _strip_buttons(message_id)
        if not d or len(parts) != 3 or str(d["id"]) != parts[1] or d["stage"] != parts[2]: return
        job = _job(d["job"])
        if job: _advance(d, job, None, by)


CMD = re.compile(r"^/debrief(?:@\w+)?(?:\s+(.+))?$", re.I)


def on_command(text, by=""):
    """/debrief [job] -> a reply ("" when it asked its question), or None if it isn't that command."""
    m = CMD.match(text.strip())
    if not m: return None
    with _lock:
        if current(): return "There's a question open already: answer it, or tap its button to skip."
        if m.group(1):
            j = jobs.find(m.group(1))
            if not j: return jobs._unknown(m.group(1))
            return "" if begin(j) else "Telegram didn't take the message. Try again."
        if _next_job(manual=True): return ""
        js = jobs.all_jobs()
        return "No time on a job today. /debrief and a job's name asks about that one." + ("" if js else " (No jobs yet: /job new Nora)")


def _pending(min_s=DEBRIEF_MIN_S):
    """Today's sites not yet asked about, the longest stay first."""
    a = jobs.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with _db() as c: asked = {r[0] for r in c.execute("SELECT job FROM debriefs WHERE day=?", (today(),))}
    per = [(jobs.seconds(j, a, time.time()), j) for j in jobs.all_jobs(False) if j["id"] not in asked]
    return [j for s, j in sorted(per, key=lambda x: -x[0]) if s >= min_s]


def _next_job(manual=False):
    todo = _pending(60 if manual else DEBRIEF_MIN_S)
    return bool(todo) and begin(todo[0])


# ---------------- the week ----------------
def week_text(a=None, b=None):
    """This week's hours per job, with the days -> the message, or "" when there were none."""
    if a is None: a, b, _ = jobs._span("this week")
    lines, total = [], 0
    for j in jobs.all_jobs(False):
        s = jobs.seconds(j, a, b)
        if s < 60: continue
        days, t = [], datetime.fromtimestamp(a, jobs.TZ)
        while t.timestamp() < b:
            if jobs.seconds(j, t.timestamp(), min(b, (t + timedelta(1)).timestamp())) >= 60: days.append(f"{t:%a}")
            t += timedelta(1)
        with _db() as c: n = c.execute("SELECT count(*) FROM notes WHERE job=? AND ts>=? AND ts<?", (j["id"], a, b)).fetchone()[0]
        lines.append((s, f"• {j['name']}: {jobs.spoken(s)} ({', '.join(days)})" + (f", {n} note{'s' if n != 1 else ''}" if n else "")))
        total += s
    if not lines: return ""
    return f"🧰 This week: {jobs.spoken(total)} on site\n" + "\n".join(l for _, l in sorted(lines, key=lambda x: -x[0]))


def tick():
    """Every minute: the week's summary on Sunday evening; the debrief once he's home (or it's getting late)."""
    n = jobs.now(); hhmm = n.strftime("%H:%M")
    tg = _tg()
    if not tg.ready(): return
    import features
    with _lock:
        if n.weekday() == 6 and WEEK_AT <= hhmm < LATEST and features.on("week_hours"):
            wk = f"{n.isocalendar()[0]}-W{n.isocalendar()[1]}"
            with _db() as c: sent = c.execute("SELECT value FROM kv WHERE key='week_sent'").fetchone()
            if not sent or sent[0] != wk:
                txt = week_text()
                if txt: tg.send(txt)
                with _db() as c: c.execute("INSERT OR REPLACE INTO kv(key,value) VALUES('week_sent',?)", (wk,))
        if not features.on("debrief") or not EARLIEST <= hhmm < LATEST or current() or jobs.open_visit(): return
        if not _pending(): return
        try: pos = jobs.where()
        except Exception: pos = None
        if (pos and pos["home"]) or hhmm >= ASK_BY: _next_job()


def _loop():
    while True:
        time.sleep(60)
        try: tick()
        except Exception as e: log.warning("debrief: %s", type(e).__name__)


_started = False
def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, daemon=True, name="debrief").start()
