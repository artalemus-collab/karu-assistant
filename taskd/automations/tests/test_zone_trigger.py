"""Tests for the engine's @on_zone support (automations/engine.py, automations/__init__.py): a person's Home
Assistant zone state (not just home/not-home) changing fires "leave" for the old zone and "enter" for the new
one, matched by person and by zone name ("any" or a specific one), surviving restarts -- through the REAL
engine, ctx and taskd-api routers, with a faked Home Assistant (see fakes.py).

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_zone_trigger
"""
import sys, os, tempfile
from automations.tests.fakes import World

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

PROBE = '''
from automations import on_zone, on_demand

META = {"id": "zone_probe", "name": "Zone probe"}

@on_zone("anyone", "any", "enter")
def any_enter(ctx):
    seen = ctx.state.get("enters") or []
    seen.append([ctx.event["who"], ctx.event["zone"]])
    ctx.state["enters"] = seen
    ctx.log(f"enter: {ctx.event['who']} -> {ctx.event['zone']}")

@on_zone("anyone", "any", "leave")
def any_leave(ctx):
    seen = ctx.state.get("leaves") or []
    seen.append([ctx.event["who"], ctx.event["zone"]])
    ctx.state["leaves"] = seen
    ctx.log(f"leave: {ctx.event['who']} <- {ctx.event['zone']}")

@on_zone("Robin", "Robin\\'s work", "enter")
def robin_work_enter(ctx):
    n = (ctx.state.get("robin_work_enters") or 0) + 1
    ctx.state["robin_work_enters"] = n

@on_zone("Alex", "any", "enter")
def alex_only_enter(ctx):
    n = (ctx.state.get("alex_enters") or 0) + 1
    ctx.state["alex_enters"] = n

@on_demand
def noop(ctx):
    pass
'''

d = tempfile.mkdtemp(prefix="zone-probe-")
open(os.path.join(d, "zone_probe.py"), "w").write(PROBE)

def W(**kw):
    w = World("zone_probe.py", folder=d, start=kw.pop("start", "12:00"), **kw)
    w.known_people = ["Alex", "Robin"]
    return w

# ---------------- the engine loads a file using @on_zone without error ----------------
scenario("@on_zone loads through the safety checker")
from automations.engine import load_file
a = load_file(os.path.join(d, "zone_probe.py"))
check("no load error", a.error is None, a.error)
check("4 @on_zone handlers found", sum(1 for _, t in a.handlers if t["type"] == "zone") == 4, a.handlers)

# ---------------- first poll: no baseline yet, nothing fires ----------------
scenario("the very first poll never fires (no prior zone to compare against)")
w = W()
w.zones["Robin"] = "Robin's work"
w.step(0)
check("nothing fired yet", w.state("zone_probe") == {}, w.state("zone_probe"))
w.cleanup()

# ---------------- a real zone change: leave + enter, in order ----------------
scenario("Robin: home -> Robin's work fires leave(home) then enter(Robin's work)")
w = W()
w.home = ["Alex", "Robin"]; w.step(0)          # baseline: both home
w.zones["Robin"] = "Robin's work"; w.step(0)
check("leave(home) recorded for Robin", ["Robin", "home"] in w.state("zone_probe").get("leaves", []), w.state("zone_probe"))
check("enter(Robin's work) recorded for Robin", ["Robin", "Robin's work"] in w.state("zone_probe").get("enters", []), w.state("zone_probe"))
check("specific-zone handler fired exactly once", w.state("zone_probe").get("robin_work_enters") == 1, w.state("zone_probe"))
check("Alex's own enter-count untouched (who= filter works)", w.state("zone_probe").get("alex_enters") is None, w.state("zone_probe"))
check("logged", any("enter: Robin -> Robin's work" in l for l in w.logs("zone_probe")), w.logs("zone_probe"))
w.cleanup()

# ---------------- leaving home ----------------
scenario("Alex: home -> not_home fires leave(home); no specific-zone handler for Alex fires")
w = W()
w.home = ["Alex"]; w.step(0)
w.home = []; w.step(0)
check("leave(home) recorded for Alex", ["Alex", "home"] in w.state("zone_probe").get("leaves", []), w.state("zone_probe"))
check("enter(not_home) recorded for Alex", ["Alex", "not_home"] in w.state("zone_probe").get("enters", []), w.state("zone_probe"))
check("Alex's any-enter handler fired once (not_home counts as entering a zone)", w.state("zone_probe").get("alex_enters") == 1, w.state("zone_probe"))
w.cleanup()

# ---------------- zone_matches: "any" vs a specific zone, case-insensitive ----------------
scenario("zone_matches()")
from automations.engine import zone_matches
check('"any" matches anything', zone_matches("any", "Robin's work") and zone_matches("Any", "home"))
check("a specific zone matches only itself, case-insensitively", zone_matches("Robin's Work", "robin's work") and not zone_matches("Robin's work", "home"))

# ---------------- survives a restart: no re-firing for an unchanged zone ----------------
scenario("a restart doesn't re-fire for a zone that hasn't actually changed")
w = W()
w.home = ["Alex", "Robin"]; w.step(0)
w.zones["Robin"] = "Robin's work"; w.step(0)
n_before = len(w.state("zone_probe")["enters"])
w.start_engine()                              # service restart: zone_state reloaded from the same sqlite file
w.step(0)                                      # zone unchanged since the restart
check("no extra enter/leave fired just from restarting", len(w.state("zone_probe")["enters"]) == n_before, w.state("zone_probe"))
w.zones["Robin"] = "home"; w.step(0)            # a real change after the restart still fires
check("a genuine change after the restart still fires", len(w.state("zone_probe")["enters"]) == n_before + 1, w.state("zone_probe"))
w.cleanup()

import shutil
shutil.rmtree(d, ignore_errors=True)
print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
