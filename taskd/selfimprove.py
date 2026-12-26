"""Self-improvement, once a week: Claude Code reads what Karu was asked last week, makes up to 3 small improvements
on a branch of its own, and the family Telegram group approves or rejects them with a button. Nothing reaches
the live code without a tap on Approve.

What leaves the house is only the report export() builds here, at home, from the last 7 days:
  - what was said to Karu (intent_log: text, route, action, latency, Karu's reply) and error lines from the
    taskd journals
  - never location history: replies to "where is / who's home / the map", anything naming a Home Assistant zone,
    a distance or home/away become [location removed]; journal lines about zones and presence are dropped
  - never speech that wasn't for Karu (the open mic after a reply also hears people talking to each other, the TV):
    the local model (brain.MODEL, already loaded) judges every line that doesn't start with Karu's name or
    "can you..."; anything not clearly said to Karu is dropped, words and all. Only a count of what Karu did with
    it stays ("4 lines weren't for Karu; it still acted on 2: pause, play"), so that bug can be fixed.

The weekly run (cron, Sunday 10:00 home time):
  report -> git worktree on branch karu/improve-<date> (in ~/karu/workspaces/selfimprove, gitignored) ->
  test baseline -> claude -p (Opus, edits only inside the worktree, can't read data/ or health/) ->
  checks: commits exist, size limits, forbidden files untouched, everything compiles, no test newly failing ->
  Telegram message with Claude's summary and Approve / Reject buttons.
Approve (telegram.py routes the button here): `apply` (cron, every minute) merges the branch into the branch the
live checkout is on, restarts taskd-api and taskd-worker, and reverts the merge if they don't come back up.
Reject: the worktree goes away, the branch stays (git log karu/improve-<date>).

    cd ~/karu/taskd && ~/karu/venv/bin/python selfimprove.py export     # print the report; nothing is sent
    cd ~/karu/taskd && ~/karu/venv/bin/python selfimprove.py run        # the weekly run, now
    cd ~/karu/taskd && ~/karu/venv/bin/python selfimprove.py apply      # merge an approved proposal (cron)
    cd ~/karu/taskd && ~/karu/venv/bin/python selfimprove.py status
"""
import os, re, sys, glob, json, time, fcntl, argparse, subprocess, statistics
import config
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = config.TZ
REPO = config.ROOT
TASKD = os.path.join(REPO, "taskd")
DIR = config.data("selfimprove")
STATE = os.path.join(DIR, "state.json")
WT_ROOT = os.path.join(REPO, "workspaces", "selfimprove")
PY = os.path.join(REPO, "venv", "bin", "python")
CLAUDE = os.path.expanduser("~/.local/bin/claude")
CLAUDE_MODEL = "opus"
CLAUDE_TIMEOUT_S = 60 * 60
DAYS = 7
MAX_FILES, MAX_LINES = 10, 500
# the approval gate itself, the services and Claude's own instructions: never changed by the weekly run
FORBIDDEN = ("taskd/selfimprove.py", "taskd/deploy/", "taskd/CLAUDE.md", ".gitignore")
# where a change could weaken the gate: allowed, but the Telegram message says so
SENSITIVE = ("taskd/telegram.py",)
# changes here need `sudo systemctl restart taskd-automations`, which Karu's user can't run without a password
ENGINE = ("taskd/automations/engine.py", "taskd/automations/ctx.py", "taskd/automations/__init__.py")
NOT_UNDERSTOOD = ("none", "skip", "llm-error", "llm-timeout", "brain-none", "brain-error", "clarify", "ui-clarify")
SLOW_MS = 8000
# node lives under nvm, which cron's bare PATH doesn't know (dashboard JS: node --check, and the jsc tests)
NODE_BINS = sorted(glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin")))[-1:]
ENV = {**os.environ, "PATH": os.pathsep.join([os.path.expanduser("~/.local/bin"), os.path.dirname(PY), *NODE_BINS,
                                               "/usr/local/bin", "/usr/bin", "/bin", os.environ.get("PATH", "")])}


def now(): return datetime.now(TZ)


def _sh(*args, cwd=REPO, timeout=120, check=True):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=ENV)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(args[:3])}: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout.strip()


