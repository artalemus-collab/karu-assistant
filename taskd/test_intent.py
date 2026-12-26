"""Regression tests for intent.py's routing: a phrase -> the action it should produce.

Two tiers:
  REGEX_CASES   -- must resolve without the router model at all (exact_youtube/exact_nav/musicwords.parse). Fast,
                   deterministic, no network. This is what CI / every run should check.
  LLM_CASES     -- need the router model (ROUTER_MODEL); slow (a cold call can take tens of seconds on a
                   CPU-only host -- see the comment above ROUTER_MODEL in intent.py) and needs network for the
                   genres() call. Run on demand with --llm.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_intent.py            # regex tier only
    cd ~/karu/taskd && ~/karu/venv/bin/python test_intent.py --llm      # both tiers (slow)
"""
import sys, time, argparse
import intent

def check(ok, detail):
    return ok, detail

# ---------------- tier 1: regex fast path (exact_youtube, exact_nav, musicwords.parse) -- no model, instant ----------------
# (text, expected) where expected is a predicate over the (route, mc) that decide() returns.
def yt_play(kind=None, query_has=None):
    def f(route, mc):
        if route != "exact" or not mc or mc.get("target") != "ytbrowse" or mc.get("cmd") != "play_search": return False
        if kind and mc.get("kind") != kind: return False
        if query_has and query_has.lower() not in mc.get("query", "").lower(): return False
        return True
    return f
def yt_set(key):
    return lambda route, mc: route == "exact" and mc and mc.get("target") == "ytbrowse" and mc.get("cmd") == "set_choice" and mc.get("key") == key
def music_cmd(cmd, **kw):
    def f(route, mc):
        if route not in ("regex",) or not mc or mc.get("target") is not None or mc.get("cmd") != cmd: return False
        return all(mc.get(k) == v for k, v in kw.items())
    return f
def nav_cmd(**kw):
    return lambda route, mc: route == "exact" and mc and mc.get("target") == "nav" and all(mc.get(k) == v for k, v in kw.items())

