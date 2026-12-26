"""Tests for faces.py: settings + people-store validation and the matching math (no network, no real photos --
synthetic embeddings), then the HTTP routes end to end, and finally a real-detection check against one ordinary
photo of a face fetched once from OpenCV's own long-standing test data (opencv_extra, cached outside the repo
under ~/karu/data/, never committed -- skip with FACES_SKIP_LIVE=1 if there's no network here).

    cd ~/karu/taskd && ~/karu/venv/bin/python test_faces.py
"""
import os, sys, json, tempfile, shutil
import config
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
import faces

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

TMP = tempfile.mkdtemp(prefix="faces-test-")
faces.DATA_DIR = TMP
faces.PEOPLE_FILE = os.path.join(TMP, "people.json")
faces.SETTINGS_FILE = os.path.join(TMP, "settings.json")

# ---------------- settings (no network, no models needed) ----------------
scenario("settings: defaults, validation, persistence")
s = faces.get_settings()
check("off by default", s["enabled"] is False, s)
check("default threshold", abs(s["threshold"] - faces.DEFAULT_THRESHOLD) < 1e-9, s)
check("unknown_seen starts at 0", s["unknown_seen"] == 0, s)

s = faces.set_settings(enabled=True)
check("enable persists", faces.get_settings()["enabled"] is True, s)
s = faces.set_settings(threshold=0.5)
check("threshold persists", abs(faces.get_settings()["threshold"] - 0.5) < 1e-9, s)
for bad in (1.5, -0.1, 0, 1):
    try:
        faces.set_settings(threshold=bad); check(f"threshold {bad} rejected", False)
    except faces.FaceError:
        check(f"threshold {bad} rejected", True)
try:
    faces.set_settings(enabled="yes"); check("non-bool enabled rejected", False)
except faces.FaceError:
    check("non-bool enabled rejected", True)
faces.set_settings(enabled=False)

# ---------------- people store + cosine-similarity matching (synthetic embeddings: no OpenCV needed) ----------------
scenario("people store: enroll (direct), delete, and the threshold math")
faces._save_people({})
check("nobody enrolled yet", faces.people() == [])

rng = np.random.default_rng(0)
alex_base = rng.normal(size=128)
robin_base = rng.normal(size=128)
def _close(v, spread=0.05):
    return (v + rng.normal(size=128) * spread).tolist()
faces._save_people({"Alex": {"embeddings": [_close(alex_base) for _ in range(5)]},
                    "Robin": {"embeddings": [_close(robin_base) for _ in range(5)]}})
check("people() lists names and counts, never the numbers", faces.people() == [{"name": "Alex", "count": 5}, {"name": "Robin", "count": 5}])

faces.set_settings(threshold=0.3)
import unittest.mock as mock
faces._streak.update(name=None, count=0, t=0.0)   # a clean slate for the confirmation streak tests below
# a vector scoring between the threshold (0.3) and HIGH_CONFIDENCE (0.65) -- a real match, but needs a second
# frame to confirm; a random unrelated one should come back "unknown"
mid_conf_vec = (alex_base + np.random.default_rng(42).normal(size=128) * 1.5)
DUMMY_IMG = np.zeros((500, 500, 3), dtype=np.uint8)   # 500px: >= UPSCALE_BELOW, so _maybe_upscale leaves it alone
DUMMY_FACE = np.array([10.0, 10.0, 100.0, 140.0] + [0.0] * 10 + [0.9])   # box x,y,w,h ... score (index 14)
with mock.patch.object(faces, "_decode", lambda b: DUMMY_IMG), mock.patch.object(faces, "_detect", lambda img: [DUMMY_FACE]):
    with mock.patch.object(faces, "_embed", lambda img, f: mid_conf_vec):
        r = faces.identify(b"x")
        check("a mid-confidence embedding matches Alex", r["name"] == "Alex" and r["face_found"] is True and 0.3 <= r["score"] < faces.HIGH_CONFIDENCE, r)
        check("...but not confirmed on the first sighting (below HIGH_CONFIDENCE)", r["confirmed"] is False, r)
        r1b = faces.identify(b"x")
        check("a second matching frame confirms Alex", r1b["confirmed"] is True, r1b)
        r1c = faces.identify(b"x")
        check("confirming resets the streak: a third frame needs two more, not confirmed yet", r1c["confirmed"] is False, r1c)
    with mock.patch.object(faces, "_embed", lambda img, f: np.asarray(rng.normal(size=128) * 10)):
        r2 = faces.identify(b"x")
        check("an unrelated embedding comes back unknown", r2["name"] == "unknown" and r2["face_found"] is True and r2["confirmed"] is False, r2)
    check("unknown_seen counted that", faces.get_settings()["unknown_seen"] == 1, faces.get_settings())
    faces._streak.update(name=None, count=0, t=0.0)
    with mock.patch.object(faces, "_embed", lambda img, f: np.asarray(_close(alex_base, 0.001))):
        rh = faces.identify(b"x")
        check("a very high-confidence single match (>= HIGH_CONFIDENCE) confirms on the first frame", rh["confirmed"] is True and rh["score"] >= faces.HIGH_CONFIDENCE, rh)