# ---------------- state (one proposal at a time) ----------------
def state():
    try:
        with open(STATE, encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return {}


def _save(**kw):
    os.makedirs(DIR, exist_ok=True)
    d = {**state(), **kw}
    with open(STATE + ".tmp", "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
    os.replace(STATE + ".tmp", STATE)
    return d


def _lock():
    os.makedirs(DIR, exist_ok=True)
    f = open(os.path.join(DIR, "lock"), "w")
    try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: return None
    return f


def _log(msg):
    print(f"{now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


# ---------------- the report: location and speech not for Karu stay home ----------------
LOC_ASK = re.compile(r"\bwhere\b|\bwho'?s home\b|\bwho is home\b|\b(?:is|are) \w+ (?:at )?home\b|\blocation\b|"
                     r"\bhow far\b|\bdistance\b|\bmap\b", re.I)
LOC_SAY = re.compile(r"\b(?:is|are|was|were|'s)\s+(?:at home|home|away|not home|out|at|in|near|on (?:the|his|her|their) way)\b|"
                     r"\b(?:away )?from home\b|\b\d+(?:[.,]\d+)?\s*(?:km|kilomet\w*|meters?|m away)\b|\bzone\b", re.I)
LOC_SELF = re.compile(r"\b(?:i'?m|i am|we'?re|we are|(?:" + config.NAMES_RE + r"|he|she|they)(?:'s| is| are))\s+"
                      r"(?:at|in|near|home|away|on (?:my|our|the|his|her|their) way)\b", re.I)
LOC_JOURNAL = re.compile(r"\bzone\b|presence|near_home|\barriv|\bleft\b|\bleav|\bhome\b|\baway\b|\bkm\b|latitude|longitude|gps", re.I)
SECRET = re.compile(r"bot\d+:[\w-]+|\b[A-Za-z0-9_\-]{32,}\b|(?i:bearer)\s+\S+")
QUOTED = re.compile(r"(?<!\w)'[^'\n]{12,}'(?!\w)|(?<!\w)\"[^\"\n]{12,}\"(?!\w)")
LOCATION = "[location removed]"


def _zone_re():
    """Home Assistant's zone names ("Robin's work") -- a reply or line naming one is location. Not "Home": too common."""
    try:
        import dashdata
        names = [s["attributes"].get("friendly_name", "") for s in (dashdata._ha("/api/states") or [])
                 if s["entity_id"].startswith("zone.")]
    except Exception:
        names = []
    names = sorted({n.strip() for n in names if len(n.strip()) >= 3 and n.strip().lower() != "home"}, key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(re.escape(n) for n in names) + r")\b", re.I) if names else None


def scrub(text, zones, said_by_karu=False):
    if not text: return text
    if zones and zones.search(text): return LOCATION
    if (LOC_SAY if said_by_karu else LOC_SELF).search(text): return LOCATION
    return text


def _for_karu_re():
    try:
        import persona
        names = [n for n in persona.all_names() if n]
    except Exception:
        names = ["Karu"]
    alt = "|".join(re.escape(n) for n in names)
    return re.compile(r"^\W*(?:(?:hey|ok|okay)\s+)?(?:" + alt + r")\b|^\W*(?:can|could|would|will) you\b|^\W*please\b|"
                      r"\b(?:" + alt + r")\W*$", re.I)


JUDGE = """Karu is a voice assistant in a family home. After Karu answers, its microphone stays open for a few seconds, so it also picks up people talking to each other, the TV, or noise.

Was the LAST LINE said TO Karu? To Karu = a request, a question, an answer to Karu's question, or feedback meant for the assistant. Not to Karu = people talking to each other, a comment about something else, TV, noise, half sentences.

{before}LAST LINE: "{text}"

Answer only with JSON: {{"to_karu": true}} or {{"to_karu": false}}."""


def judge(text, prev=None):
    """True if the local model is sure the line was said to Karu; False when it isn't (or can't answer: then it stays home)."""
    import httpx, brain
    before = f'Just before, someone said: "{prev[0]}"\nKaru answered: "{prev[1] or "(nothing)"}"\n\n' if prev else ""
    try:
        r = brain.other({"stream": False, "think": False,
            "format": {"type": "object", "properties": {"to_karu": {"type": "boolean"}}, "required": ["to_karu"]},
            "options": {"temperature": 0, "num_predict": 20},
            "messages": [{"role": "user", "content": JUDGE.format(before=before, text=text)}]}, 120)
        return json.loads(r["message"]["content"]).get("to_karu") is True
    except Exception:
        return None


def _utterances(since):
    import intent_log
    c = intent_log.conn()
    rows = c.execute("SELECT ts,text,route,action,latency_ms,reply FROM utterances WHERE ts>=? ORDER BY ts", (since,)).fetchall()
    c.close()
    return [dict(zip(("ts", "text", "route", "action", "ms", "reply"), r)) for r in rows]


def _journal_errors():
    try:
        out = _sh("journalctl", "-u", "taskd-api", "-u", "taskd-worker", "-u", "taskd-automations", "--since", f"-{DAYS}d",
                  "--no-pager", "-o", "cat", timeout=60)
    except Exception as e:
        return [f"(couldn't read the journal: {type(e).__name__})"]
    counts = {}
    for line in out.splitlines():
        if not re.search(r"Traceback|Error|ERROR|ERR |Exception|failed|refused", line): continue
        if LOC_JOURNAL.search(line) or re.search(r"\bheard\b|wake word|said|transcri", line, re.I): continue
        line = QUOTED.sub("'…'", SECRET.sub("[secret]", line.strip()))[:300]
        counts[line] = counts.get(line, 0) + 1
    return [f"{n}× {l}" if n > 1 else l for l, n in sorted(counts.items(), key=lambda x: -x[1])][:120]


def export(days=DAYS, use_model=True):
    """-> (report markdown, stats dict). Built entirely at home; this is the only thing Claude sees."""
    since = time.time() - days * 86400
    rows, zones, for_karu = _utterances(since), _zone_re(), _for_karu_re()
    kept, dropped, prev, withheld = [], [], None, 0
    for u in rows:
        text = (u["text"] or "").strip()
        ok = bool(for_karu.search(text)) or (judge(text, prev) if use_model else None)
        if ok is None: withheld += 1
        if not ok:
            dropped.append(u)
        else:
            if (u["action"] or "").startswith("map.") or LOC_ASK.search(text):
                u["reply"] = LOCATION if u["reply"] else u["reply"]
            u["text"], u["reply"] = scrub(text, zones), scrub(u["reply"], zones, said_by_karu=True)
            kept.append(u)
        prev = (text, u["reply"]) if ok else None   # never hand the model words that weren't for Karu as context

    t0, t1 = datetime.fromtimestamp(since, TZ), now()
    out = [f"# What Karu was asked, {t0:%a %d %b} to {t1:%a %d %b %Y} ({config.TZ_NAME})", ""]
    routes = {}
    for u in kept: routes[u["route"]] = routes.get(u["route"], 0) + 1
    lat = {}
    for u in kept:
        if u["ms"]: lat.setdefault(u["route"], []).append(u["ms"])
    out += ["## Numbers", f"- {len(kept)} lines said to Karu; routes: " + ", ".join(f"{k} {v}" for k, v in sorted(routes.items(), key=lambda x: -x[1])),
            f"- not understood (route in {', '.join(NOT_UNDERSTOOD)}): {sum(u['route'] in NOT_UNDERSTOOD for u in kept)}",
            f"- slower than {SLOW_MS / 1000:.0f} s: {sum((u['ms'] or 0) > SLOW_MS for u in kept)}",
            "- latency by route (median / max, s): " + ", ".join(f"{k} {statistics.median(v) / 1000:.1f}/{max(v) / 1000:.1f}" for k, v in sorted(lat.items()))]
    if dropped:
        acted = [u for u in dropped if u["action"] or u["route"] == "brain-chat" or u["reply"]]
        what = {}
        for u in acted:
            k = u["action"] or ("chat reply" if u["route"] == "brain-chat" else u["route"])
            what[k] = what.get(k, 0) + 1
        out.append(f"- {len(dropped)} lines weren't said to Karu (people talking to each other, TV, noise; their words were removed "
                   f"before this report). Karu still answered or acted on {len(acted)} of them"
                   + (": " + ", ".join(f"{k} ×{v}" for k, v in sorted(what.items(), key=lambda x: -x[1])) if what else "") + ".")
    if withheld:
        out.append(f"- the local model couldn't judge {withheld} lines, so they were withheld too")
    out += ["", "## Conversations",
            "Format: time [route action latency] \"what was said\" -> \"Karu's reply\". A gap of 5+ minutes starts a new block.", ""]
    last = 0
    for u in kept:
        t = datetime.fromtimestamp(u["ts"], TZ)
        if u["ts"] - last > 300: out += ["", f"### {t:%a %d %b %H:%M}"]
        last = u["ts"]
        tag = " ".join(x for x in (u["route"], u["action"], f"{(u['ms'] or 0) / 1000:.1f}s") if x)
        out.append(f"- {t:%H:%M:%S} [{tag}] \"{u['text']}\"" + (f" -> \"{u['reply']}\"" if u["reply"] else " -> (nothing)"))
    errs = _journal_errors()
    out += ["", "## Errors in the service logs (taskd-api, taskd-worker, taskd-automations; quotes shortened to '…')", ""]
    out += [f"- {e}" for e in errs] or ["- none"]
    return "\n".join(out) + "\n", {"kept": len(kept), "dropped": len(dropped), "errors": len(errs)}


# ---------------- tests: what fails after the change that didn't before ----------------
def _tests(wt):
    """{name: passed} for every test script in the worktree (they're plain scripts: exit 0 = pass)."""
    d = os.path.join(wt, "taskd")
    cmds = {f: [PY, f] for f in sorted(os.listdir(d)) if re.match(r"test_\w+\.py$", f)}
    tdir = os.path.join(d, "automations", "tests")
    if os.path.isdir(tdir):
        cmds.update({f"automations/tests/{f}": [PY, "-m", "automations.tests." + f[:-3]]
                     for f in sorted(os.listdir(tdir)) if re.match(r"test_\w+\.py$", f)})
    res = {}
    for name, cmd in cmds.items():
        try: res[name] = subprocess.run(cmd, cwd=d, capture_output=True, timeout=300, env=ENV).returncode == 0
        except subprocess.TimeoutExpired: res[name] = False
    return res


# ---------------- the weekly run ----------------
PROMPT = """You are improving Karu, this household's voice assistant. You are in a fresh git worktree of its code on branch {branch}; the live copy elsewhere is not touched, and nothing you do here goes live until the family approves it. Read CLAUDE.md first; its rules apply.

Below is a report of what Karu was asked in the last {days} days, made at home: what was said, how Karu routed it, what it did and how long it took, plus errors from the service logs. Location answers and speech that wasn't meant for Karu were removed before you saw it.

Your job:
1. Find the most valuable problems: requests Karu misunderstood or couldn't do, things people had to repeat or correct, wrong actions, Karu reacting to speech that wasn't for it, slow answers, errors, things people clearly wanted.
2. Pick at most 3 small, safe improvements with the best value for the effort, and implement them. Prefer fixing misunderstandings and bugs over new features; a small new feature is fine when people clearly asked for it.
3. Test each change. The test scripts are plain scripts: `~/karu/venv/bin/python test_x.py` and `~/karu/venv/bin/python -m automations.tests.test_x` (from taskd/). Add a test when it's cheap. A test must never write the real data in ~/karu/data: use a temporary directory, as test_agenda.py does.
4. Commit each improvement on this branch (git add + git commit, one commit each, a clear message in the style of `git log`).

Never: edit selfimprove.py, deploy/, CLAUDE.md or .gitignore; read anything in ~/karu/data or ~/karu/health; push, merge, switch branches, restart services or install packages. Stay within {max_files} files and {max_lines} changed lines in total. If nothing is worth changing, change nothing.

Your final message is sent as it is to the family's Telegram group (the people who live here, who are not programmers), so write it for them: plain text, no markdown, under 1200 characters.
- First line: a short title.
- What you noticed this week: 1 to 3 lines starting with "• ".
- What you changed and what it means for them: one line per change, starting with "✔ ".
- Optionally one line starting with "💡 " for something worth doing that you didn't do.
If you changed nothing, start the message with "NO CHANGES" and say briefly what you noticed.

=== REPORT ===
{report}"""


def _notify(text, buttons=None):
    """-> Telegram message id, or None (Telegram not set up / unreachable: the run still finishes, see status)."""
    try:
        import telegram
        m = telegram.send(text, buttons=buttons)
        return m.get("message_id") if isinstance(m, dict) else None
    except Exception as e:
        _log(f"telegram: {e}")
        return None


def _drop_buttons(st):
    if not st.get("message_id"): return
    try:
        import telegram
        telegram._call("editMessageReplyMarkup", chat_id=telegram.settings().get("chat_id"),
                       message_id=st["message_id"], reply_markup={"inline_keyboard": []})
    except Exception:
        pass


def _remove_worktree(st):
    wt = st.get("worktree")
    if wt and os.path.isdir(wt):
        _sh("git", "worktree", "remove", "--force", wt, check=False)   # the branch keeps every commit


def run(dry=False):
    lock = _lock()
    if not lock: return _log("another selfimprove run is busy")
    st = state()
    if st.get("status") in ("proposed", "approved"):
        _log(f"last proposal {st['id']} was still open: expiring it")
        _drop_buttons(st); _remove_worktree(st); _save(status="expired")
    rid = now().strftime("%Y-%m-%d")
    branch, wt = f"karu/improve-{rid}", os.path.join(WT_ROOT, rid)
    work = os.path.join(DIR, rid); os.makedirs(work, exist_ok=True)

    _log("building the report (local model judges what was said to Karu)")
    report, stats = export()
    with open(os.path.join(work, "report.md"), "w", encoding="utf-8") as f: f.write(report)
    _log(f"report: {stats}")
    if not stats["kept"] and not stats["errors"]:
        return _log("nothing said to Karu and no errors this week: skipping")
    if dry: return _log(f"dry run: report in {work}/report.md, nothing sent")

    target = _sh("git", "rev-parse", "--abbrev-ref", "HEAD")
    base = _sh("git", "rev-parse", "HEAD")
    if _sh("git", "branch", "--list", branch): branch += now().strftime("-%H%M")
    os.makedirs(WT_ROOT, exist_ok=True)
    _sh("git", "worktree", "add", "-b", branch, wt, base)
    st = _save(id=rid, branch=branch, worktree=wt, base=base, target=target, status="running", started=time.time(),
               message_id=None, approved_by=None)
    _log("baseline tests"); _save(before=_tests(wt))

    _log("claude: start")
    allowed = ["Read", "Edit", "Write", "Glob", "Grep", "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)",
               "Bash(git show:*)", "Bash(git add:*)", "Bash(git commit:*)", f"Bash({PY}:*)", "Bash(~/karu/venv/bin/python:*)",
               "Bash(node --check:*)", "Bash(ls:*)", "Bash(cd:*)", "Bash(grep:*)", "Bash(head:*)", "Bash(wc:*)"]
    denied = [f"Read(/{REPO}/data/**)", f"Read(/{REPO}/health/**)", f"Edit(/{REPO}/data/**)", f"Write(/{REPO}/data/**)",
              "Bash(sudo:*)", "Bash(systemctl:*)", "Bash(curl:*)", "Bash(git push:*)", "Bash(git merge:*)", "Bash(git checkout:*)",
              "Bash(git switch:*)", "Bash(git reset:*)", "Bash(git rebase:*)", "Bash(pip:*)", "WebFetch", "WebSearch"]
    prompt = PROMPT.format(branch=branch, days=DAYS, max_files=MAX_FILES, max_lines=MAX_LINES, report=report)
    try:
        r = subprocess.run([CLAUDE, "-p", "--model", CLAUDE_MODEL, "--permission-mode", "acceptEdits", "--output-format", "json",
                            "--allowedTools", *allowed, "--disallowedTools", *denied],
                           input=prompt, cwd=os.path.join(wt, "taskd"), capture_output=True, text=True, timeout=CLAUDE_TIMEOUT_S, env=ENV)
        with open(os.path.join(work, "claude.json"), "w", encoding="utf-8") as f: f.write(r.stdout or r.stderr)
        res = json.loads(r.stdout)
        summary = (res.get("result") or "").strip()
        if res.get("is_error") or not summary: raise RuntimeError(summary[:300] or "no result")
    except Exception as e:
        _save(status="failed", error=f"claude: {e}"[:500])
        _notify(f"🐻 Karu's weekly improvement didn't run this week (Claude Code: {type(e).__name__}). Details: selfimprove.py status")
        return _log(f"claude failed: {e}")
    _log("claude: done")
    _finish(state(), summary)


def _finish(st, summary):
    """Claude is done: check its branch and offer it in Telegram. Also `selfimprove.py finish`, to redo this part alone."""
    base, branch, wt, rid, before = st["base"], st["branch"], st["worktree"], st["id"], st.get("before") or {}
    commits =int(_sh("git", "rev-list", "--count", f"{base}..{branch}") or 0)
    if not commits or summary.upper().startswith("NO CHANGES"):
        _remove_worktree(st); _save(status="nothing", summary=summary)
        _notify("🐻 " + re.sub(r"^NO CHANGES\W*", "", summary, flags=re.I) + "\n\n(Nothing was changed.)")
        return _log("no changes")

    problems, files, added, removed = [], [], 0, 0
    for line in _sh("git", "diff", "--numstat", f"{base}..{branch}").splitlines():
        a, d, path = line.split("\t", 2)
        files.append(path); added += int(a) if a.isdigit() else 0; removed += int(d) if d.isdigit() else 0
    bad = [f for f in files if f.startswith(FORBIDDEN)]
    if bad: problems.append("changed files it must not touch: " + ", ".join(bad))
    if len(files) > MAX_FILES or added + removed > MAX_LINES:
        problems.append(f"too big ({len(files)} files, {added + removed} lines; the limit is {MAX_FILES} files, {MAX_LINES} lines)")
    if _sh("git", "status", "--porcelain", cwd=wt):
        _sh("git", "stash", "--include-untracked", cwd=wt, check=False)   # uncommitted leftovers aren't part of the proposal
    for f in files:
        p = os.path.join(wt, f)
        if not os.path.exists(p): continue
        if f.endswith(".py") and subprocess.run([PY, "-m", "py_compile", p], capture_output=True, env=ENV).returncode:
            problems.append(f"{f} doesn't compile")
        if f.endswith(".js") and subprocess.run(["node", "--check", p], capture_output=True, env=ENV).returncode:
            problems.append(f"{f} has a JavaScript syntax error")
    _log("tests after the change"); after = _tests(wt)
    broke = [n for n, ok in after.items() if not ok and before.get(n, True)]
    if broke: problems.append("tests failing that passed before: " + ", ".join(broke))
    tests = f"{sum(after.values())}/{len(after)} test scripts pass" + (f" ({len(after) - sum(after.values())} were already failing)" if not broke and sum(after.values()) < len(after) else "")

    facts = f"\n\n{len(files)} file{'s' if len(files) != 1 else ''} changed (+{added} −{removed}), {commits} commit{'s' if commits != 1 else ''} · {tests}\nBranch: {branch}"
    if any(f.startswith(SENSITIVE) for f in files):
        facts += "\n⚠️ This changes telegram.py, where these approvals arrive: worth a careful look (git diff " + f"{base[:8]}..{branch})"
    if problems:
        _save(status="failed-checks", summary=summary, problems=problems)
        _notify("🐻 Karu's weekly improvement didn't pass the safety checks, so it won't be offered:\n• " + "\n• ".join(problems)
                + "\n\nWhat it tried:\n" + summary[:1500] + facts)
        return _log(f"checks failed: {problems}")
    mid = _notify("🐻 " + summary[:2500] + facts, buttons=[[{"text": "✅ Approve", "callback_data": f"si:approve:{rid}"},
                                                         {"text": "❌ Reject", "callback_data": f"si:reject:{rid}"}]])
    _save(status="proposed", summary=summary, files=files, message_id=mid, proposed=time.time())
    _log(f"proposed {branch}: {files}")


# ---------------- the buttons (called from telegram.py, inside taskd-api) ----------------
def on_button(data, by=""):
    """'si:approve:<id>' / 'si:reject:<id>' -> the reply for the group. Approve only marks it: `apply` (cron, a separate
    process) merges and restarts taskd-api, which can't restart itself and still check the result."""
    _, action, rid = (data.split(":", 2) + ["", ""])[:3]
    st = state()
    if st.get("id") != rid or st.get("status") != "proposed":
        return "That proposal isn't open any more."
    if action == "approve":
        _save(status="approved", approved_by=by, approved=time.time())
        return f"👍 Approved by {by or 'someone'}. Applying it within a minute; I'll say here when Karu is back."
    if action == "reject":
        _remove_worktree(st); _save(status="rejected", approved_by=by)
        return f"Rejected by {by or 'someone'}: nothing changed. (The work stays on branch {st['branch']}.)"
    return None


# ---------------- applying an approved proposal (cron, every minute) ----------------
def _healthy(since):
    for _ in range(12):
        time.sleep(5)
        api = _sh("systemctl", "is-active", "taskd-api", check=False)
        worker = _sh("systemctl", "is-active", "taskd-worker", check=False)
        up = "Application startup complete" in _sh("journalctl", "-u", "taskd-api", "--since", f"@{int(since)}", "--no-pager", "-o", "cat", check=False)
        if api == "active" and worker == "active" and up:
            time.sleep(10)   # Restart=always: a crash loop would flip it again within seconds
            return _sh("systemctl", "is-active", "taskd-api", check=False) == "active"
    return False


def _restart():
    t = time.time()
    for svc in ("taskd-api", "taskd-worker"):   # sudoers allows exactly these two commands, one service each
        _sh("sudo", "-n", "systemctl", "restart", svc, check=False)
    return t


def apply():
    st = state()
    if st.get("status") != "approved": return
    lock = _lock()
    if not lock: return
    branch, rid = st["branch"], st["id"]
    cur = _sh("git", "rev-parse", "--abbrev-ref", "HEAD")
    if cur != st["target"]:
        _save(status="merge-failed", error=f"the live checkout is on {cur}, not {st['target']}")
        return _notify(f"🐻 Couldn't apply it: the live code is on branch {cur} now, not {st['target']}. The work stays on {branch}.")
    first = (st.get("summary") or "").splitlines()[0][:100] if st.get("summary") else rid
    r = subprocess.run(["git", "merge", "--no-ff", "--no-edit", "-m", f"Weekly self-improvement {rid}: {first} (approved by {st.get('approved_by') or '?'})",
                        branch], cwd=REPO, capture_output=True, text=True, env=ENV)
    if r.returncode:
        _sh("git", "merge", "--abort", check=False)
        _save(status="merge-failed", error=(r.stdout + r.stderr)[-500:])
        return _notify(f"🐻 Couldn't apply it: it clashes with changes in the live code that aren't committed yet "
                       f"(someone is working on the same files). Nothing changed; the work stays on {branch}.")
    merge = _sh("git", "rev-parse", "HEAD")
    _log(f"merged {branch} as {merge[:8]}; restarting")
    if _healthy(_restart()):
        _remove_worktree(st); _save(status="applied", merge=merge, applied=time.time())
        extra = ("\nThe automations engine changed too: it needs `sudo systemctl restart taskd-automations` to pick that up."
                 if any(f.startswith(ENGINE) for f in st.get("files") or []) else "")
        return _notify("✅ Applied: Karu restarted with this week's improvements." + extra)
    _log("not healthy after the restart: reverting")
    _sh("git", "revert", "-m", "1", "--no-edit", merge, check=False)
    ok = _healthy(_restart())
    _save(status="reverted", merge=merge)
    _notify("❌ Karu didn't come back up after the update, so I undid it" + (" and it's running again." if ok else
            ", but it still isn't running: check `journalctl -u taskd-api -n 50`.") + f" The work stays on {branch}.")


def main(argv=None):
    p = argparse.ArgumentParser(description="Karu's weekly self-improvement")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="print the report Claude would get (nothing is sent)")
    e.add_argument("--days", type=int, default=DAYS); e.add_argument("--no-model", action="store_true", help="skip the local judge")
    sub.add_parser("run", help="the weekly run").add_argument("--dry", action="store_true", help="only build the report")
    sub.add_parser("finish", help="redo the checks and the Telegram offer for the current run (Claude's work is kept)")
    sub.add_parser("apply", help="merge an approved proposal (cron, every minute)")
    sub.add_parser("status")
    a = p.parse_args(argv)
    if a.cmd == "export":
        report, stats = export(a.days, use_model=not a.no_model)
        print(report); print(stats, file=sys.stderr)
    elif a.cmd in ("run", "finish"):
        try:
            if a.cmd == "run": run(dry=a.dry)
            else:
                st = state()
                with open(os.path.join(DIR, st["id"], "claude.json"), encoding="utf-8") as f:
                    _finish(st, (json.load(f).get("result") or "").strip())
        except Exception as e:   # never die silently: the family hears about it
            _log(f"crashed: {e!r}"); _save(status="failed", error=repr(e)[:500])
            _notify(f"🐻 Karu's weekly improvement stopped with an error ({type(e).__name__}). See: selfimprove.py status")
            raise
    elif a.cmd == "apply": apply()
    elif a.cmd == "status": print(json.dumps(state(), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
