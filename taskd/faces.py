"""Local face recognition: OpenCV FaceDetectorYN (YuNet, detection) + FaceRecognizerSF (SFace, embeddings),
ONNX models from the opencv_zoo project, in taskd/models/ (gitignored; see automations/README.md for the exact
files, versions and sizes, and how to get them).

Privacy, by construction:
  - Everything runs locally; nothing here makes a network call.
  - A camera frame is decoded, turned into a 128-number embedding, and discarded -- it is never written to disk,
    UNLESS the debug_frames setting is on (off by default): then the last DEBUG_MAX frames are kept in
    data/faces/debug/ for troubleshooting, and clearing that setting deletes them immediately. No HTTP route
    ever serves that folder.
  - Only data/faces/people.json (embeddings + names) and data/faces/settings.json are persisted, both gitignored.
  - Enrollment photos stay wherever you put them (data/faces/enroll/<Name>/, or wherever you pick them from in
    the browser): enroll() reads each photo once, in memory, to compute its embedding, and never saves the photo.
  - Opt-in only: identify() only ever returns a name for someone enrolled here; everyone else is "unknown", and
    an unknown face is never stored or logged beyond the running `unknown_seen` counter in settings.json.
  - Diagnostics (identify()'s one log line per call) never include the image, the embedding or the auth token --
    only sizes, scores, the threshold and the decision.

Token-authenticated like the other routers (see api.py). The dashboard capture loop (dash.html) and the
enrollment/test pages (faces.js) are the only things that call this over HTTP; automations never see an image,
only a name and a score, through the "face" dashboard event -- see inbox.py and automations/engine.py.
"""
import json, logging, os, re, threading, time
import config
import numpy as np
import cv2
from fastapi import APIRouter, HTTPException, Request

# A dedicated, always-flushing logger (taskd-api's service has no PYTHONUNBUFFERED, so a bare print() here could
# sit in a buffer instead of reaching the journal promptly) -- never logs an image, embedding or photo, only the
# identify() decision (how many faces, who it's closest to, the score, the threshold, confirmation, latency).
log = logging.getLogger("faces")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("faces: %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models")
DETECT_MODEL = os.path.join(MODEL_DIR, "face_detection_yunet_2023mar.onnx")
RECOG_MODEL = os.path.join(MODEL_DIR, "face_recognition_sface_2021dec.onnx")

DATA_DIR = config.data("faces")
PEOPLE_FILE = os.path.join(DATA_DIR, "people.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
ENROLL_DIR = os.path.join(DATA_DIR, "enroll")   # folder import: data/faces/enroll/<Name>/*.jpg (yours to put there)
DEBUG_DIR = os.path.join(DATA_DIR, "debug")     # debug_frames setting: the last DEBUG_MAX received frames, for
                                                 # you to look at -- never served over HTTP (no route reads this).

DEFAULT_THRESHOLD = 0.42     # cosine similarity to call it a match; conservative on purpose (prefer "unknown"
                             # over a wrong name) -- SFace's own docs suggest ~0.36 at a low false-accept rate
HIGH_CONFIDENCE = 0.65       # a single frame this close counts as a recognition without needing a second one
# YuNet's own "is this a face" confidence (not the identity/match threshold above). 0.85 (the opencv_zoo demo
# default) misses small/distant/angled faces -- measured: an 80x80 crop of a real face wasn't found at 0.85
# without upscaling, but was at 0.6 (score 0.76) even at native size. Lowered after checking it doesn't trigger
# on non-face patterns (solid colour, noise, stripes, checkerboard, gradient: zero false detections down to
# 0.5) -- see automations/README.md (Faces) for the fuller writeup. The separate, stricter cosine match
# threshold above is what actually decides identity either way, so a spurious detection just scores "unknown".
DETECT_SCORE = 0.6
UPSCALE_BELOW = 480          # if the shorter side of the frame is under this many pixels, upscale before detecting
UPSCALE_MAX = 2.5            # never upscale by more than this factor
MIN_PHOTOS_WARN = 5
MAX_IMAGE_BYTES = 6 * 1024 * 1024
IDENTIFY_MAX_PER_MINUTE = 40   # generous: several frames per motion event, several motions a minute
DEBUG_MAX = 10

NAME_RE = re.compile(r".{1,60}", re.DOTALL)

router = APIRouter()


class FaceError(Exception):
    """A readable, safe-to-show message; never a raw exception or traceback."""


# ---------------- the two models (loaded once, lazily) ----------------
_lock = threading.Lock()
_eng = {}

def models_present():
    return os.path.exists(DETECT_MODEL) and os.path.exists(RECOG_MODEL)

def _engine():
    with _lock:
        if not _eng:
            if not models_present():
                raise FaceError("Face models are missing from taskd/models/ -- see automations/README.md (Faces).")
            _eng["detect"] = cv2.FaceDetectorYN.create(DETECT_MODEL, "", (320, 320), score_threshold=DETECT_SCORE)
            _eng["recog"] = cv2.FaceRecognizerSF.create(RECOG_MODEL, "")
        return _eng["detect"], _eng["recog"]


# ---------------- settings (data/faces/settings.json) ----------------
_data_lock = threading.Lock()

def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)

