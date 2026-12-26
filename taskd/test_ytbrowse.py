"""Tests for ytbrowse.py: the automation_media.json validation (no network needed) and the HTTP routes end to
end (search/playlist/resolve need real internet -- they hit real YouTube, same as nav.py's own DuckDuckGo
search has no mock in this codebase; CLAUDE.md's convention here is "test with curl or python", not mocking).

    cd ~/karu/taskd && ~/karu/venv/bin/python test_ytbrowse.py
"""
import os, sys, tempfile
from fastapi import FastAPI
from fastapi.testclient import TestClient
import ytbrowse as yb

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

# ---------------- media-choice validation (no network) ----------------
scenario("automation_media.json: validation")
yb.MEDIA_FILE = os.path.join(tempfile.mkdtemp(prefix="ytbrowse-test-"), "automation_media.json")

check("missing key -> None", yb.get_choice("welcome_home") is None)
e = yb.set_choice("welcome_home", video_id="rFZHOHl-L8A", title="Test")
check("set + get round-trips", yb.get_choice("welcome_home") == e, e)
check("source is always youtube", e["source"] == "youtube", e)
check("set_at recorded", bool(e.get("set_at")), e)

for label, key, kw in [
    ("key too long", "x" * 50, dict(video_id="rFZHOHl-L8A")),
    ("empty key", "", dict(video_id="rFZHOHl-L8A")),
    ("uppercase key", "Bad-Key", dict(video_id="rFZHOHl-L8A")),
    ("short video_id", "ok", dict(video_id="short")),
    ("video_id with bad chars", "ok", dict(video_id="abcdefghi!!")),
    ("short playlist_id", "ok", dict(playlist_id="a")),
    ("neither id given", "ok", dict()),
]:
    try:
        yb.set_choice(key, **kw)
        check(label, False, "should have raised YTError")
    except yb.YTError as err:
        check(label, True)

yb.clear_choice("welcome_home")
check("cleared", yb.get_choice("welcome_home") is None)
check("clearing twice doesn't raise", yb.clear_choice("welcome_home") is None)
try:
    yb.clear_choice("Bad-Key"); check("clear rejects a bad key", False)
except yb.YTError:
    check("clear rejects a bad key", True)

# a playlist-only choice, and both at once (video_id wins when ctx.music.play_choice reads it, but both are allowed)
e2 = yb.set_choice("morning_greeting", playlist_id="PLF3eNE6vR-4WsBf8qnJLqBywqX39QczxJ", title="A playlist")
check("playlist-only choice", e2["video_id"] is None and e2["playlist_id"] == "PLF3eNE6vR-4WsBf8qnJLqBywqX39QczxJ", e2)
d = yb._read_media()
check("file holds exactly what was set (welcome_home cleared, morning_greeting present)", set(d) == {"morning_greeting"}, d)

# ---------------- HTTP routes (in-process, real network for search/resolve) ----------------
scenario("HTTP routes")
app = FastAPI(); app.include_router(yb.router)
c = TestClient(app)

r = c.post("/youtube/media/bad key!", json={"video_id": "rFZHOHl-L8A"})
check("POST rejects a malformed key", r.status_code == 400, r.text)
r = c.post("/youtube/media/welcome_home", json={})
check("POST rejects an empty choice", r.status_code == 400, r.text)
r = c.post("/youtube/media/welcome_home", json={"video_id": "rFZHOHl-L8A", "title": "Via HTTP"})
check("POST sets a choice", r.status_code == 200 and r.json()["video_id"] == "rFZHOHl-L8A", r.text)
r = c.get("/youtube/media/welcome_home")
check("GET one choice", r.status_code == 200 and r.json()["choice"]["video_id"] == "rFZHOHl-L8A", r.text)
r = c.get("/youtube/media")
check("GET all choices", r.status_code == 200 and set(r.json()) == {"welcome_home", "morning_greeting"}, r.json())
r = c.delete("/youtube/media/welcome_home")
check("DELETE clears a choice", r.status_code == 200, r.text)
r = c.get("/youtube/media/welcome_home")
check("...and it's gone", r.json()["choice"] is None, r.text)

r = c.get("/youtube/resolve", params={"url": "https://example.com/not-youtube"})
check("resolve rejects a non-YouTube link", r.status_code == 400, r.text)
r = c.get("/youtube/playlist/x")   # too short to be a real id
check("playlist route rejects a bad id", r.status_code == 400, r.text)

LIVE = os.environ.get("YTBROWSE_SKIP_LIVE") != "1"
if LIVE:
    scenario("live network: search, playlist listing, resolve (skip with YTBROWSE_SKIP_LIVE=1)")
    try:
        r = c.get("/youtube/search", params={"q": "lofi hip hop", "n": 3})
        vids = r.json().get("results", [])
        check("video search returns results", r.status_code == 200 and len(vids) > 0, r.text[:300])
        r = c.get("/youtube/search", params={"q": "lofi hip hop", "kind": "playlist", "n": 3})
        pls = r.json().get("results", [])
        check("playlist search returns results", r.status_code == 200 and len(pls) > 0, r.text[:300])
        if pls:
            r = c.get(f"/youtube/playlist/{pls[0]['id']}", params={"n": 3})
            check("playlist item listing", r.status_code == 200 and len(r.json().get("items", [])) > 0, r.text[:300])
        if vids:
            r = c.get("/youtube/resolve", params={"url": f"https://youtu.be/{vids[0]['id']}"})
            check("resolve a pasted video link (oEmbed)", r.status_code == 200 and r.json().get("kind") == "video", r.text[:300])
        if pls:
            r = c.get("/youtube/resolve", params={"url": f"https://www.youtube.com/playlist?list={pls[0]['id']}"})
            check("resolve a pasted playlist link (yt-dlp)", r.status_code == 200 and r.json().get("kind") == "playlist", r.text[:300])
    except Exception as e:
        check("live network checks", False, f"{type(e).__name__}: {e}")
else:
    print("\n(live network checks skipped: YTBROWSE_SKIP_LIVE=1)")

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
