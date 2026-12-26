"""Tests for users.py (Alex, Robin, Home; tokens; the three share levels). Uses its own token and users files in a temp
folder: the real data/token and data/users.json are never read or written.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_users.py
"""
import os, json, stat, tempfile
from fastapi import FastAPI
from fastapi.testclient import TestClient
import users

tmp = tempfile.mkdtemp(prefix="karu-users-test-")
users.TOKEN_FILE = os.path.join(tmp, "token"); users.FILE = os.path.join(tmp, "users.json")
open(users.TOKEN_FILE, "w").write("OWNERTOKEN\n")

app = FastAPI(); app.include_router(users.router); c = TestClient(app)
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))


def H(t): return {"X-Token": t}


# who is calling
check("Alex's token is Alex", c.get("/users/me", headers=H("OWNERTOKEN")).json() == {"id": "owner", "name": "Alex"})
check("Bearer works too", c.get("/users/me", headers={"Authorization": "Bearer OWNERTOKEN"}).json()["id"] == "owner")
check("no token: 401", c.get("/users/me").status_code == 401)
check("wrong token: 401", c.get("/users/me", headers=H("nope")).status_code == 401)
check("X-Profile can't change who you are", c.get("/users/me", headers={"X-Token": "OWNERTOKEN", "X-Profile": "partner"}).json()["id"] == "owner")

# tokens
r = c.get("/users", headers=H("OWNERTOKEN")).json()
check("three users, only Alex has a token at first", [(u["id"], u["has_token"]) for u in r] == [("owner", True), ("partner", False), ("home", False)], r)
it = c.post("/users/partner/token", headers=H("OWNERTOKEN")).json()["token"]
ht = c.post("/users/home/token", headers=H("OWNERTOKEN")).json()["token"]
check("Robin's token is Robin", c.get("/users/me", headers=H(it)).json()["id"] == "partner")
check("Home's token is Home", c.get("/users/me", headers=H(ht)).json()["id"] == "home")
raw = open(users.FILE).read()
check("tokens are stored only as hashes", it not in raw and ht not in raw and users._hash(it) in raw)
check("users.json is 0600", stat.S_IMODE(os.stat(users.FILE).st_mode) == 0o600)
check("Robin can't list users", c.get("/users", headers=H(it)).status_code == 403)
check("Robin can't make tokens", c.post("/users/home/token", headers=H(it)).status_code == 403)
check("Home can't make tokens", c.post("/users/partner/token", headers=H(ht)).status_code == 403)
check("no token for an unknown user", c.post("/users/bob/token", headers=H("OWNERTOKEN")).status_code == 404)
check("Alex's own token isn't made here", c.post("/users/owner/token", headers=H("OWNERTOKEN")).status_code == 400)
it2 = c.post("/users/partner/token", headers=H("OWNERTOKEN")).json()["token"]
check("a new token stops the old one", c.get("/users/me", headers=H(it)).status_code == 401 and c.get("/users/me", headers=H(it2)).json()["id"] == "partner")
c.delete("/users/home/token", headers=H("OWNERTOKEN"))
check("switched off: Home's token stops", c.get("/users/me", headers=H(ht)).status_code == 401)
check("Alex's token can't be switched off here", c.delete("/users/owner/token", headers=H("OWNERTOKEN")).status_code == 400)