def get_settings():
    _ensure_dir()
    try:
        with open(SETTINGS_FILE) as f: s = json.load(f)
    except (OSError, ValueError): s = {}
    if not isinstance(s, dict): s = {}
    return {"enabled": bool(s.get("enabled", False)), "threshold": float(s.get("threshold", DEFAULT_THRESHOLD)),
            "unknown_seen": int(s.get("unknown_seen", 0)), "debug_frames": bool(s.get("debug_frames", False)),
            "models_present": models_present()}

def _save_settings(s):
    _ensure_dir()
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f: json.dump(s, f)
    os.replace(tmp, SETTINGS_FILE)

def _clear_debug_dir():
    if not os.path.isdir(DEBUG_DIR): return
    for f in os.listdir(DEBUG_DIR):
        try: os.remove(os.path.join(DEBUG_DIR, f))
        except OSError: pass

_debug_seq_lock = threading.Lock()
_debug_seq = [0]

def _save_debug_frame(image_bytes):
    """debug_frames setting: keep only the DEBUG_MAX most recent received frames, for you to look at directly
    (never served over HTTP -- no route reads this folder). Best-effort: a failure here never breaks identify().
    A monotonic sequence number, not a timestamp, names each file -- two frames arriving within the same
    millisecond (a fast retry burst) must not silently overwrite each other before DEBUG_MAX is even reached."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        with _debug_seq_lock:
            _debug_seq[0] += 1
            n = _debug_seq[0]
        with open(os.path.join(DEBUG_DIR, f"{n:012d}.jpg"), "wb") as f: f.write(image_bytes)
        files = sorted(os.listdir(DEBUG_DIR))
        for old in files[:-DEBUG_MAX]:
            try: os.remove(os.path.join(DEBUG_DIR, old))
            except OSError: pass
    except OSError:
        pass

def set_settings(enabled=None, threshold=None, debug_frames=None):
    with _data_lock:
        s = get_settings()
        if enabled is not None:
            if not isinstance(enabled, bool): raise FaceError("enabled must be true or false")
            s["enabled"] = enabled
        if threshold is not None:
            try: t = float(threshold)
            except (TypeError, ValueError): raise FaceError("threshold must be a number")
            if not 0.0 < t < 1.0: raise FaceError("threshold must be between 0 and 1")
            s["threshold"] = t
        if debug_frames is not None:
            if not isinstance(debug_frames, bool): raise FaceError("debug_frames must be true or false")
            s["debug_frames"] = debug_frames
        s.pop("models_present", None)
        _save_settings(s)
        if not s.get("debug_frames"): _clear_debug_dir()
        return get_settings()

def _count_unknown():
    with _data_lock:
        s = get_settings(); s.pop("models_present", None)
        s["unknown_seen"] = s.get("unknown_seen", 0) + 1
        _save_settings(s)


# ---------------- people (data/faces/people.json: {name: {embeddings: [[...], ...]}}) ----------------
def _load_people():
    _ensure_dir()
    try:
        with open(PEOPLE_FILE) as f: d = json.load(f)
    except (OSError, ValueError): d = {}
    return d if isinstance(d, dict) else {}

def _save_people(d):
    _ensure_dir()
    tmp = PEOPLE_FILE + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f)
    os.replace(tmp, PEOPLE_FILE)

def people():
    """[{"name": ..., "count": n}] -- names and embedding counts only, never the numbers themselves."""
    return [{"name": n, "count": len(v.get("embeddings") or [])} for n, v in sorted(_load_people().items())]

def delete_person(name):
    name = (name or "").strip()
    with _data_lock:
        d = _load_people()
        key = name if name in d else next((k for k in d if k.lower() == name.lower()), None)
        if key is None: raise FaceError(f"No one enrolled as {name!r}.")
        del d[key]
        _save_people(d)


# ---------------- detection + embeddings ----------------
def _decode(image_bytes):
    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise FaceError("That doesn't look like a usable image.")
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None: raise FaceError("Couldn't read that as an image.")
    return img

def _maybe_upscale(img):
    """Small/distant faces can go undetected at native resolution (measured: an 80x80 crop of a real face
    wasn't found until either the detect-score threshold was lowered or the frame was upscaled -- see
    DETECT_SCORE above). If the frame's shorter side is under UPSCALE_BELOW, scale the whole image up (capped
    at UPSCALE_MAX) before detecting. -> (the image to actually use, the scale factor applied -- 1.0 if none)."""
    h, w = img.shape[:2]
    m = min(h, w)
    if m == 0 or m >= UPSCALE_BELOW:
        return img, 1.0
    scale = min(UPSCALE_MAX, UPSCALE_BELOW / m)
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC), round(scale, 2)

def _detect(img):
    """-> the detected faces, each a 15-number row (box, 5 landmarks, score); highest score first; coordinates
    are in img's own space (pass the (possibly upscaled) image from _maybe_upscale if you used it)."""
    detector, _ = _engine()
    h, w = img.shape[:2]
    detector.setInputSize((w, h))
    _, faces = detector.detect(img)
    if faces is None or len(faces) == 0: return []
    return sorted(faces, key=lambda f: -f[14])

