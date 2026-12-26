#!/usr/bin/env python3
"""taskd stage 1: SQLite task queue + worker. Usage: taskd.py worker|submit KIND JSON|list"""
import os, sys, json, time, uuid, sqlite3, traceback
import config

DB = config.data("tasks.sqlite3")

def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS tasks(
        id TEXT PRIMARY KEY, kind TEXT, payload TEXT,
        status TEXT DEFAULT 'queued', progress TEXT DEFAULT '',
        result TEXT, error TEXT, created REAL, updated REAL)""")
    c.commit()
    return c

def submit(kind, payload):
    c = conn(); tid = uuid.uuid4().hex[:8]; now = time.time()
    c.execute("INSERT INTO tasks(id,kind,payload,created,updated) VALUES(?,?,?,?,?)",
              (tid, kind, json.dumps(payload), now, now))
    c.commit(); return tid

def h_sleep(payload, progress):
    n = int(payload.get("seconds", 10))
    for i in range(n):
        time.sleep(1); progress(f"{i+1}/{n} s")
    return {"slept": n}

HANDLERS = {"sleep": h_sleep}
import agent
HANDLERS["research"] = agent.research
import agents2
HANDLERS["code"] = agents2.code
HANDLERS["health"] = agents2.health

def worker():
    c = conn()
    # recovery: anything left 'running' by a crash goes back to the queue
    c.execute("UPDATE tasks SET status='queued' WHERE status='running'"); c.commit()
    print("worker started", flush=True)
    while True:
        row = c.execute("""UPDATE tasks SET status='running', updated=?
            WHERE id=(SELECT id FROM tasks WHERE status='queued' ORDER BY created LIMIT 1)
            RETURNING *""", (time.time(),)).fetchone()
        c.commit()
        if not row:
            time.sleep(1); continue
        def progress(msg, tid=row["id"]):
            c.execute("UPDATE tasks SET progress=?, updated=? WHERE id=?", (msg, time.time(), tid)); c.commit()
        try:
            res = HANDLERS[row["kind"]](json.loads(row["payload"]), progress)
            c.execute("UPDATE tasks SET status='done', result=?, updated=? WHERE id=?",
                      (json.dumps(res), time.time(), row["id"]))
        except Exception:
            c.execute("UPDATE tasks SET status='failed', error=?, updated=? WHERE id=?",
                      (traceback.format_exc()[-800:], time.time(), row["id"]))
        c.commit()

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "worker": worker()
    elif cmd == "submit": print(submit(sys.argv[2], json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}))
    elif cmd == "list":
        for r in conn().execute("SELECT id,kind,status,progress,error FROM tasks ORDER BY created DESC LIMIT 10"):
            print(r["id"], r["kind"], r["status"], r["progress"], (r["error"] or "")[:80])
    else: print(__doc__)
