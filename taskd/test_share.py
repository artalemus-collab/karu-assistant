"""Tests for share.py (drive share links) and phone.py's "share the lease for 2 days". Works in a fresh hidden folder in
~/drive, moved to ~/archive afterwards (nothing is deleted); its links are revoked. shares.json is restored as it was.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_share.py
"""
import json, os, shutil, time
from fastapi import FastAPI
from fastapi.testclient import TestClient
import tempfile
import share, phone, users, drive

tmp = tempfile.mkdtemp(prefix="karu-share-test-")   # its own tokens and share levels: data/token, users.json, drive_shares.json untouched
users.TOKEN_FILE, users.FILE, drive.FILE = tmp + "/token", tmp + "/users.json", tmp + "/drive_shares.json"
open(users.TOKEN_FILE, "w").write("OWNERT")
users.SPEAKER.set("owner")   # (the voice turns below are Alex's)
app = FastAPI()
app.include_router(share.router)
app.include_router(share.public)
c = TestClient(app, headers={"X-Token": "OWNERT"})
robin = TestClient(app, headers={"X-Token": users.users_new_token("partner", {"id": "owner"})["token"]})
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))


before = open(share.FILE).read() if os.path.exists(share.FILE) else None
top = f"/.karu-share-test-{time.strftime('%Y%m%d-%H%M%S')}"
disk = share.DRIVE + top
os.makedirs(disk)
try:
    open(disk + "/note.txt", "w").write("hello share")
    open(disk + "/evil.html", "w").write("<script>alert(1)</script>")
    open(disk + "/pic.png", "wb").write(b"\x89PNG\r\n\x1a\n")
    os.symlink(os.path.expanduser("~/.bashrc"), disk + "/escape.txt")

    r = c.post("/phone/files/share", json={"path": top + "/note.txt", "hours": 2})
    check("make a link", r.status_code == 200 and r.json()["url"].startswith(share.PUBLIC + "/s/"), r.text)
    tok = r.json()["token"]
    check("expires in 2 h", abs(r.json()["expires"] - time.time() - 7200) < 5)
    p = c.get(f"/s/{tok}")
    check("public page", p.status_code == 200 and "note.txt" in p.text and "Download" in p.text, p.status_code)
    check("page: no scripts", "sandbox allow-downloads" in p.headers.get("content-security-policy", ""))
    f = c.get(f"/s/{tok}/file")
    check("download", f.text == "hello share" and f.headers["content-disposition"].startswith("attachment"), f.headers)
    check("download counted", next(s for s in c.get("/phone/files/shares").json()["shares"] if s["token"] == tok)["downloads"] == 1)

    e = c.post("/phone/files/share", json={"path": top + "/evil.html", "hours": 1}).json()["token"]
    v = c.get(f"/s/{e}/file?view=1")
    check("html is never shown, only downloaded", v.headers["content-type"] == "application/octet-stream"
          and v.headers["content-disposition"].startswith("attachment") and v.headers["content-security-policy"].startswith("sandbox"), v.headers)
    i = c.post("/phone/files/share", json={"path": top + "/pic.png", "hours": 1}).json()["token"]
    v = c.get(f"/s/{i}/file?view=1")
    check("a picture opens inline", v.headers["content-type"] == "image/png" and v.headers["content-disposition"].startswith("inline"), v.headers)
    check("its page shows it", "<img" in c.get(f"/s/{i}").text)

    for bad in ("/../../.ssh/id_ed25519", top, top + "/escape.txt", "/nope.txt"):
        check(f"refused: {bad}", c.post("/phone/files/share", json={"path": bad, "hours": 1}).status_code == 404)
    for h in (0, -1, 721, "x"):
        check(f"refused: {h} hours", c.post("/phone/files/share", json={"path": top + "/note.txt", "hours": h}).status_code == 400)

    # per user: a link only to what you may read; each sees and revokes only their own
    mine = share.DRIVE + "/Alex" + top
    os.makedirs(mine); open(mine + "/tax.txt", "w").write("private")
    check("Robin can't link to Alex's private file", robin.post("/phone/files/share", json={"path": "/Alex" + top + "/tax.txt", "hours": 1}).status_code == 404)
    check("Alex can", c.post("/phone/files/share", json={"path": "/Alex" + top + "/tax.txt", "hours": 1}).status_code == 200)
    check("Robin doesn't see Alex's links", not robin.get("/phone/files/shares").json()["shares"])
    check("nor revoke one", robin.delete(f"/phone/files/shares/{tok}").status_code == 404)
    check("no token: 401", TestClient(app).get("/phone/files/shares").status_code == 401)
    shutil.move(mine, os.path.expanduser("~/archive") + "/Alex-" + top.strip("/."))
    check("revoke", c.delete(f"/phone/files/shares/{tok}").status_code == 200)
    check("revoked link is gone", c.get(f"/s/{tok}").status_code == 404 and c.get(f"/s/{tok}/file").status_code == 404)
    check("unknown token", c.get("/s/notarealtoken").status_code == 404 and c.get("/s/x'><b>").status_code == 404)

    with share._lock:   # an expired link is dropped
        d = share._load(); d[i]["expires"] = int(time.time()) - 1; share._save(d)
    check("expired link is gone", c.get(f"/s/{i}").status_code == 404 and i not in share._load())

    os.rename(disk + "/note.txt", disk + "/moved.txt")
    open(disk + "/note2.txt", "w").write("x")
    g = c.post("/phone/files/share", json={"path": top + "/moved.txt", "hours": 1}).json()["token"]
    os.rename(disk + "/moved.txt", disk + "/gone.txt")
    check("a moved file says so", c.get(f"/s/{g}").status_code == 410)

    # voice: the hidden test folder is skipped by the search, so find the names straight in it
    real_find = phone._drive_find
    phone._drive_find = lambda w, limit=5: [p for p in (top + "/gone.txt", top + "/note2.txt") if all(x in p for x in w)]
    for said, hours in {"share the gone file for 2 days": 48, "send me a link to gone": 24, "make a link for gone for a week": 168,
                        "give me a link to the gone txt for three hours": 3}.items():
        say, act = phone._share_link(phone._plain(said))
        made = [s for s in c.get("/phone/files/shares").json()["shares"] if act and s["url"] == act.get("text")]
        ok = act and act["type"] == "share_text" and made and abs(made[0]["expires"] - made[0]["made"] - hours * 3600) < 2
        check(f"voice: {said!r}", ok, (say, act))
    for said in ("share the lease", "send a text to Robin", "share my location", "find the lease pdf", "share this song"):
        check(f"voice: {said!r} isn't a link", phone._share_link(phone._plain(said)) is None)
    check("voice: too long", phone._share_link("share gone for 2 months")[0].startswith("A link can last"))
    phone._drive_find = real_find
    check("search skips hidden folders", not [p for p in real_find(["note2"]) if p.startswith(top)])
finally:
    with share._lock:
        if before is None:
            if os.path.exists(share.FILE): os.makedirs(os.path.expanduser("~/archive"), exist_ok=True); shutil.move(share.FILE, os.path.expanduser(f"~/archive/shares-test-{int(time.time())}.json"))
        else:
            d = json.loads(before); share._save(d)
    os.makedirs(os.path.expanduser("~/archive"), exist_ok=True)
    shutil.move(disk, os.path.expanduser("~/archive") + top.replace("/.", "/"))
print("all passed" if not failed else f"{failed} FAILED")