def _embed(img, face):
    _, recog = _engine()
    aligned = recog.alignCrop(img, face)
    feat = recog.feature(aligned)
    return np.asarray(feat, dtype=np.float64).flatten()

def _cosine(a, b):
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0 or nb == 0: return 0.0
    return float(np.dot(a, b) / (na * nb))

def faces_in(image_bytes):
    """How many faces a single photo contains (used by enroll's per-photo report)."""
    img, _ = _maybe_upscale(_decode(image_bytes))
    return len(_detect(img))


# ---------------- enroll ----------------
def enroll(name, images):
    """images: a list of JPEG/PNG bytes (one photo each). Returns a report; never raises for a bad photo, only
    for a bad name -- a photo with zero or several faces is skipped and named in the report, not an error."""
    name = (name or "").strip()
    if not name or not NAME_RE.fullmatch(name): raise FaceError("Give the person a name (1-60 characters).")
    added, skipped = [], []
    for i, raw in enumerate(images):
        try:
            img, _ = _maybe_upscale(_decode(raw))
            faces = _detect(img)
        except FaceError as e:
            skipped.append({"index": i, "reason": str(e)}); continue
        if not faces:
            skipped.append({"index": i, "reason": "no face found"}); continue
        if len(faces) > 1:
            skipped.append({"index": i, "reason": f"{len(faces)} faces found (need exactly one)"}); continue
        added.append(_embed(img, faces[0]).tolist())
    if added:
        with _data_lock:
            d = _load_people()
            cur = d.setdefault(name, {"embeddings": []})
            cur["embeddings"].extend(added)
            _save_people(d)
    total = len(_load_people().get(name, {}).get("embeddings", []))
    warn = None
    if total and total < MIN_PHOTOS_WARN:
        warn = f"only {total} usable photo{'s' if total != 1 else ''} saved for {name} -- {MIN_PHOTOS_WARN} or more is recommended"
    return {"name": name, "added": len(added), "skipped": skipped, "total": total, "warning": warn}


def enroll_folder(name, folder):
    """`cli faces enroll <Name>`: every .jpg/.jpeg/.png in `folder`, in name order."""
    files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg", ".png")))
    if not files: raise FaceError(f"No .jpg/.jpeg/.png photos in {folder}")
    images, names = [], []
    for f in files:
        with open(os.path.join(folder, f), "rb") as fh: images.append(fh.read())
        names.append(f)
    report = enroll(name, images)
    by_index = {s["index"]: s["reason"] for s in report["skipped"]}
    report["per_file"] = [{"file": names[i], "reason": by_index.get(i, "ok")} for i in range(len(names))]
    return report