# pairing codes
check("only Alex makes pairing codes", c.post("/users/home/pair", headers=H(it2)).status_code == 403)
check("no code for Alex's own token", c.post("/users/owner/pair", headers=H("OWNERTOKEN")).status_code == 400)
r = c.post("/users/home/pair", headers=H("OWNERTOKEN")).json()
check("a 6-digit code, 10 minutes", len(r["code"]) == 6 and r["code"].isdigit() and 590 < r["until"] - __import__("time").time() <= 600, r)
p = c.post("/users/pair", json={"code": r["code"][:3] + " " + r["code"][3:]})
check("the device gets Home's own token (spaces in the code are fine)", p.status_code == 200 and p.json()["id"] == "home", p.text)
check("that token is Home", c.get("/users/me", headers=H(p.json()["token"])).json()["id"] == "home")
check("a code works once", c.post("/users/pair", json={"code": r["code"]}).status_code == 400)
r2 = c.post("/users/partner/pair", headers=H("OWNERTOKEN")).json(); r3 = c.post("/users/partner/pair", headers=H("OWNERTOKEN")).json()
check("a new code replaces the old one", c.post("/users/pair", json={"code": r2["code"]}).status_code == 400 or r2["code"] == r3["code"])
check("pairing Robin stops her old token", c.post("/users/pair", json={"code": r3["code"]}).status_code == 200 and c.get("/users/me", headers=H(it2)).status_code == 401)
for _ in range(5): c.post("/users/pair", json={"code": "000000" if r3["code"] != "000000" else "111111"})
r4 = c.post("/users/home/pair", headers=H("OWNERTOKEN")).json()
check("after 5 wrong codes pairing waits, even a right one", c.post("/users/pair", json={"code": r4["code"]}).status_code == 429)
users._wrong.clear()

# who is connected
r = {u["id"]: u for u in c.get("/users", headers=H("OWNERTOKEN")).json()}
check("Alex is connected now (this request)", r["owner"]["online"] and r["owner"]["device"] == "other", r["owner"])
c.get("/users/me", headers={"X-Token": p.json()["token"], "User-Agent": "Mozilla/5.0 (X11; Linux) Chrome"})
c.get("/users/me", headers={"X-Token": "nope", "User-Agent": "Karu/1 CFNetwork Darwin"})
r = {u["id"]: u for u in c.get("/users", headers=H("OWNERTOKEN")).json()}
check("Home's dashboard shows as a connected browser", r["home"]["online"] and r["home"]["device"] == "browser" and r["home"]["paired"], r["home"])
check("a wrong token connects nobody", r["partner"]["device"] != "iPhone app", r["partner"])
users._seen["home"]["at"] -= 600
check("10 minutes quiet: not connected, last seen kept", not {u["id"]: u for u in c.get("/users", headers=H("OWNERTOKEN")).json()}["home"]["online"])
check("devices are told apart", [users._device(x) for x in ("Dalvik/2.1.0 (Linux; Android 14)", "Karu/4 CFNetwork/1490 Darwin/23", "Mozilla/5.0 (iPhone; CPU)", "Mozilla/5.0 (X11)")]
      == ["Android app", "iPhone app", "iPhone browser", "browser"])

# share levels
cs = users.can_see
check("private: owner only", cs("owner", "owner") and not cs("partner", "owner") and not cs("home", "owner"))
check("home: owner and dashboard, not the other", cs("owner", "owner", "home") and cs("home", "owner", "home") and not cs("partner", "owner", "home"))
check("all: everyone", all(cs(v, "partner", "all") for v in ("owner", "partner", "home")))
check("Home's things: everyone", all(cs(v, "home", "private") for v in ("owner", "partner", "home")))
check("unknown level counts as private", not cs("partner", "owner", "public") and not cs("home", "owner", None))
check("unknown viewer sees nothing", not cs("bob", "home", "all") and not cs(None, "owner", "all"))
items = [{"owner": "owner", "share": "private", "n": 1}, {"owner": "owner", "share": "home", "n": 2}, {"owner": "partner", "share": "all", "n": 3},
         {"owner": "home", "n": 4}, {"owner": "partner", "n": 5}]
check("visible() for Robin", [i["n"] for i in users.visible("partner", items)] == [3, 4, 5])
check("visible() for Home", [i["n"] for i in users.visible("home", items)] == [2, 3, 4])
check("visible() for Alex", [i["n"] for i in users.visible("owner", items)] == [1, 2, 3, 4])

print(f"\n{'ALL PASS' if not failed else f'{failed} FAILED'}")
raise SystemExit(1 if failed else 0)
