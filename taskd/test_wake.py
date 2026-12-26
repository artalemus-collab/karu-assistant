"""Tests for wake.js's pure wake-word logic (window.wakeLib), run through JavaScriptCore (no DOM/browser needed --
see automations/tests/jsc.py). wake.js skips its browser part entirely when there's no `document`/`window.DASH`,
leaving just the pure helpers reachable, same pattern as test_sky.py uses for sky.js.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_wake.py
"""
import json, sys
from automations.tests.jsc import JS

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

def new_ctx(persona=None):
    ctx = JS()
    ctx.eval('var window={' + (f'PERSONA:{json.dumps(persona)}' if persona else '') + '};var location={search:""};')
    ctx.eval(open("wake.js", encoding="utf-8").read())
    return ctx

def j(ctx, expr):
    return json.loads(ctx.eval("JSON.stringify(" + expr + ")"))

ctx = new_ctx()

# ---------------- default persona: the new name (Karu) and the kept-working alias (Flick) ----------------
scenario("wakeMatch(): the canonical name and its common misheard spellings all wake it")
GOOD = ["hey karu", "hey Karu", "hey KARU", "okay karu", "ok karu", "hi karu",
        "hey karoo", "hey caru", "hey kuru", "hey karou", "hey carew", "hey karo", "hey kahroo", "hey curu",
        "hey karu play some music", "um hey karu what time is it"]
for phrase in GOOD:
    m = j(ctx, f'window.wakeLib.wakeMatch({json.dumps(phrase)}, "en")')
    check(f"{phrase!r} wakes it", m is not None, m)

scenario("bargeIn(): cutting Karu off while he answers, and not cutting himself off with his own voice")
SAYING = "Why did the scarecrow win an award? Because he was outstanding in his field. Want another one?"
for text, want in [("stop", ""), ("Stop.", ""), ("Karu, stop!", ""), ("okay stop please", ""), ("be quiet", ""), ("that's enough", ""),
                   ("wait", ""), ("hey karu", ""), ("Hey Karu, stop.", ""), ("hey karu what's the weather", "whats the weather"),
                   ("Hey Karu, play some jazz.", "play some jazz"),
                   ("Because he was outstanding in his field.", None), ("why did the scarecrow win an award", None),
                   ("want another one", None), ("thank you", None), ("", None), ("I love that joke", None),
                   ("stop the music", None)]:
    m = j(ctx, f'window.wakeLib.bargeIn({json.dumps(text)}, {json.dumps(SAYING)}, "en")')
    got = None if m is None else m["rest"]
    check(f"{text!r} while he tells a joke -> {want!r}", got == want, got)
m = j(ctx, 'window.wakeLib.bargeIn("I will stop", "Okay, I will stop the music now.", "en")')
check("his own 'I will stop' isn't a stop", m is None, m)
m = j(ctx, 'window.wakeLib.bargeIn("hey karu", "Hi, I am Karu, hey Karu is my name.", "en")')
check("his own 'hey Karu' isn't a wake", m is None, m)
m = j(ctx, 'window.wakeLib.bargeIn("hey karu stop", "I am Karu, your assistant.", "en")')
check("'hey Karu stop' while he says his name still stops him", m is not None and m["rest"] == "", m)

scenario("unfinished(): a sentence that isn't over waits for the rest")
for text, want in [("Oh, okay, and...", True), ("Um...", True), ("we need to walk Biscuit again and probably", True), ("So,", True),
                   ("I went to the", True), ("play some jazz", False), ("How can we entertain Biscuit?", False), ("I like it", False),
                   ("what is the weather", False), ("Actually, what's the weather like?", False), ("I'd like", True), ("", False)]:
    got = j(ctx, f'window.wakeLib.unfinished({json.dumps(text)})')
    check(f"{text!r} unfinished: {want}", got == want, got)

scenario("wakeMatch(): the old name (Flick) still works as an alias")
for phrase in ["hey flick", "hey Flick", "okay flick", "hey flic", "hey flik", "hey click"]:
    m = j(ctx, f'window.wakeLib.wakeMatch({json.dumps(phrase)}, "en")')
    check(f"{phrase!r} still wakes it (alias)", m is not None, m)