# ---------------- two-frame confirmation (server-side: one dashboard, so one streak is enough to track) ----------------
# Was client-only logic in dash.html; moved here so it can be logged (and tested) in one place instead of being
# invisible JS state -- same rule as before: two identify() hits for the same name, or one scoring >= HIGH_CONFIDENCE.
STREAK_MAX_GAP_S = 120
_streak_lock = threading.Lock()
_streak = {"name": None, "count": 0, "t": 0.0}

def _confirm(name, score):
    """name=None means "no usable match this call" (no face, nobody enrolled, or below threshold) and always
    resets the streak. -> (confirmed: bool, frames: the streak length this call makes it, 0 if name is None)."""
    with _streak_lock:
        now = time.time()
        if name is None:
            _streak.update(name=None, count=0, t=0.0)
            return False, 0
        fresh = _streak["name"] == name and now - _streak["t"] < STREAK_MAX_GAP_S
        count = (_streak["count"] + 1) if fresh else 1
        confirmed = count >= 2 or (score is not None and score >= HIGH_CONFIDENCE)
        _streak.update(name=None if confirmed else name, count=0 if confirmed else count, t=0.0 if confirmed else now)
        return confirmed, count


# ---------------- identify ----------------
def identify(image_bytes):
    """{"name": None|"unknown"|<enrolled name>, "score": float|None, "face_found": bool, "confirmed": bool}.
    name is None only when no face was detected at all. score is the best cosine similarity found, even when
    it is below the threshold (so the "test" page can show how close a guess was). confirmed is only ever True
    for a real name (see _confirm above) -- the dashboard only tells the automations about a confirmed one.

    Logs one INFO line per call: the received image's size, whether a face was detected (and its own detection
    score and size in pixels), the closest enrolled match and its cosine score, the threshold, and the final
    decision -- never the image, the embedding or the token. If settings.debug_frames is on, also saves this
    frame to data/faces/debug/ (the last DEBUG_MAX, oldest overwritten first; never served over HTTP)."""
    t0 = time.monotonic()
    settings = get_settings()
    if settings["debug_frames"]:
        _save_debug_frame(image_bytes)
    raw = _decode(image_bytes)
    orig_h, orig_w = raw.shape[:2]
    img, upscale = _maybe_upscale(raw)
    faces = _detect(img)
    n_faces = len(faces)
    threshold = settings["threshold"]
    ms = lambda: round((time.monotonic() - t0) * 1000, 1)
    if not faces:
        _confirm(None, None)
        log.info(f"identify: image={orig_w}x{orig_h} upscale={upscale:g} faces_in_frame=0 face_found=False "
                 f"decision=no_face latency_ms={ms()}")
        return {"name": None, "score": None, "face_found": False, "confirmed": False}
    top = faces[0]
    det_score, face_w, face_h = float(top[14]), float(top[2]), float(top[3])
    emb = _embed(img, top)
    best_name, best_score = None, None
    for name, v in _load_people().items():
        embs = v.get("embeddings") or []
        if not embs: continue
        mean = np.mean(np.array(embs, dtype=np.float64), axis=0)
        score = _cosine(emb, mean)
        if best_score is None or score > best_score:
            best_name, best_score = name, score
    score_txt = f"{best_score:.4f}" if best_score is not None else "none"
    base = (f"identify: image={orig_w}x{orig_h} upscale={upscale:g} faces_in_frame={n_faces} face_found=True "
            f"det_score={det_score:.3f} face_px={face_w:.0f}x{face_h:.0f} best_name={best_name!r} "
            f"best_score={score_txt} threshold={threshold:g}")
    if best_name is None or best_score < threshold:
        if best_name is not None: _count_unknown()
        _confirm(None, None)
        log.info(f"{base} decision=unknown latency_ms={ms()}")
        return {"name": "unknown", "score": round(best_score, 4) if best_name is not None else None, "face_found": True, "confirmed": False}
    confirmed, frames = _confirm(best_name, best_score)
    decision = f"confirmed_after_{frames}_frame" + ("s" if frames != 1 else "") if confirmed else f"not_confirmed_only_{frames}_match" + ("es" if frames != 1 else "")
    log.info(f"{base} decision={decision} latency_ms={ms()}")
    return {"name": best_name, "score": round(best_score, 4), "face_found": True, "confirmed": confirmed}


