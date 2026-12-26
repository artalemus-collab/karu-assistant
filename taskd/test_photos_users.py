"""Photos per user (hub.py's photos_router) against a fake Immich: each person's own key, Home seeing only the albums
shared with it, the album share button (and what it asks Immich to do). Temp files; the real Immich isn't called.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_photos_users.py
"""
import os, json, tempfile, uuid
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
import hub, users

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))

tmp = tempfile.mkdtemp(prefix="karu-photos-test-")
users.TOKEN_FILE, users.FILE = tmp + "/token", tmp + "/users.json"
open(users.TOKEN_FILE, "w").write("OWNERT")
IT = users.users_new_token("partner", {"id": "owner"})["token"]; HT = users.users_new_token("home", {"id": "owner"})["token"]
hub.IMMICH_FILE, hub.PHOTO_SHARES = tmp + "/immich.json", tmp + "/photo_shares.json"
json.dump({"key": "K" * 30 + "owner"}, open(hub.IMMICH_FILE, "w"))   # the format from before: Alex's key

# ---- a fake Immich: two accounts, each with photos and an album
U = {"K" * 30 + "owner": "u-owner", "K" * 30 + "partner": "u-partner"}
NAMES = {"u-owner": "Alex", "u-partner": "Robin"}
A = lambda: str(uuid.uuid4())
ph = {"u-owner": [A(), A()], "u-partner": [A(), A()]}
alb = {"u-owner": {"id": A(), "albumName": "Ashford", "assets": [ph["u-owner"][0]], "users": []},
       "u-partner": {"id": A(), "albumName": "Yoga", "assets": [ph["u-partner"][0]], "users": []}}
calls = []

def album_json(a, owner):
    return {"id": a["id"], "albumName": a["albumName"], "assetCount": len(a["assets"]), "albumThumbnailAssetId": a["assets"][0],
            "albumUsers": [{"user": {"id": owner}, "role": "owner"}] + [{"user": {"id": x}, "role": "viewer"} for x in a["users"]]}

def can(uid, a_owner, a): return uid == a_owner or uid in a["users"]

def fake(method, url, headers=None, params=None, json=None, timeout=None, **kw):
    uid = U.get((headers or {}).get("x-api-key"))
    path = url.replace(hub.IMMICH, "")
    calls.append((method, path, uid, json))
    R = lambda code, body=None, content=None: httpx.Response(code, json=body, content=content, request=httpx.Request(method, url))
    if not uid: return R(401, {})
    if path == "/users/me": return R(200, {"id": uid, "name": NAMES[uid]})
    if path == "/users": return R(200, [{"id": i, "name": n} for i, n in NAMES.items()])
    if path == "/people": return R(200, {"people": []})
    if path == "/albums":
        own = [album_json(a, o) for o, a in alb.items() if o == uid]
        if (params or {}).get("isOwned") == "true": return R(200, own)
        return R(200, [album_json(a, o) for o, a in alb.items() if can(uid, o, a)])
    for o, a in alb.items():
        if path == f"/albums/{a['id']}":
            return R(200, album_json(a, o)) if can(uid, o, a) else R(400, {})
        if path == f"/albums/{a['id']}/users" and method == "PUT" and uid == o:
            a["users"] += [x["userId"] for x in json["albumUsers"]]; return R(200, {})
        if path.startswith(f"/albums/{a['id']}/user/") and method == "DELETE" and uid == o:
            a["users"].remove(path.rsplit("/", 1)[1]); return R(200, {})
    if path in ("/search/metadata", "/search/smart"):
        if json.get("albumIds"):
            a = next(((o, x) for o, x in alb.items() if x["id"] == json["albumIds"][0]), None)
            items = a[1]["assets"] if a and can(uid, *a) else []
        else: items = ph[uid]
        return R(200, {"assets": {"items": [{"id": i, "localDateTime": "2026-11-0" + str(n + 1)} for n, i in enumerate(items)]}})
    if path.startswith("/assets/") and path.endswith("/thumbnail"):
        aid = path.split("/")[2]
        mine = aid in ph[uid] or any(aid in a["assets"] and can(uid, o, a) for o, a in alb.items())
        return R(200, content=b"jpg-" + aid.encode()) if mine else R(400, {})
    return R(404, {})

hub.httpx.request = fake
real_get = httpx.get
hub.httpx.get = lambda url, headers=None, timeout=None: fake("GET", url, headers=headers)

app = FastAPI(); app.include_router(hub.photos_router)
alex, robin, home = (TestClient(app, headers={"X-Token": t}) for t in ("OWNERT", IT, HT))