with mock.patch.object(faces, "_decode", lambda b: DUMMY_IMG), mock.patch.object(faces, "_detect", lambda img: []):
    r3 = faces.identify(b"x")
    check("no face at all -> name is None, face_found False, never confirmed", r3 == {"name": None, "score": None, "face_found": False, "confirmed": False}, r3)
faces._streak.update(name=None, count=0, t=0.0)

faces.delete_person("Alex")
check("delete removes exactly that person", {p["name"] for p in faces.people()} == {"Robin"}, faces.people())
try:
    faces.delete_person("Alex"); check("deleting again raises FaceError", False)
except faces.FaceError:
    check("deleting again raises FaceError", True)
check("delete is case-insensitive", faces.delete_person("robin") is None and faces.people() == [])

# ---------------- enroll(): a photo with 0 or 2+ faces is skipped, not an error ----------------
scenario("enroll(): per-photo skip reporting (mocked detection, no real images)")
faces._save_people({})
with mock.patch.object(faces, "_decode", lambda b: b), mock.patch.object(faces, "_maybe_upscale", lambda img: (img, 1.0)), \
     mock.patch.object(faces, "_embed", lambda img, f: np.ones(128)):
    with mock.patch.object(faces, "_detect", side_effect=lambda img: {"one": [object()], "zero": [], "two": [object(), object()]}[img.decode()]):
        r = faces.enroll("Test Person", [b"one", b"zero", b"two", b"one"])
check("2 of 4 photos added, 2 skipped with reasons", r["added"] == 2 and len(r["skipped"]) == 2, r)
check("skip reasons are readable", {s["reason"] for s in r["skipped"]} == {"no face found", "2 faces found (need exactly one)"}, r["skipped"])
check("warning below MIN_PHOTOS_WARN", r["total"] == 2 and r["warning"] and "recommended" in r["warning"], r)
try:
    faces.enroll("", [b"one"]); check("an empty name is rejected", False)
except faces.FaceError:
    check("an empty name is rejected", True)
faces._save_people({})

# ---------------- HTTP routes ----------------
scenario("HTTP routes")
app = FastAPI(); app.include_router(faces.router)
client = TestClient(app)

r = client.get("/faces/settings")
check("GET /faces/settings", r.status_code == 200 and r.json()["enabled"] is False, r.json())
r = client.post("/faces/settings", json={"enabled": True, "threshold": 0.4})
check("POST /faces/settings", r.status_code == 200 and r.json()["enabled"] is True and abs(r.json()["threshold"] - 0.4) < 1e-9, r.json())
r = client.post("/faces/settings", json={"threshold": 5})
check("POST /faces/settings rejects an out-of-range threshold", r.status_code == 400, r.text)

r = client.get("/faces/people")
check("GET /faces/people: empty", r.status_code == 200 and r.json() == {"people": []}, r.json())
r = client.post("/faces/enroll", json={"name": "Nobody", "images": []})
check("POST /faces/enroll rejects an empty image list", r.status_code == 400, r.text)
r = client.delete("/faces/people/NoSuchPerson")
check("DELETE /faces/people/<unknown> -> 404", r.status_code == 404, r.text)

r = client.post("/faces/identify", content=b"not a real image", headers={"Content-Type": "image/jpeg"})
check("POST /faces/identify with garbage bytes -> 400, readable error", r.status_code == 400 and "image" in r.json()["detail"].lower(), r.text)

faces._calls.clear()
for i in range(faces.IDENTIFY_MAX_PER_MINUTE):
    faces._calls.append(__import__("time").time())
r = client.post("/faces/identify", content=b"x")
check("identify is rate-limited past IDENTIFY_MAX_PER_MINUTE", r.status_code == 429, r.text)
faces._calls.clear()

# ---------------- debug_frames: saves the last DEBUG_MAX frames, clears them when turned off ----------------
scenario("debug_frames setting")
faces.set_settings(debug_frames=True)
check("debug_frames persists", faces.get_settings()["debug_frames"] is True)
with mock.patch.object(faces, "_decode", lambda b: DUMMY_IMG), mock.patch.object(faces, "_detect", lambda img: []):
    for i in range(faces.DEBUG_MAX + 3):
        faces.identify(f"frame{i}".encode())