REGEX_CASES = [
    # --- the two concrete YouTube failures from the task, and close variants ---
    ("play Drums of Liberation on youtube", yt_play("video", "Drums of Liberation")),
    ("Can you search on YouTube and play Drums of Liberation?", yt_play("video", "Drums of Liberation")),
    ("search youtube for Drums of Liberation and play it", yt_play("video", "Drums of Liberation")),
    ("find Drums of Liberation on youtube", yt_play("video", "Drums of Liberation")),
    ("find me Drums of Liberation on youtube and play it", yt_play("video", "Drums of Liberation")),
    ("youtube Drums of Liberation", yt_play("video", "Drums of Liberation")),
    ("could you please play Drums of Liberation on youtube", yt_play("video", "Drums of Liberation")),
    # --- YouTube playlists ---
    ("play a youtube playlist of 90s hip hop", yt_play("playlist", "90s hip hop")),
    ("find me a youtube playlist of lofi beats", yt_play("playlist", "lofi beats")),
    ("search youtube for a playlist of chill music", yt_play("playlist", "chill music")),
    # --- set as welcome-home / morning song ---
    ("set this as my welcome home song", yt_set("welcome_home")),
    ("set that as the welcome home song", yt_set("welcome_home")),
    ("make this the morning song", yt_set("morning_greeting")),
    ("use it as my morning song", yt_set("morning_greeting")),
    # --- simple French bonus ---
    ("cherche les tambours sur youtube", yt_play("video", "les tambours")),
    ("joue du jazz sur youtube", yt_play("video", "jazz")),
    # --- music regex (pre-existing fast path; must keep working unchanged) ---
    ("play some jazz", music_cmd("play", query="jazz")),
    ("pause the music", music_cmd("pause")),
    ("skip this song", music_cmd("next")),
    ("play the next song", music_cmd("next")),
    ("resume the music", music_cmd("resume")),
    ("shuffle", music_cmd("shuffle")),
    ("what's playing", music_cmd("now")),
    ("mute", music_cmd("volume", value=0)),
    ("volume 40", music_cmd("volume", value=40)),
    ("turn the music down", music_cmd("volume", delta=-15)),
    ("turn the music up", music_cmd("volume", delta=15)),
    # --- navigator exact phrases (NAV_EXACT / VIDEO_EXACT) ---
    ("next step", nav_cmd(cmd="next_step")),
    ("previous step", nav_cmd(cmd="prev_step")),
    ("close", nav_cmd(cmd="close")),
    ("close the recipe", nav_cmd(cmd="close")),
    ("read the ingredients", nav_cmd(cmd="read_ingredients")),
    ("pause the video", nav_cmd(cmd="video_ctl", query="pause")),
    ("mute the video", nav_cmd(cmd="video_ctl", query="mute")),
    ("next video", nav_cmd(cmd="next_video")),
    # --- must NOT be caught by the new YouTube regex (plain music / plain chat) ---
    ("play some jazz on the stereo", lambda route, mc: not (mc and mc.get("target") == "ytbrowse")),
    # --- no command-ish words at all: plain chat -- never a command. With the brain (intent.BRAIN) it answers
    # the chat itself ("brain-chat", a spoken reply); without it, "skip" instantly to the chat model ---
    ("I had a lovely day at the park", lambda route, mc: (route == "skip" and mc is None) or (route == "brain-chat" and mc["target"] == "say")),
    ("my sister is visiting this weekend", lambda route, mc: (route == "skip" and mc is None) or (route == "brain-chat" and mc["target"] == "say")),
    # --- weather: code-computed, never the router model (real Home Assistant/Open-Meteo data, so only the
    # shape is checked here, not the actual weather) ---
    ("whats the weather", lambda route, mc: route == "exact" and mc and mc.get("target") == "say" and len(mc.get("say") or "") > 5),
    ("what is the weather today", lambda route, mc: route == "exact" and mc and mc.get("target") == "say"),
    ("is it going to rain", lambda route, mc: route == "exact" and mc and mc.get("target") == "say"),
    ("hey karu whats the weather like", lambda route, mc: route == "exact" and mc and mc.get("target") == "say"),
    # --- family location: code-computed from real Home Assistant presence; a known name answers directly, an
    # object name ("my phone", "the remote") must NEVER be answered as if it were a person ---
    ("where is robin", lambda route, mc: route == "exact" and mc and mc.get("target") == "say" and "robin" in mc["say"].lower()),
    ("where is alex", lambda route, mc: route == "exact" and mc and mc.get("target") == "say" and "alex" in mc["say"].lower()),
    ("is robin home", lambda route, mc: route == "exact" and mc and mc.get("target") == "say" and "robin" in mc["say"].lower()),
    ("is everyone home", lambda route, mc: route == "exact" and mc and mc.get("target") == "say"),
    ("where is everyone", lambda route, mc: route == "exact" and mc and mc.get("target") == "say"),
    ("where is my family", lambda route, mc: route == "exact" and mc and mc.get("target") == "say"),
    ("where is the remote", lambda route, mc: route != "exact"),
    ("where is my phone", lambda route, mc: route != "exact"),
]

# ---------------- family_location_sentence(): pure logic, a fake locations dict (no live HA dependency) ----------------
def test_family_location_pure():
    import dashdata
    real = dashdata.people_locations
    dashdata.people_locations = lambda: {"Alex": "home", "Robin": "Robin's work"}
    try:
        ok = 0
        cases = [
            (("Robin",), "Robin is at Robin's work."),
            (("robin",), "Robin is at Robin's work."),           # case-insensitive
            (("Alex",), "Alex is home."),
            (("Bob",), None),                                  # not a recognized person -- must refuse, not guess
            ((None,), "Alex is home. Robin is at Robin's work."),
        ]
        for args, expect in cases:
            got = intent.family_location_sentence(*args)
            passed = got == expect
            ok += passed
            print(f"{'PASS' if passed else 'FAIL'} [family_location_sentence] {args!r} -> {got!r} (expected {expect!r})")
        print(f"\nfamily_location_sentence (pure): {ok}/{len(cases)}")
        return ok, len(cases)
    finally:
        dashdata.people_locations = real

# ---------------- tier 2: router LLM (slow, needs network + ROUTER_MODEL) ----------------
def llm_action(action, confidence=None):
    def f(route, mc):
        if route == "clarify": return action == "clarify" or confidence == "low"
        if not route.startswith("llm"): return False
        if confidence == "low" and route != "llm-low": return False
        return True   # the action itself is checked by what _to_command() produced (see specific predicates below)
    return f

