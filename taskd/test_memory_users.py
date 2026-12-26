"""Tests for per-user memories (brain.memdb, mem_*, memory_run; users.SPEAKER/thread). A temp chat database: the real
data/chat.sqlite3 is never touched, and Ollama is never called (rewarm_soon is stubbed).

    cd ~/karu/taskd && ~/karu/venv/bin/python test_memory_users.py
"""
import os, sqlite3, tempfile, threading
import users, brain

tmp = tempfile.mkdtemp(prefix="karu-mem-test-")
brain.CHAT_DB = os.path.join(tmp, "chat.sqlite3")
warmed = []
brain.rewarm_soon = lambda who=None: warmed.append(who or users.speaker())
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))


def run(who, text):
    tok = users.SPEAKER.set(who)
    try:
        mc = brain.memory_command(text)
        return brain.memory_run(mc)
    finally: users.SPEAKER.reset(tok)


# the table from before users: its rows become Home's, the old table is kept
db = sqlite3.connect(brain.CHAT_DB)
db.execute("CREATE TABLE mems(id INTEGER PRIMARY KEY AUTOINCREMENT,text TEXT UNIQUE,source TEXT,created REAL)")
db.execute("insert into mems(text,source,created) values('Biscuit eats at 8','asked',1)"); db.commit(); db.close()
brain.memdb().close()
db = sqlite3.connect(brain.CHAT_DB)
check("old rows become Home's", db.execute("select owner, text from mems").fetchall() == [("home", "Biscuit eats at 8")])
check("the old table is kept", db.execute("select count(*) from mems_pre_users").fetchone()[0] == 1); db.close()
brain.memdb().close()
check("migrating twice changes nothing", len(brain.mem_rows("home")) == 1)

# remember, by who says it
r = run("partner", "remember that my yoga class is on Thursdays")
check("Robin's memory is hers and private", "Just for you" in r and brain.mem_rows("partner")[0]["owner"] == "partner", r)
check("Alex doesn't see Robin's private memory", "yoga" not in " ".join(brain.mems("owner")))
check("Home doesn't see it either", "yoga" not in " ".join(brain.mems("home")))
check("everyone sees Home's", all("Biscuit eats at 8" in brain.mems(u) for u in users.USERS))
r = run("home", "remember that the plumber comes on Monday")
check("said at the dashboard: Home's, no 'just for you'", "Just for you" not in r and brain.mem_rows("home")[0]["owner"] == "home", r)
check("a change rewarms the speaker's prompt", warmed[-1] == "home", warmed)
run("owner", "remember that the car insurance ends in March")
check("the same words can be Alex's and Robin's", brain.mem_add("Same words", "owner") and brain.mem_add("Same words", "partner"))
check("but twice for the same person is 'already'", run("owner", "remember that same words") == "I already remember that.")

# the share button
sid = next(m["id"] for m in brain.mem_rows("owner") if "insurance" in m["text"])
check("Robin can't share Alex's memory", not brain.mem_set_share(sid, "all", "partner"))
check("Alex shares it with Home", brain.mem_set_share(sid, "home", "owner"))
check("home: the dashboard sees it, Robin doesn't", "insurance" in " ".join(brain.mems("home")) and "insurance" not in " ".join(brain.mems("partner")))
check("Alex shares it with everyone", brain.mem_set_share(sid, "all", "owner") and "insurance" in " ".join(brain.mems("partner")))
check("a level that isn't one is refused", not brain.mem_set_share(sid, "public", "owner"))
hid = next(m["id"] for m in brain.mem_rows("home") if "plumber" in m["text"])
check("Home's memories have no share button", not brain.mem_set_share(hid, "private", "home"))
m = next(m for m in brain.mem_rows("partner") if "insurance" in m["text"])
check("rows say mine / can_forget", not m["mine"] and not m["can_forget"] and m["owner"] == "owner", m)

# forgetting
r = run("partner", "forget that the car insurance ends in March")
check("Robin can't make him forget Alex's (shared) memory", "Alex's" in r and "insurance" in " ".join(brain.mems("owner")), r)
r = run("partner", "forget that the plumber comes on Monday")
check("anyone may forget Home's", r.startswith("Okay, forgotten") and "plumber" not in " ".join(brain.mems("home")), r)
check("mem_forget refuses another's", not brain.mem_forget(sid, "partner") and brain.mem_forget(sid, "owner"))
r = run("owner", "what do you remember")
check("Alex's list has his and Home's, not Robin's private", "Biscuit" in r and "yoga" not in r, r)

# whose turn it is, across threads
got = {}
tok = users.SPEAKER.set("partner")
users.thread(lambda: got.setdefault("a", users.speaker())).join()
t = threading.Thread(target=lambda: got.setdefault("b", users.speaker())); t.start(); t.join()
users.SPEAKER.reset(tok)
check("users.thread keeps the speaker", got["a"] == "partner")
check("(a plain thread doesn't: it's Home)", got["b"] == "home")
check("nobody set: Home", users.speaker() == "home")

print(f"\n{'ALL PASS' if not failed else f'{failed} FAILED'}")
raise SystemExit(1 if failed else 0)
