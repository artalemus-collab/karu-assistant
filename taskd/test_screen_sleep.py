""""Go to sleep, Karu" turns the dashboard screen off instantly (screen.exact), using the real phrases in dashx.js.
In memory only: nothing is sent to the dashboard and nothing is written.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_screen_sleep.py
"""
import json, re, sys
import screen

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))

src = open("dashx.js", encoding="utf-8").read()
def phrases(aid):
    m = re.search(r'\{id:"' + re.escape(aid) + r'".*?phrases:(?:withName\()?(\[[^\]]*\])', src, re.S)
    return json.loads(m.group(1))
acts = [{"id": aid, "label": aid, "done": "Good night." if aid == "app.sleep_screen" else "Done.", "available": True, "phrases": phrases(aid)}
        for aid in ("app.sleep_screen", "fox.nap")]
screen.ui_state({"actions": acts, "context": {}})

for text in ["Go to sleep.", "Just go to sleep, Karu.", "And you can go sleep now.", "you can go to sleep now",
             "Karu, go to sleep please", "turn the screen off"]:
    r = screen.exact(text)
    check(f"{text!r} -> screen off", r and r[1].get("action") == "app.sleep_screen", r)
for text in ["I'm going to sleep", "I can go to sleep, Karu.", "time to go to sleep kids", "the kids should go to sleep"]:
    r = screen.exact(text)
    check(f"{text!r} -> not the screen", not r or r[1].get("action") != "app.sleep_screen", r)
r = screen.exact("bear go to sleep")
check("'bear go to sleep' still lets the bear nap", r and r[1].get("action") == "fox.nap", r)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