saved = os.listdir(faces.DEBUG_DIR)
check(f"only the last {faces.DEBUG_MAX} frames are kept (oldest overwritten)", len(saved) == faces.DEBUG_MAX, saved)
faces.set_settings(debug_frames=False)
check("turning it off clears the folder", os.listdir(faces.DEBUG_DIR) == [])
with mock.patch.object(faces, "_decode", lambda b: DUMMY_IMG), mock.patch.object(faces, "_detect", lambda img: []):
    faces.identify(b"frameX")
check("nothing saved while debug_frames is off", os.listdir(faces.DEBUG_DIR) == [])

# ---------------- _maybe_upscale: only touches genuinely small frames ----------------
scenario("_maybe_upscale")
big = np.zeros((600, 800, 3), dtype=np.uint8)
out, scale = faces._maybe_upscale(big)
check("a frame already >= UPSCALE_BELOW is left alone", scale == 1.0 and out.shape == big.shape, (scale, out.shape))
small = np.zeros((100, 150, 3), dtype=np.uint8)
out2, scale2 = faces._maybe_upscale(small)
check("a small frame is upscaled so its shorter side reaches UPSCALE_BELOW (capped at UPSCALE_MAX)",
      scale2 == min(faces.UPSCALE_MAX, faces.UPSCALE_BELOW / 100) and out2.shape[0] == round(100 * scale2), (scale2, out2.shape))
tiny = np.zeros((10, 10, 3), dtype=np.uint8)
out3, scale3 = faces._maybe_upscale(tiny)
check("upscaling is capped at UPSCALE_MAX even for a very small frame", scale3 == faces.UPSCALE_MAX, scale3)

# ---------------- real detection: one ordinary photo, fetched once and cached outside the repo ----------------
LIVE = os.environ.get("FACES_SKIP_LIVE") != "1"
CACHE = config.data(".test_cache/lena.png")   # under data/, already gitignored wholesale
if LIVE and faces.models_present():
    scenario("real OpenCV detection on one ordinary test photo (not fetched if FACES_SKIP_LIVE=1)")
    try:
        if not os.path.exists(CACHE):
            import httpx
            os.makedirs(os.path.dirname(CACHE), exist_ok=True)
            r = httpx.get("https://raw.githubusercontent.com/opencv/opencv_extra/master/testdata/cv/shared/lena.png", timeout=20)
            r.raise_for_status()
            open(CACHE, "wb").write(r.content)
        photo = open(CACHE, "rb").read()
        n = faces.faces_in(photo)
        check("exactly one face found in a real photo", n == 1, n)
        rep = faces.enroll("Lena", [photo] * 5)
        check("enrolled from 5 copies of the same real photo", rep["added"] == 5 and rep["total"] == 5, rep)
        faces.set_settings(threshold=0.3)
        ident = faces.identify(photo)
        check("identifies the same photo back as Lena, with a high score", ident["name"] == "Lena" and ident["score"] > 0.9, ident)
        faces.delete_person("Lena")

        import cv2
        full = cv2.imread(CACHE)
        small = cv2.resize(full, (80, 80), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", small)
        n_small = faces.faces_in(buf.tobytes())
        check("a small (80x80) real face is still found at DETECT_SCORE with upscaling", n_small == 1, n_small)

        scenario("DETECT_SCORE=0.6 + upscaling: false-detection check on non-face synthetic patterns")
        rng2 = np.random.default_rng(1)
        patterns = {
            "solid gray": np.full((480, 640, 3), 128, dtype=np.uint8),
            "random noise": rng2.integers(0, 256, (480, 640, 3), dtype=np.uint8),
            "horizontal stripes": np.tile(np.array([0, 255] * 320, dtype=np.uint8).reshape(1, 640, 1), (480, 1, 3)),
            "checkerboard": (np.indices((480, 640)).sum(axis=0) % 2 * 255).astype(np.uint8)[:, :, None].repeat(3, axis=2),
            "gradient": np.tile(np.linspace(0, 255, 640, dtype=np.uint8), (480, 1))[:, :, None].repeat(3, axis=2),
        }
        for pname, img in patterns.items():
            ok, buf = cv2.imencode(".jpg", img)
            n = faces.faces_in(buf.tobytes())
            check(f"no false detection on {pname}", n == 0, n)
    except Exception as e:
        check("real-photo detection block ran without an unexpected error", False, f"{type(e).__name__}: {e}")
else:
    print("\n(real-detection check skipped: FACES_SKIP_LIVE=1 or models not installed)")

shutil.rmtree(TMP, ignore_errors=True)
print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
