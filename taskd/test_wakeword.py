"""Tests for wakeword.py: wake.js's cases (test_wake.py), so the phone and the dashboard agree. With --clips, also real
Whisper on recordings in ~/android/sherpa/test/wav (pos_* should wake it), printing no words.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_wakeword.py [--clips]
"""
import asyncio, glob, os, sys, time, wave
import wakeword as w

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))

for t in ["hey karu", "hey Karu", "hey KARU", "okay karu", "ok karu", "hi karu", "Hey, Karu.", "Hey, Karu, what time is it?",
          "hey karoo", "hey caru", "hey kuru", "hey karou", "hey carew", "hey karo", "hey kahroo", "hey curu",
          "hey karu play some music", "um hey karu what time is it", "hey flick", "okay flick", "hey flic", "hey flik", "hey click"]:
    check(f"{t!r} wakes it", w.match(t) is not None)
for t in ["hey robin", "okay robin", "hi robin", "hey Robin", "hey robyn", "what time is it", "play some jazz", "turn up the volume", "hello there", "the weather is nice", "", "[BLANK_AUDIO]", "(music)", "thank you", "hey", "karu"]:
    check(f"{t!r} doesn't", w.match(t) is None, w.match(t))
check("the rest of the sentence", w.match("Hey, Karu, what time is it?")["rest"] == "what time is it")
check("exact alias distance 0", w.match("hey karoo")["distance"] == 0 and w.match("hey karu")["distance"] == 0)
check("one letter off matches", w.word_match("karru") is not None); check("nowhere close doesn't", w.word_match("xyzzy") is None)
for a, b, d in [("karu", "karu", 0), ("karu", "karo", 1), ("karu", "karoo", 2), ("robin", "karu", 5), ("flick", "flic", 1)]:
    check(f"levenshtein {a} {b}", w.levenshtein(a, b) == d)
for t in ["Hei, Karu.", "Hay Karu", "He, Karu, what time is it?", "Eh Karu", "Karu, what time is it?", "Karou", "Hei, Caru."]:
    check(f"{t!r} wakes the phone's check", w.match(t, any_accent=True) is not None)
    check(f"{t!r} still doesn't wake the dashboard's rule" if not t.startswith(("Karu", "Karou", "Hei", "He", "Hay", "Eh")) else f"{t!r}: dashboard rule unchanged", w.match(t) is None)
for t in ["Heikaru.", "Hikaru, what time is it?", "He, Karu.", "Hey flick"]:
    check(f"{t!r} wakes the phone's check", w.match(t, any_accent=True) is not None)
for t in ["Hey, Kiru!", "Hey, Karl.", "Hey, Paru, is nice.", "Hey, Kuro.", "Hey, Kari.", "A-Kara.", "hey click"]:
    check(f"{t!r} doesn't wake the phone's check", w.match(t, any_accent=True) is None, w.match(t, any_accent=True))
for t in ["he is a good dog", "hey there", "hey carol", "hey robin", "hei robin", "click on that", "caro is late", "the karu", "hey google", "he told me"]:
    check(f"{t!r} doesn't wake the phone's check", w.match(t, any_accent=True) is None, w.match(t, any_accent=True))
check("French first words only in French", w.match("eh karu") is None and w.match("eh karu", "fr") is not None)

if "--clips" in sys.argv:
    import monitor; monitor.start = lambda: None
    import api
    files = sorted(glob.glob(os.path.expanduser("~/android/sherpa/test/wav/*.wav")))
    res = {"pos": [0, 0], "neg": [0, 0]}; times = []; missed = []; false = []
    for f in files:
        with wave.open(f) as r: pcm = r.readframes(r.getnframes())
        t0 = time.time(); text = asyncio.run(api.whisper(pcm, "en")); times.append(time.time() - t0)
        hit = w.match(text, any_accent=True) is not None
        name = os.path.basename(f); kind = "pos" if name.startswith("pos") else "neg"
        res[kind][0] += 1; res[kind][1] += hit
        if kind == "pos" and not hit: missed.append(name)
        if kind == "neg" and hit: false.append(name)
    print(f"\nreal Whisper: woke on {res['pos'][1]} of {res['pos'][0]} that should, and {res['neg'][1]} of {res['neg'][0]} that shouldn't; median {sorted(times)[len(times)//2]:.1f}s")
    print("missed:", missed); print("false wakes:", false)

print("\nALL PASS" if not failed else f"\n{failed} FAILED")
sys.exit(1 if failed else 0)