scenario("wakeMatch(): Robin (the user's wife) never wakes it, even said right after a wake-first word")
for phrase in ["hey robin", "okay robin", "hi robin", "hey Robin", "hey robyn"]:
    m = j(ctx, f'window.wakeLib.wakeMatch({json.dumps(phrase)}, "en")')
    check(f"{phrase!r} does NOT wake it", m is None, m)

scenario("wakeMatch(): unrelated speech never wakes it")
for phrase in ["what time is it", "play some jazz", "turn up the volume", "hello there", "the weather is nice"]:
    m = j(ctx, f'window.wakeLib.wakeMatch({json.dumps(phrase)}, "en")')
    check(f"{phrase!r} does NOT wake it", m is None, m)

scenario("wakeMatch(): the matched alias and edit distance are reported (for /voice/wake-hit logging)")
m = j(ctx, 'window.wakeLib.wakeMatch("hey karoo", "en")')
check("exact alias list match (karoo) reports distance 0", m is not None and m["distance"] == 0, m)
m = j(ctx, 'window.wakeLib.wakeMatch("hey karu", "en")')
check("canonical name (karu) is itself in wake_aliases -> distance 0", m is not None and m["distance"] == 0, m)

# ---------------- the fuzzy matcher directly ----------------
scenario("wakeWordMatch(): a one-letter-off misspelling of an alias still matches, within wake_fuzzy_distance")
m = j(ctx, 'window.wakeLib.wakeWordMatch("karru", window.wakeLib.PERSONA)')   # one extra letter vs "karu"
check("'karru' (1 edit from karu) matches", m is not None, m)
m = j(ctx, 'window.wakeLib.wakeWordMatch("xyzzy", window.wakeLib.PERSONA)')
check("'xyzzy' (nowhere close) does not match", m is None, m)

scenario("levenshtein(): sanity-checked against hand-computed distances")
for a, b, d in [("karu", "karu", 0), ("karu", "karo", 1), ("karu", "karoo", 2), ("robin", "karu", 5), ("flick", "flic", 1)]:
    got = int(ctx.eval(f'window.wakeLib.levenshtein({json.dumps(a)},{json.dumps(b)})'))
    check(f"levenshtein({a!r},{b!r}) == {d} (got {got})", got == d, got)

# ---------------- isNoise(): conversational filler / bracketed non-speech markers ----------------
scenario("isNoise(): known filler and bracketed markers are noise; real speech is not")
for t in ["thank you", "bye", "um", "[BLANK_AUDIO]", "(music)", "", "   "]:
    check(f"{t!r} is noise", bool(j(ctx, f'window.wakeLib.isNoise({json.dumps(t)})')))
for t in ["play some jazz", "hey karu", "what's the weather"]:
    check(f"{t!r} is not noise", not j(ctx, f'window.wakeLib.isNoise({json.dumps(t)})'))

# ---------------- a custom persona config (as if window.PERSONA came from a different persona.json) ----------------
scenario("wakeMatch() respects a custom persona config (e.g. after editing persona.json)")
custom = {"name": "Nova", "aliases": [], "wake_first_words": ["hey", "ok", "okay"], "wake_first_words_fr": [],
          "wake_aliases": ["nova", "nowa"], "wake_exclude": ["robin"], "wake_fuzzy_distance": 1}
ctx2 = new_ctx(custom)
m = j(ctx2, 'window.wakeLib.wakeMatch("hey nova", "en")')
check("custom persona: 'hey nova' wakes it", m is not None, m)
m = j(ctx2, 'window.wakeLib.wakeMatch("hey karu", "en")')
check("custom persona: the OLD name (karu) no longer wakes it once persona.json names someone else", m is None, m)
m = j(ctx2, 'window.wakeLib.wakeMatch("hey robin", "en")')
check("custom persona: Robin still excluded", m is None, m)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