check("no token: 401", TestClient(app).get("/phone/photos").status_code == 401)
check("Alex's key from before still works", [x["id"] for x in alex.get("/phone/photos").json()["items"]] == ph["u-owner"])
check("Robin has no key yet", robin.get("/phone/photos/state").json()["ready"] is False and robin.get("/phone/photos").status_code == 409)
check("Robin can't hand over Alex's key as hers (even stored the old way)", robin.post("/phone/photos/key", json={"key": "K" * 30 + "owner"}).status_code == 400)
r = robin.post("/phone/photos/key", json={"key": "K" * 30 + "partner"})
check("Robin hands over her own key", r.status_code == 200 and r.json()["user"] == "Robin", r.text)
c = json.load(open(hub.IMMICH_FILE))
check("keys kept per person, 0600", c["keys"] == {"owner": "K" * 30 + "owner", "partner": "K" * 30 + "partner"} and oct(os.stat(hub.IMMICH_FILE).st_mode & 0o777) == "0o600", c.get("ids"))
check("the dashboard can't hand over a key", home.post("/phone/photos/key", json={"key": "K" * 30 + "partner"}).status_code == 403)
check("Robin sees her photos, not Alex's", [x["id"] for x in robin.get("/phone/photos").json()["items"]] == ph["u-partner"])
check("...and can't open one of Alex's", robin.get(f"/phone/photos/img/{ph['u-owner'][1]}").status_code == 502)

r = alex.get("/phone/photos/albums").json()["albums"]
check("Alex's albums: his Ashford, private, his to share", [(a["name"], a["share"], a["mine"]) for a in r] == [("Ashford", "private", True)], r)
check("Home sees no album and no photo yet", home.get("/phone/photos/albums").json()["albums"] == [] and home.get("/phone/photos").json()["items"] == [])
kid = alb["u-owner"]["id"]; yid = alb["u-partner"]["id"]
check("Robin can't share Alex's album", robin.post(f"/phone/photos/albums/{kid}/access", json={"share": "all"}).status_code == 403)
check("the dashboard can't share anything", home.post(f"/phone/photos/albums/{kid}/access", json={"share": "all"}).status_code == 403)
check("Alex shares Ashford with Home", alex.post(f"/phone/photos/albums/{kid}/access", json={"share": "home"}).json()["share"] == "home")
check("...Immich isn't asked to share it with Robin", alb["u-owner"]["users"] == [])
r = home.get("/phone/photos/albums").json()["albums"]
check("Home sees Ashford, as Alex's", [(a["name"], a["owner_name"], a["mine"]) for a in r] == [("Ashford", "Alex", False)], r)
check("Home's photos are Ashford's", [x["id"] for x in home.get("/phone/photos").json()["items"]] == alb["u-owner"]["assets"])
check("Home opens a Ashford photo", home.get(f"/phone/photos/img/{ph['u-owner'][0]}").content == b"jpg-" + ph["u-owner"][0].encode())
check("but not Alex's other photos", home.get(f"/phone/photos/img/{ph['u-owner'][1]}").status_code == 404)
check("nor Robin's private album", home.get(f"/phone/photos?album={yid}").status_code == 404)
check("Robin still doesn't see Ashford", kid not in [a["id"] for a in robin.get("/phone/photos/albums").json()["albums"]])

check("Alex shares Ashford with everyone", alex.post(f"/phone/photos/albums/{kid}/access", json={"share": "all"}).json()["share"] == "all")
check("...Immich shares it with Robin as a viewer", alb["u-owner"]["users"] == ["u-partner"] and ("PUT", f"/albums/{kid}/users", "u-owner",
      {"albumUsers": [{"userId": "u-partner", "role": "viewer"}]}) in calls)
r = robin.get("/phone/photos/albums").json()["albums"]
check("Robin's list: her Yoga (hers to share), then Alex's Ashford", [(a["name"], a["mine"], a["owner_name"]) for a in r] == [("Yoga", True, "Robin"), ("Ashford", False, "Alex")], r)
check("Robin opens Ashford's photos", [x["id"] for x in robin.get(f"/phone/photos?album={kid}").json()["items"]] == alb["u-owner"]["assets"])
check("back to private: Immich takes Robin off, Home loses it", alex.post(f"/phone/photos/albums/{kid}/access", json={"share": "private"}).status_code == 200
      and alb["u-owner"]["users"] == [] and home.get("/phone/photos/albums").json()["albums"] == []
      and home.get(f"/phone/photos/img/{ph['u-owner'][0]}").status_code == 404)
check("a level that isn't one is refused", alex.post(f"/phone/photos/albums/{kid}/access", json={"share": "public"}).status_code == 400)

print(f"\n{'ALL PASS' if not failed else str(failed) + ' FAILED'}")
raise SystemExit(1 if failed else 0)
