"""Tests for hub.py's drive routes (/phone/files*) against the real Filebrowser (127.0.0.1:8090), like test_music.py's
live approach. Works in fresh folders in ~/drive (in /Alex and /Robin) and moves them to ~/archive afterwards (nothing is
deleted). Its own tokens and share levels in a temp folder: data/token, users.json and drive_shares.json aren't touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_files.py
"""
import os, shutil, tempfile, time
from fastapi import FastAPI
from fastapi.testclient import TestClient
import hub, users, drive

tmp = tempfile.mkdtemp(prefix="karu-files-test-")
users.TOKEN_FILE, users.FILE, drive.FILE = tmp + "/token", tmp + "/users.json", tmp + "/drive_shares.json"
open(users.TOKEN_FILE, "w").write("OWNERT")
app = FastAPI()
app.include_router(hub.files_router)
c = TestClient(app, headers={"X-Token": "OWNERT"})
IT = users.users_new_token("partner", {"id": "owner"})["token"]
robin = TestClient(app, headers={"X-Token": IT})

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))

import phone
VOICE = {"find my passport scan": "passport", "Karu, find the file called contract": "contract",
         "look for invoice 2025 in my drive": "invoice 2025", "find my insurance documents": "insurance",
         "open the lease pdf": "lease", "find the scan": "scan", "find my files": "", "open my drive": ""}
for said, q in VOICE.items():
    act = (phone.answer(said) or (None, None))[1] or {}
    check(f"voice: {said!r}", act.get("tab") == "files" and act.get("q", "") == q, act)
for said in ("find my phone", "open google drive", "find my keys", "search for jazz", "show me photos of the beach"):
    act = (phone.answer(said) or (None, None))[1] or {}
    check(f"voice: {said!r} isn't the drive", act.get("tab") != "files", act)

