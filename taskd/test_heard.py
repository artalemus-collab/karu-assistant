"""Tests for heard.py: a misheard word set right by what Karu just said, and every wrong swap a looser version made on
Alex's own past turns  kept as it was.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_heard.py
"""
import heard

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))

STATION = "The weather station at home says 22.8 degrees, humidity 50 percent, and the pressure is 969."
# (heard, Karu's last reply, what Alex said before it, what it should become)
CASES = [
    ("What does it mean, that treasure? Does it mean it's high or low?", STATION, "what does the weather station say?",
     "What does it mean, that pressure? Does it mean it's high or low?"),
    # Karu echoed the mishearing: Alex's correction, said once or four times, stays
    ("No, I said pressure.", "Treasure usually means something very valuable.", "What does it mean, that treasure?", None),
    ("Karu, I mean the temperature, the pressure. Not pressure, pressure, pre, pre, pressure.",
     "Treasure usually means something very valuable.", "What does it mean, that treasure?", None),
    # the looser version's wrong swaps, on Alex's real turns
    ("can you play some jaz", "Give me a command or tell me what to search for, like a random Beatles song on the music player?", "", None),
    ("can you find me a recipe to make some crepes", "Here's a crepe recipe.", "", None),
    ("No, not scorch, don't worry. Everything is fine.", "I do not understand what you mean by Scorched Alamos. Sorry.", "", None),
    ("Can you turn on the light?", "I understand. Is there anything else I can help you with right now?", "", None),
    ("A logical phenomenon that is caused by reflection.", "Paused.", "", None),
    ("Yes, I wanted to play something else. I actually want it.", "Did the video you wanted play?", "", None),
    ("Hey Karu, can you open my last WhatsApp message?", "I cannot open WhatsApp messages for you.", "", None),
    ("Maybe some technique. Do you have any technique to advise me?", "Are you looking for some basic carpentry techniques or some advice?", "", None),
    # nothing to go on
    ("What's the weather like?", "", "", None),
    ("Play some jazz", "Playing Calm Electronic Mix on your phone.", "", None),
]
for text, last, prev, want in CASES:
    got = heard.fix(text, last, prev)
    check(f"{text[:60]!r}", got == (want or text), got)

print("\nALL PASS" if not failed else f"\n{failed} FAILED")
raise SystemExit(1 if failed else 0)
