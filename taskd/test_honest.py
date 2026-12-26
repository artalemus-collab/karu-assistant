"""Tests for what Karu may say about his own doings (intent._split): a sentence of the talker's that claims an action
(only the doer acts) or claims to see a screen is never said; the doer's real result is, or that nothing was done.
The claims are Karu's own, from Alex's turns of 2026-11-07/08. The talker and the doer are faked; nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_honest.py
"""
import sys, re
import intent, converse, did, intent_log

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

did.log = lambda *a, **k: None
intent_log.log = lambda *a, **k: None

def turn(talker, doer):
    """One turn: the talker writes `talker` (a sentence at a time), the doer returns `doer` -> (said pieces, kept reply)."""
    def reply(text, history=None, on_text=None, **k):
        converse.why.failed = ""
        for p in re.split(r"(?<=[.!?])\s+", talker): on_text(p)
        return talker
    converse.reply = reply
    intent._doer = lambda *a, **k: doer
    said = []
    say, buttons, note = intent._split("x", [], (), said.append, None, None, 0.0)
    return said, say

DONE = ("brain", "Removed zebra from the shopping list.", [], None, None)

scenario("claims: held, and what's true is said")
for c in ["Here is some instrumental music for you.", "I'm sending it now.", "Trying a different playlist now.", "I just checked it.",
          "It should be coming through now.", "Sure, playing sensation and support.", "Playing a video now.", "I'll keep the music running just in case.",
          "Adding a village trip to today's schedule.", "I'm queuing it up.", "It's playing now.", "Marking kombucha on the calendar in twelve days.",
          "Swapping to the next video.", "I'll put on some mellow instrumental jazz.", "ok, I will open the map for you now."]:
    said, say = turn(c + " Is that okay?", None)
    check(f"not said, nothing done: {c!r}", said == [intent.WAIT_WORDS, intent.NOT_DONE] and c not in say, said)
said, say = turn("Okay, removing zebra from the list. Anything else?", DONE)
check("something done: only the doer's result", said == [intent.WAIT_WORDS, DONE[1]] and say == "One sec. " + DONE[1], (said, say))
said, say = turn("Good idea. I'm sending it now. Enjoy!", None)
check("what came before the claim is said", said == ["Good idea.", intent.NOT_DONE], said)

scenario("seeing: he can't")
for c in ["I see the lentil soup recipe on your phone.", "I see you're looking at photos of Biscuit, he looks very happy right now.",
          "I can see the app on your phone.", "I see Alex's phone is showing a recipe for lentil soup, and Robin's phone is on a map."]:
    said, say = turn(c + " It looks tasty.", None)
    check(f"set right: {c!r}", said == [intent.CANT_SEE] and say == intent.CANT_SEE, said)

scenario("ordinary talk is left alone")
for c in ["Oh, that sounds nice. Did Biscuit find any interesting smells on the walk?", "I see what you mean. That makes sense.",
          "Playing guitar is a lovely way to end the day. Do you play often?", "Autumn is beautiful. I like the cozy feeling it brings.",
          "For carpentry, always start with precise measurements. Getting those angles right makes all the difference.",
          "Adding a little salt helps the dough. Starting early helps too.", "I see you've had a long day. Tea?",
          "Pressure is just a measure of how much air is pushing down on us. High pressure usually means fair weather.",
          "I'll be here. Have a good night.", "Try turning off all the bright screens an hour before bed."]:
    said, say = turn(c, None)
    check(f"said as it is: {c[:50]!r}", say == c and intent.NOT_DONE not in said, said)
said, say = turn("Sure, coming up.", DONE)
check("an 'on it' and the result", said == ["Sure, coming up.", DONE[1]], said)
said, say = turn("Sure, coming up.", None)
check("an 'on it' with nothing done still says so", said == ["Sure, coming up.", intent.NOT_DONE], said)
story = "Once upon a time there was a fox. He lived by the river. Every day he sang. One day he said: I'm playing music now. The end."
said, say = turn(story, None)
check("a story may say 'playing' after its first sentences", say == story, said)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