stamp = time.strftime('%Y%m%d-%H%M%S')
top = f"/Alex/karu-test-{stamp}"
check("no token: 401", TestClient(app).get("/phone/files").status_code == 401)
try:
    r = c.post("/phone/files/folder", json={"path": top})
    check("make a folder", r.status_code == 200 and r.json()["path"] == top, r.text)
    check("same folder again is refused", c.post("/phone/files/folder", json={"path": top}).status_code == 409)

    data = os.urandom(3 * 1024 * 1024)   # bigger than one chunk, streamed both ways
    r = c.post("/phone/files/upload", params={"path": top, "name": "Passport scan ö.pdf"}, content=data)
    check("upload", r.status_code == 200 and r.json()["path"] == top + "/Passport scan ö.pdf", r.text)
    r = c.post("/phone/files/upload", params={"path": top, "name": "Passport scan ö.pdf"}, content=b"second")
    check("same name gets (2), never overwrites", r.status_code == 200 and r.json()["name"] == "Passport scan ö (2).pdf", r.text)
    r = c.post("/phone/files/upload", params={"path": top, "name": "../../evil.txt"}, content=b"x")
    check("name can't climb out", r.status_code == 200 and r.json()["path"] == top + "/evil.txt", r.text)
    c.post("/phone/files/folder", json={"path": top + "/Sub"})

    r = c.get("/phone/files", params={"path": top})
    items = r.json().get("items", [])
    check("list: folders first, then files by name", [i["name"] for i in items] ==
          ["Sub", "evil.txt", "Passport scan ö (2).pdf", "Passport scan ö.pdf"], [i["name"] for i in items])
    f = next((i for i in items if i["name"] == "Passport scan ö.pdf"), {})
    check("list: size and Baku time", f.get("size") == len(data) and len(f.get("modified", "")) == 16, f)

    r = c.get("/phone/files/raw", params={"path": top + "/Passport scan ö.pdf"})
    check("download is the same bytes", r.status_code == 200 and r.content == data, r.status_code)
    check("download type", r.headers["content-type"] == "application/pdf", r.headers.get("content-type"))
    check("download of a missing file is 404", c.get("/phone/files/raw", params={"path": top + "/nope"}).status_code == 404)

    r = c.get("/phone/files/search", params={"q": "passport", "path": top})
    names = sorted(i["name"] for i in r.json().get("items", []))
    check("search by name, any case", names == ["Passport scan ö (2).pdf", "Passport scan ö.pdf"], r.text)
    r = c.get("/phone/files/search", params={"q": "passport"})
    check("search from the top finds it too", any(i["path"] == top + "/Passport scan ö.pdf" for i in r.json()["items"]), r.text)

    check("'..' is refused", c.get("/phone/files", params={"path": "/a/../../etc"}).status_code == 400)
    check("a file isn't a folder", c.get("/phone/files", params={"path": top + "/evil.txt"}).status_code == 400)
    # per user (drive.py)
    r = c.get("/phone/files", params={"path": "/"}).json()
    check("the top: Alex's own first, then Home", [i["name"] for i in r["items"]][:2] == ["Alex", "Home"], r)
    check("Robin's empty private folder isn't listed to Alex", "Robin" not in [i["name"] for i in r["items"]], r)
    r = robin.get("/phone/files", params={"path": "/"}).json()
    check("Robin's top: hers and Home", [i["name"] for i in r["items"]] == ["Robin", "Home"], r)
    check("Robin can't open Alex's folder", robin.get("/phone/files", params={"path": top}).status_code == 404)
    check("nor download from it", robin.get("/phone/files/raw", params={"path": top + "/Passport scan ö.pdf"}).status_code == 404)
    check("nor find it by search", not robin.get("/phone/files/search", params={"q": "passport"}).json()["items"])
    check("nor add to it", robin.post("/phone/files/upload", params={"path": top, "name": "x.txt"}, content=b"x").status_code == 403)
    check("nor share it", robin.post("/phone/files/access", json={"path": top, "share": "all"}).status_code == 403)
    r = c.post("/phone/files/access", json={"path": top + "/Sub", "share": "all"})
    check("Alex shares Sub with everyone", r.status_code == 200 and r.json()["share"] == "all" and r.json()["mine"], r.text)
    r = robin.get("/phone/files", params={"path": top}).json()
    check("now Robin sees Sub only, as Alex's", [(i["name"], i["owner_name"], i["mine"]) for i in r["items"]] == [("Sub", "Alex", False)], r)
    check("...and can't add to it", not r["can_add"] and robin.post("/phone/files/folder", json={"path": top + "/Sub/x"}).status_code == 403)
    r = c.get("/phone/files", params={"path": top}).json()
    check("Alex's list says each one's level", {i["name"]: i["share"] for i in r["items"]}["Sub"] == "all" and r["items"][1]["share"] == "private", r)
    r = robin.post("/phone/files/upload", params={"path": f"/karu-test-{stamp}-phone", "name": "pic.jpg"}, content=b"jpg")
    check("an upload outside the folders lands in Robin's own", r.status_code == 200 and r.json()["path"] == f"/Robin/karu-test-{stamp}-phone/pic.jpg", r.text)
    check("Alex can't read Robin's upload", c.get("/phone/files/raw", params={"path": r.json().get("path", "")}).status_code == 404)

    hub._fb_auth["jwt"] = "expired"
    check("logs in again when the token is stale", c.get("/phone/files", params={"path": top}).status_code == 200)
finally:
    for t in (top, f"/Robin/karu-test-{stamp}-phone"):
        src = os.path.join(hub.DRIVE, t.strip("/"))
        if os.path.exists(src):
            os.makedirs(os.path.expanduser("~/archive"), exist_ok=True)
            shutil.move(src, os.path.expanduser("~/archive/") + t.strip("/").replace("/", "-"))

print("\nALL PASS" if not failed else f"\n{failed} FAILED")
raise SystemExit(1 if failed else 0)