LLM_CASES = [
    # --- the generic-request failure example: ambiguous, so either a direct web_search or a clarifying question is right ---
    ("can you look on internet for the drums of liberation", lambda route, mc: route in ("llm", "llm-low", "clarify", "brain", "brain-text")),
    ("could you please look up the opening hours of the Louvre", lambda route, mc: route in ("llm", "llm-low", "clarify", "brain", "brain-text")),
    ("any chance you could get me a good quiche lorraine recipe from 750g", lambda route, mc: route.startswith(("llm", "brain")) and mc and mc.get("cmd") == "recipe"),
    ("we're having friends over, I'd love to bake a lemon tart", lambda route, mc: route.startswith(("llm", "brain")) and mc and mc.get("cmd") == "recipe"),
    ("how do you change a bike tyre, show me a video", lambda route, mc: route.startswith(("llm", "brain")) and mc and mc.get("cmd") in ("video", "play_search")),
    ("can you turn it up, I can't hear it", lambda route, mc: route.startswith(("llm", "brain")) and mc and mc.get("cmd") == "volume"),
    ("let's see the third one", lambda route, mc: route.startswith(("llm", "brain")) and mc and mc.get("cmd") == "open_result"),
    ("the neighbours' music was so loud last night", lambda route, mc: route in ("none", "llm-low", "skip", "brain-chat", "brain-none")),
    ("I listened to Radiohead all day yesterday", lambda route, mc: route in ("none", "llm-low", "skip", "brain-chat", "brain-none")),
    # PREFILTER doesn't recognise "made" (only "make"), so this never reaches the router at all -- "skip" is correct.
    ("I made an amazing risotto last week", lambda route, mc: route in ("none", "llm-low", "skip", "brain-chat", "brain-none")),
    ("what's your favourite thing to cook?", lambda route, mc: route in ("none", "llm-low", "skip", "brain-chat", "brain-none")),
    ("I watched a great youtube video about foxes yesterday", lambda route, mc: route in ("none", "llm-low", "skip", "brain-chat", "brain-none")),
]

ON_SCREEN = {"let's see the third one"}   # these need search results on the screen, as they would be in real use

def run(cases, label):
    ok = 0
    for text, pred in cases:
        t0 = time.time()
        saved = intent.nav.state()
        if text in ON_SCREEN:
            intent.nav.NAV.update(mode="results", payload={"kind": "web", "query": "test", "results": [{"title": f"r{i}", "url": f"https://e.com/{i}"} for i in range(5)]})
        try:
            route, mc = intent.decide(text)
            passed = pred(route, mc)
        except Exception as e:
            route, mc, passed = f"ERROR:{type(e).__name__}", None, False
        intent.nav.NAV.update(saved)
        ok += passed
        ms = round((time.time() - t0) * 1000)
        print(f"{'PASS' if passed else 'FAIL'} [{label}] {ms:>6}ms  {text!r}  -> {route} {mc}")
    print(f"\n{label}: {ok}/{len(cases)} ({round(100 * ok / len(cases))}%)")
    return ok, len(cases)

def test_station_pure():
    """The weather station answers for its readings, not for what they mean (that's the conversation's)."""
    cases = [("what does the weather station say?", True), ("how humid is it?", True), ("is it cold in the garden?", True),
             ("what's the pressure?", True), ("is it warm at home?", True),
             ("What does it mean, that pressure?", False), ("Does it mean it's high or low?", False),
             ("is that pressure normal?", False), ("why is the pressure dropping?", False), ("what's the forecast?", False)]
    ok = 0
    for t, want in cases:
        got = intent.station_question(t)
        ok += got == want
        print(("PASS " if got == want else "FAIL ") + f"station_question({t!r}) -> {got}")
    return ok, len(cases)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--llm", action="store_true", help="also run the slow router-LLM tier")
    a = p.parse_args()
    total_ok, total_n = run(REGEX_CASES, "regex")
    print()
    ok3, n3 = test_family_location_pure()
    total_ok += ok3; total_n += n3
    ok4, n4 = test_station_pure()
    total_ok += ok4; total_n += n4
    if a.llm:
        print()
        ok2, n2 = run(LLM_CASES, "llm")
        total_ok += ok2; total_n += n2
    else:
        print(f"\n(skipping the {len(LLM_CASES)}-case LLM tier -- rerun with --llm)")
    print(f"\nTOTAL: {total_ok}/{total_n}")
    return 0 if total_ok == total_n else 1

if __name__ == "__main__":
    sys.exit(main())