# ---------------- Immich import (CLI only -- no HTTP route) ----------------
IMMICH_BASE = config.service("immich")   # same host, loopback -- see music.py's ND for why not the LAN IP
IMMICH_KEY_FILE = config.data("immich_key")

def _immich_key():
    try:
        with open(IMMICH_KEY_FILE) as f: return f.read().strip()
    except OSError:
        raise FaceError(f"No Immich API key at {IMMICH_KEY_FILE} -- see automations/README.md (Faces) for how to create one.")

def import_immich(person_name, limit=20):
    """Find `person_name` in Immich's People, download up to `limit` of their photos, enroll, keep none of them.
    Checked against Immich 3.3's own OpenAPI spec (GET /people, GET /people/{id}/statistics, POST /search/metadata
    with personIds, GET /assets/{id}/thumbnail?size=preview) -- personIds is marked deprecated there but still
    works; if a future Immich removes it, this will need its own small update."""
    import httpx
    key = _immich_key()
    h = {"x-api-key": key}
    with httpx.Client(base_url=IMMICH_BASE + "/api", headers=h, timeout=30) as c:
        r = c.get("/people", params={"name": person_name.strip()}); r.raise_for_status()
        match = next((p for p in r.json().get("people", []) if (p.get("name") or "").strip().lower() == person_name.strip().lower()), None)
        if not match: raise FaceError(f"No one named {person_name!r} in Immich's People.")
        pid = match["id"]
        r = c.get(f"/people/{pid}/statistics")
        total = r.json().get("assets") if r.is_success else None
        r = c.post("/search/metadata", json={"personIds": [pid], "size": limit})
        r.raise_for_status()
        items = (r.json().get("assets") or {}).get("items") or []
        images = []
        for it in items[:limit]:
            aid = it.get("id")
            if not aid: continue
            try:
                ar = c.get(f"/assets/{aid}/thumbnail", params={"size": "preview"})
                if ar.status_code == 200: images.append(ar.content)
            except httpx.HTTPError:
                continue
    if not images: raise FaceError(f"Immich has no usable photos of {person_name!r} (found {total if total is not None else '?'} asset(s) total).")
    report = enroll(person_name.strip(), images)
    report["immich_total_assets"] = total
    return report


# ---------------- rate limiting for /faces/identify ----------------
_calls, _rl = [], threading.Lock()

def _throttle():
    now = time.time()
    with _rl:
        _calls[:] = [t for t in _calls if now - t < 60]
        if len(_calls) >= IDENTIFY_MAX_PER_MINUTE:
            raise FaceError("Too many face checks in the last minute; try again shortly.")
        _calls.append(now)


# ---------------- routes ----------------
@router.post("/faces/identify")
async def faces_identify(request: Request):
    try:
        _throttle()
        return identify(await request.body())
    except FaceError as e:
        log.info(f"identify: rejected before scoring: {e}")
        raise HTTPException(429 if "Too many" in str(e) else 400, str(e))

@router.post("/faces/enroll")
def faces_enroll(body: dict):
    import base64
    name = body.get("name")
    raw = body.get("images")
    if not isinstance(raw, list) or not raw: raise HTTPException(400, "images must be a non-empty list of base64 photos")
    try:
        images = [base64.b64decode(s.split(",", 1)[-1]) for s in raw]
    except Exception:
        raise HTTPException(400, "images must be base64-encoded (a data: URL or plain base64)")
    try:
        return enroll(name, images)
    except FaceError as e:
        raise HTTPException(400, str(e))

@router.get("/faces/people")
def faces_people():
    return {"people": people()}

@router.delete("/faces/people/{name}")
def faces_delete(name: str):
    try:
        delete_person(name)
    except FaceError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}

@router.get("/faces/settings")
def faces_settings_get():
    return get_settings()

@router.post("/faces/settings")
def faces_settings_set(body: dict):
    try:
        return set_settings(enabled=body.get("enabled"), threshold=body.get("threshold"), debug_frames=body.get("debug_frames"))
    except FaceError as e:
        raise HTTPException(400, str(e))
