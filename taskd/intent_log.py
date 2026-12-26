"""Telemetry for intent.py: every utterance that reaches decide() is logged here (text, route, action,
confidence, latency), so you can see what's being missed and improve it. SQLite under data/ (gitignored).

    cd ~/karu/taskd && ~/karu/venv/bin/python intent_log.py not-understood
    cd ~/karu/taskd && ~/karu/venv/bin/python intent_log.py recent -n 20
"""
import os, sqlite3, sys, time, argparse
import config

DB = config.data("intent_log.sqlite3")
# routes that mean "nothing was done; it fell through to chat" (see intent.decide())
NOT_UNDERSTOOD_ROUTES = ("none", "skip", "llm-error", "llm-timeout")

def conn():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB, timeout=10)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS utterances(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, text TEXT, route TEXT, action TEXT,
        confidence TEXT, latency_ms REAL, reply TEXT)""")
    return c

def log(text, route, action=None, confidence=None, latency_ms=None, reply=None):
    """Best-effort: a logging failure must never break the actual request."""
    try:
        c = conn()
        c.execute("INSERT INTO utterances(ts,text,route,action,confidence,latency_ms,reply) VALUES(?,?,?,?,?,?,?)",
                  (time.time(), str(text)[:400], route, action, confidence, latency_ms, str(reply)[:400] if reply else None))
        c.commit(); c.close()
    except Exception:
        pass

def recent(limit=50, route=None):
    c = conn()
    q = "SELECT id,ts,text,route,action,confidence,latency_ms,reply FROM utterances"
    args = ()
    if route:
        q += " WHERE route=?"; args = (route,)
    q += " ORDER BY id DESC LIMIT ?"
    rows = c.execute(q, args + (limit,)).fetchall(); c.close()
    return rows

def not_understood(limit=50):
    c = conn()
    marks = ",".join("?" * len(NOT_UNDERSTOOD_ROUTES))
    rows = c.execute(f"SELECT id,ts,text,route,action,confidence,latency_ms,reply FROM utterances "
                      f"WHERE route IN ({marks}) ORDER BY id DESC LIMIT ?", NOT_UNDERSTOOD_ROUTES + (limit,)).fetchall()
    c.close()
    return rows

def _print(rows):
    if not rows:
        print("(nothing logged yet)"); return
    for r in rows:
        iid, ts, text, route, action, confidence, latency_ms, reply = r
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
        print(f"#{iid:<5} {when}  [{route:<12}] {action or '-':<22} conf={confidence or '-':<5} {latency_ms or 0:>6.0f}ms  {text!r}")
        if reply: print(f"      -> {reply!r}")

def main(argv=None):
    p = argparse.ArgumentParser(description="intent.py utterance log")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recent"); r.add_argument("-n", type=int, default=30); r.add_argument("--route")
    sub.add_parser("not-understood").add_argument("-n", type=int, default=30)
    a = p.parse_args(argv)
    if a.cmd == "recent": _print(recent(a.n, a.route))
    elif a.cmd == "not-understood": _print(not_understood(a.n))
    return 0

if __name__ == "__main__":
    sys.exit(main())
